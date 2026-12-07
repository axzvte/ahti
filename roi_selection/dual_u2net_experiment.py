#!/usr/bin/env python3
"""Compare single U2-Net, U2-Net+RC and two-pass U2-Net on identical images."""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageOps

from color_saliency import RC_PARAMS, compute_rc
from mask_utils import heatmap, mask_overlay, otsu_mask, read_mask, sample_mask, write_json
from roi_evaluation import FixationReader, measure, rectangle_mask, summary, write_csv
from union_frequency_rectangles import threshold_rectangle

METHODS = ("single_u2net", "u2net_rc", "dual_u2net")
MASK_NAMES = (*METHODS, "rc", "second_pass", "added_dual", "added_rc", "suppression")
HERE = Path(__file__).resolve().parent


def fingerprint(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_rgb(path: Path) -> Image.Image:
    with Image.open(path) as image:
        return image.convert("RGB")


def dataset_mean(paths: list[Path]) -> tuple[np.ndarray, int]:
    """Pixel-weighted RGB mean on the requested, unlabelled original images."""
    total = np.zeros(3, np.float64)
    pixels = 0
    for index, path in enumerate(paths, 1):
        image = np.asarray(read_rgb(path), dtype=np.uint8)
        total += image.sum(axis=(0, 1), dtype=np.float64)
        pixels += image.shape[0] * image.shape[1]
        if index % 100 == 0 or index == len(paths):
            print(f"[mean {index}/{len(paths)}]", flush=True)
    return total / pixels, pixels


def suppress(image: Image.Image, mask: np.ndarray, fill: np.ndarray) -> Image.Image:
    rgb = np.asarray(image.convert("RGB"), dtype=np.uint8).copy()
    if mask.dtype != np.bool_ or mask.shape != rgb.shape[:2]:
        raise ValueError("Suppression requires a native-size boolean mask")
    rgb[mask] = np.clip(np.rint(fill), 0, 255).astype(np.uint8)
    return Image.fromarray(rgb)


def telea_suppress(image: Image.Image, mask: np.ndarray, dilate: int, radius: float):
    """Remove a subject using one dilation and OpenCV's neighbourhood inpainting."""
    rgb = np.asarray(image.convert("RGB"), dtype=np.uint8).copy()
    if mask.dtype != np.bool_ or mask.shape != rgb.shape[:2]:
        raise ValueError("Suppression requires a native-size boolean mask")
    if dilate < 0 or not np.isfinite(radius) or radius <= 0:
        raise ValueError("Mask dilation must be nonnegative and inpaint radius positive")
    removal = mask.astype(np.uint8)
    if dilate:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * dilate + 1, 2 * dilate + 1))
        removal = cv2.dilate(removal, kernel)
    removal = removal.astype(bool)
    if removal.all():
        # There is no surrounding background to reconstruct from; the caller skips pass two.
        rgb[:] = 0
    elif removal.any():
        repaired = cv2.inpaint(rgb, removal.astype(np.uint8) * 255, radius, cv2.INPAINT_TELEA)
        rgb[removal] = repaired[removal]  # Preserve every original pixel outside removal.
    return Image.fromarray(rgb), removal


class U2NetPredictor:
    def __init__(self, repo: Path, weights: Path, device: str):
        # Lazy imports keep evaluation and synthetic regression tests CPU/torch independent.
        import torch
        from infer_u2net import load_model, normalize_prediction, preprocess, resize_probability_map, select_device
        self.torch = torch
        self.preprocess = preprocess
        self.normalize = normalize_prediction
        self.resize = resize_probability_map
        self.device = select_device(device)
        self.model = load_model(repo, weights, self.device)
        print(f"U2-Net loaded on {self.device}", flush=True)

    def __call__(self, image: Image.Image) -> tuple[np.ndarray, dict]:
        with self.torch.inference_mode():
            raw = self.model(self.preprocess(image).to(self.device))[0][:, 0, :, :]
            stats = {"raw_min": float(raw.min()), "raw_max": float(raw.max()),
                     "raw_mean": float(raw.mean())}
            probability = self.normalize(raw).squeeze(0).detach().cpu().numpy()
        return self.resize(probability, image.size), stats


def two_pass(image: Image.Image, predictor, threshold: float, fill: np.ndarray | None = None,
             *, suppression: str = "telea", dilate: int = 3, inpaint_radius: float = 3.0):
    cutoff = round(threshold * 255)
    first_score, first_stats = predictor(image)
    first_score = np.asarray(first_score)
    if first_score.dtype != np.uint8 or first_score.shape != (image.height, image.width):
        raise ValueError("Predictor must return a native-size uint8 saliency map")
    first = first_score >= cutoff
    if suppression == "telea":
        erased, removal = telea_suppress(image, first, dilate, inpaint_radius)
    elif suppression == "mean":
        if fill is None:
            raise ValueError("Mean suppression requires a dataset fill value")
        erased, removal = suppress(image, first, fill), first.copy()
    else:
        raise ValueError(f"Unknown suppression method: {suppression}")
    # An empty first pass gives no changed input; full suppression leaves no original content.
    if not first.any() or removal.all():
        second_score = np.zeros_like(first_score)
        second_stats = {"skipped": "empty_first_mask" if not first.any() else "all_pixels_suppressed"}
    else:
        second_score, second_stats = predictor(erased)
        second_score = np.asarray(second_score)
        if second_score.dtype != np.uint8 or second_score.shape != first_score.shape:
            raise ValueError("Second prediction must use the same native image dimensions")
    second = second_score >= cutoff
    added = second & ~removal
    second_stats = dict(second_stats,
                        suppression_overlap_fraction=(float(np.count_nonzero(second & removal) / second.sum())
                                                      if second.any() else None))
    masks = {"single_u2net": first, "second_pass": second,
             "added_dual": added, "dual_u2net": first | added, "suppression": removal}
    return masks, erased, first_score, second_score, first_stats, second_stats


def save_mask(path: Path, mask: np.ndarray):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(mask.astype(np.uint8) * 255).save(path)


def mask_path(output: Path, name: str, image_id: int) -> Path:
    return output / "masks" / name / f"{image_id}_mask.png"


def make_preview(image, erased, masks, truth, target, suppression="telea"):
    views = [("Original", image),
             ("First U2-Net", mask_overlay(image, masks["single_u2net"], (255, 0, 0))),
             (f"Suppressed input ({suppression})", erased),
             ("Second U2-Net", mask_overlay(image, masks["second_pass"], (255, 0, 0))),
             ("New second-pass pixels", mask_overlay(image, masks["added_dual"], (0, 160, 255))),
             ("Two-pass union", mask_overlay(image, masks["dual_u2net"], (255, 0, 0))),
             ("U2-Net + RC", mask_overlay(image, masks["u2net_rc"], (255, 0, 0))),
             ("Human GT" if truth is not None else "RC mask",
              mask_overlay(image, truth if truth is not None else masks["rc"], (0, 170, 0)))]
    sheet = Image.new("RGB", (1120, 560), "white")
    draw = ImageDraw.Draw(sheet)
    for index, (title, view) in enumerate(views):
        x, y = (index % 4) * 280, (index // 4) * 280
        thumb = ImageOps.contain(view, (270, 240), Image.Resampling.BILINEAR)
        draw.text((x + 6, y + 8), title, fill="black")
        sheet.paste(thumb, (x + (280 - thumb.width) // 2, y + 32 + (240 - thumb.height) // 2))
    target.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(target)


def load_truth(data: Path, image_id: int, size, mode: str, threshold: int):
    if mode == "none":
        return None
    path = data / "datasets/masks/pascal" / f"{image_id}.png"
    with Image.open(path) as image:
        if image.size != size:
            raise ValueError(f"Image {image_id}: human GT dimensions differ; no implicit resize")
        return np.asarray(image.convert("L")) >= threshold


def ensure_safe_output(output: Path, sources: list[Path]):
    for source in sources:
        source = source.resolve()
        if output.is_relative_to(source) or source.is_relative_to(output):
            raise ValueError(f"Output overlaps an input: {source}")


def run(args, predictor=None, rc_predictor=compute_rc):
    ids = list(range(args.start, args.start + args.count))
    mean_ids = list(range(1, args.mean_count + 1)) if args.suppression == "mean" else []
    if (args.start < 1 or args.count < 1 or ids[-1] > 850 or
            not 1 <= args.mean_count <= 850 or not 0 < args.mask_threshold < 1 or
            not 1 <= args.gt_threshold <= 255 or args.grid < 2 or args.preview_count < 0 or
            args.mask_dilate < 0 or not np.isfinite(args.inpaint_radius) or args.inpaint_radius <= 0 or
            not args.thresholds or any(not 1 <= p <= 100 for p in args.thresholds)):
        raise ValueError("Invalid image range, threshold, mean count or grid")
    percentages = sorted(set(args.thresholds))
    data, output = args.data.expanduser().resolve(), args.output.expanduser().resolve()
    weights, repo = args.weights.expanduser().resolve(), args.repo.expanduser().resolve()
    images = data / "datasets/imgs/pascal"
    gt_dir = data / "datasets/masks/pascal"
    fixation_path = data / "datasets/fixations/pascalFix.mat"
    ensure_safe_output(output, [images, gt_dir, fixation_path, weights, repo])
    if not weights.is_file():
        raise FileNotFoundError(f"U2-Net weights not found: {weights}")
    image_paths = {n: images / f"{n}.jpg" for n in sorted(set(ids + mean_ids))}
    required = list(image_paths.values())
    if args.evaluation != "none":
        required += [gt_dir / f"{n}.png" for n in ids]
    if args.evaluation == "full":
        required.append(fixation_path)
    for path in required:
        if not path.is_file():
            raise FileNotFoundError(f"Missing input: {path}. See DUAL_U2NET.md for --evaluation options.")
    identity = dict(
        image_ids=ids, mean_image_ids=mean_ids, data=str(data),
        input_sha256={str(p): fingerprint(p) for p in required},
        weights=str(weights), weights_sha256=fingerprint(weights), repo=str(repo),
        suppression=args.suppression,
        mask_dilate=args.mask_dilate if args.suppression == "telea" else 0,
        inpaint_radius=args.inpaint_radius if args.suppression == "telea" else None,
        opencv=cv2.__version__ if args.suppression == "telea" else None,
        model_code_sha256={str(p.relative_to(repo)): fingerprint(p)
                           for p in sorted((repo / "model").rglob("*.py"))},
        mask_threshold=args.mask_threshold, mask_threshold_byte=round(args.mask_threshold * 255),
        grid=args.grid, frequency_percentages=percentages, evaluation=args.evaluation,
        gt_threshold=args.gt_threshold, device=args.device, preview_count=args.preview_count,
        rc_parameters=RC_PARAMS, numpy=version("numpy"), pillow=version("Pillow"),
        scipy=version("scipy"), scikit_image=version("scikit-image"),
        scripts={name: fingerprint(HERE / name) for name in
                 ("dual_u2net_experiment.py", "roi_evaluation.py", "infer_u2net.py",
                  "color_saliency.py", "mask_utils.py", "union_frequency_rectangles.py")})
    identity_key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    protocol_path = output / "protocol.json"
    fill = None
    if output.exists():
        if not args.resume or not protocol_path.is_file():
            raise ValueError("Choose a new output directory, or use --resume for the identical run")
        protocol = json.loads(protocol_path.read_text())
        if protocol.get("identity_sha256") != identity_key:
            raise ValueError("Resume inputs/weights/settings/code changed; choose a new output directory")
        if args.suppression == "mean":
            if not (output / "dataset_mean.json").is_file():
                raise ValueError("Dataset mean was not completed; choose a new output directory")
            if protocol.get("dataset_mean_sha256") != fingerprint(output / "dataset_mean.json"):
                raise ValueError("Saved suppression mean changed; choose a new output directory")
            fill = np.asarray(json.loads((output / "dataset_mean.json").read_text())["fill_rgb_uint8"])
    else:
        # Validate the MAT reader and model before creating experiment artifacts.
        if args.evaluation == "full":
            reader_check = FixationReader(fixation_path)
            reader_check.close()
        if predictor is None:
            predictor = U2NetPredictor(repo, weights, args.device)
        if args.suppression == "mean":
            mean, pixel_count = dataset_mean([image_paths[n] for n in mean_ids])
            fill = np.clip(np.rint(mean), 0, 255).astype(np.uint8)
        output.mkdir(parents=True)
        if args.suppression == "mean":
            write_json(output / "dataset_mean.json", dict(rgb_mean_0_255=mean.tolist(),
                       fill_rgb_uint8=fill.tolist(), image_ids=mean_ids, pixel_count=pixel_count,
                       weighting="one vote per original pixel; no annotations used"))
        protocol = dict(schema=1, experiment="dual_u2net_comparison", identity_sha256=identity_key,
                        dataset_mean_sha256=(fingerprint(output / "dataset_mean.json")
                                             if args.suppression == "mean" else None),
                        parameters=identity, started_utc=datetime.now(timezone.utc).isoformat(),
                        coordinate_mode="stretch", methods=METHODS,
                        score_policy="existing U2-Net per-pass min-max normalization then native-size uint8 resize",
                        second_pass_policy="native mask suppression; exclude the entire removal mask from added pixels; skip empty/full removal",
                        interpretation="in-sample descriptive statistics; fixed rectangles are not independently validated")
    protocol.update(status="running")
    write_json(protocol_path, protocol)
    reader = None
    try:
        reader = FixationReader(fixation_path) if args.evaluation == "full" else None
        counts = {name: np.zeros((args.grid, args.grid), np.uint32) for name in METHODS}
        per_image_rows = []
        (output / "records").mkdir(exist_ok=True)
        for index, image_id in enumerate(ids, 1):
            image = read_rgb(image_paths[image_id])
            truth = load_truth(data, image_id, image.size, args.evaluation, args.gt_threshold)
            points = reader.read(image_id, image.size) if reader else None
            record_path = output / "records" / f"{image_id}.json"
            try:
                cached = json.loads(record_path.read_text()) if args.resume and record_path.is_file() else None
            except (OSError, ValueError):
                cached = None
            cache_valid = bool(isinstance(cached, dict) and cached.get("identity_sha256") == identity_key and
                               isinstance(cached.get("artifact_sha256"), dict) and
                               cached["artifact_sha256"] and len(cached.get("metric_rows", [])) == len(METHODS) and
                               all((output / name).is_file() and fingerprint(output / name) == digest
                                   for name, digest in cached["artifact_sha256"].items()))
            if cache_valid:
                masks = {name: read_mask(mask_path(output, name, image_id)) for name in MASK_NAMES}
                per_image_rows.extend(cached["metric_rows"])
            else:
                if predictor is None:
                    predictor = U2NetPredictor(repo, weights, args.device)
                masks, erased, first_score, second_score, first_stats, second_stats = two_pass(
                    image, predictor, args.mask_threshold, fill,
                    suppression=args.suppression, dilate=args.mask_dilate,
                    inpaint_radius=args.inpaint_radius)
                response = rc_predictor(np.asarray(image, np.uint8))
                if np.asarray(response).shape != masks["single_u2net"].shape:
                    raise ValueError(f"Image {image_id}: RC response dimensions differ")
                masks["rc"], rc_threshold = otsu_mask(response)
                masks["u2net_rc"] = masks["single_u2net"] | masks["rc"]
                masks["added_rc"] = masks["rc"] & ~masks["single_u2net"]
                artifact_paths = []
                for name in MASK_NAMES:
                    path = mask_path(output, name, image_id)
                    save_mask(path, masks[name])
                    artifact_paths.append(path)
                for stage, score in (("first", first_score), ("second", second_score)):
                    path = output / "saliency" / stage / f"{image_id}_saliency.png"
                    path.parent.mkdir(parents=True, exist_ok=True)
                    Image.fromarray(score).save(path)
                    artifact_paths.append(path)
                path = output / "suppressed" / f"{image_id}.png"
                path.parent.mkdir(exist_ok=True)
                erased.save(path)
                artifact_paths.append(path)
                if index <= args.preview_count:
                    path = output / "examples" / f"image_{image_id:03d}.png"
                    make_preview(image, erased, masks, truth, path, args.suppression)
                    artifact_paths.append(path)
                rows = [dict(image_id=image_id, method=name,
                             **measure(masks[name], truth, points, masks["single_u2net"]))
                        for name in METHODS]
                per_image_rows.extend(rows)
                write_json(record_path, dict(identity_sha256=identity_key, first=first_stats,
                           second=second_stats, rc_otsu_threshold=rc_threshold, metric_rows=rows,
                           artifact_sha256={str(p.relative_to(output)): fingerprint(p) for p in artifact_paths}))
            for name in METHODS:
                mapped, _ = sample_mask(masks[name], args.grid, "stretch")
                counts[name] += mapped.astype(np.uint32)
            print(f"[{index}/{len(ids)}] {image_id}: {'cached' if cache_valid else 'done'}", flush=True)

        write_csv(output / "per_image.csv", per_image_rows)
        write_csv(output / "method_comparison.csv", summary(per_image_rows, ("method",)))
        rectangle_rows = []
        for name in METHODS:
            folder = output / "frequencies"
            folder.mkdir(exist_ok=True)
            np.save(folder / f"{name}_count.npy", counts[name])
            frequency = counts[name] / len(ids)
            np.save(folder / f"{name}_frequency.npy", frequency)
            heatmap(frequency, f"{name}: N={len(ids)}").save(folder / f"{name}_frequency.png")
            for percent in percentages:
                region, rectangle, record = threshold_rectangle(counts[name], len(ids), percent)
                rectangle_rows.append(dict(method=name, **record))
                folder = output / "thresholds" / name
                save_mask(folder / f"{percent:02d}_region_mask.png", region)
                save_mask(folder / f"{percent:02d}_rectangle_mask.png", rectangle)
                preview = heatmap(frequency, f"{name}: frequency >= {percent}%")
                if record["bbox_half_open"] is not None:
                    left, top, right, bottom = record["bbox_half_open"]
                    scale = 420 / args.grid
                    x0, y0 = 30 + left * scale, 42 + top * scale
                    ImageDraw.Draw(preview).rectangle(
                        (x0, y0, max(x0, 30 + right * scale - 1),
                         max(y0, 42 + bottom * scale - 1)), outline="red", width=2)
                preview.save(folder / f"{percent:02d}_preview.png")
        write_json(output / "rectangles.json", rectangle_rows)
        write_csv(output / "rectangles.csv", [{**r, "bbox_half_open": json.dumps(r["bbox_half_open"])}
                                              for r in rectangle_rows])
        # Evaluate the ACTUAL bounding rectangles, which may include low-frequency gaps.
        fixed_rows = []
        for index, image_id in enumerate(ids, 1):
            image = read_rgb(image_paths[image_id])
            truth = load_truth(data, image_id, image.size, args.evaluation, args.gt_threshold)
            points = reader.read(image_id, image.size) if reader else None
            for record in rectangle_rows:
                box = record["bbox_half_open"]
                native = rectangle_mask(box, args.grid, image.size)
                fixed_rows.append(dict(image_id=image_id, method=record["method"],
                                       frequency_percent=record["frequency_percent"],
                                       rectangle_exists=box is not None,
                                       **measure(native, truth, points)))
                if record["frequency_percent"] == 85 and index <= args.preview_count:
                    path = output / "fixed_examples" / record["method"] / f"{image_id}.png"
                    path.parent.mkdir(parents=True, exist_ok=True)
                    mask_overlay(image, native, (255, 0, 0)).save(path)
        write_csv(output / "fixed_per_image.csv", fixed_rows)
        write_csv(output / "fixed_comparison.csv", summary(fixed_rows, ("method", "frequency_percent")))
        protocol.update(status="completed", completed_utc=datetime.now(timezone.utc).isoformat())
        write_json(protocol_path, protocol)
    except Exception as exc:
        protocol.update(status="failed", error=str(exc))
        write_json(protocol_path, protocol)
        raise
    finally:
        if reader is not None:
            reader.close()
    print(f"Finished: {output}\nRead method_comparison.csv and fixed_comparison.csv", flush=True)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path.home() / "datasets/PASCAL-S")
    parser.add_argument("--repo", type=Path, default=HERE / "third_party/U-2-Net")
    parser.add_argument("--weights", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--start", type=int, default=1)
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--mean-count", type=int, default=850,
                        help="For --suppression mean only: compute fill mean on original images 1..N")
    parser.add_argument("--suppression", choices=("telea", "mean"), default="telea",
                        help="telea: simple OpenCV background repair (default); mean: original constant fill")
    parser.add_argument("--mask-dilate", type=int, default=3,
                        help="Telea removal-mask expansion radius in native image pixels; default 3")
    parser.add_argument("--inpaint-radius", type=float, default=3.0,
                        help="Telea neighbourhood radius in native image pixels; default 3")
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    parser.add_argument("--mask-threshold", type=float, default=.5)
    parser.add_argument("--grid", type=int, default=320)
    parser.add_argument("--thresholds", type=int, nargs="+", default=list(range(80, 91)))
    parser.add_argument("--evaluation", choices=("full", "objects", "none"), default="full",
                        help="full: human GT and raw fixation points; objects: GT only; none: masks/area only")
    parser.add_argument("--gt-threshold", type=int, default=128)
    parser.add_argument("--preview-count", type=int, default=20)
    parser.add_argument("--resume", action="store_true")
    return parser.parse_args(argv)


def main():
    try:
        run(parse_args())
    except (OSError, ValueError, RuntimeError, ImportError) as exc:
        raise SystemExit(f"Error: {exc}") from exc


if __name__ == "__main__":
    main()
