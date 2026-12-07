#!/usr/bin/env python3
"""Compare one RC pass with two RC passes, without image filling or model weights."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps

from color_saliency import RC_PARAMS
from dual_rc import detect_two_pass_rc
from mask_utils import heatmap, mask_overlay, overlay, read_mask, sample_mask, write_json
from roi_evaluation import FixationReader, measure, rectangle_mask, summary, write_csv
from union_frequency_rectangles import threshold_rectangle
from visualize_fixed_regions import captions, region_view, sheet, tile

HERE = Path(__file__).resolve().parent
METHODS = ('single_rc', 'second_rc', 'dual_rc')
DEFAULT_THRESHOLDS = [20, 30, 40, 50, 60, 70, 80, 85, 90]


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_rgb(path):
    with Image.open(path) as source:
        return source.convert('RGB')


def save_mask(path, mask):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(mask.astype(np.uint8) * 255).save(path)


def load_truth(data, image_id, size, evaluation, threshold):
    if evaluation == 'none':
        return None
    with Image.open(data / 'datasets/masks/pascal' / f'{image_id}.png') as source:
        if source.size != size:
            raise ValueError(f'Image {image_id}: human GT dimensions differ; no implicit resize')
        return np.asarray(source.convert('L')) >= threshold


def preview(image, result, truth, path):
    # A common per-image scale lets the reader compare response strength.
    maximum = max(float(result['first_response'].max()), float(result['second_response'].max()), 1e-12)
    first_score = overlay(image, result['first_response'] / maximum, (255, 0, 0))
    second_score = overlay(image, result['second_response'] / maximum, (0, 160, 255))
    views = [('Original', image), ('First RC response (common scale)', first_score),
             ('First RC selection', mask_overlay(image, result['first_mask'], (255, 0, 0))),
             ('Excluded regions (display only)', mask_overlay(image, result['first_mask'], (120, 120, 120))),
             ('Second RC response (common scale)', second_score),
             ('Second RC selection', mask_overlay(image, result['second_mask'], (0, 160, 255))),
             ('Two-pass RC union', mask_overlay(image, result['union_mask'], (255, 0, 0))),
             ('Human GT' if truth is not None else 'Original (no GT)',
              mask_overlay(image, truth, (0, 170, 0)) if truth is not None else image)]
    canvas = Image.new('RGB', (1120, 600), 'white')
    draw = ImageDraw.Draw(canvas)
    for index, (title, view) in enumerate(views):
        x, y = index % 4 * 280, index // 4 * 280
        thumb = ImageOps.contain(view, (270, 235), Image.Resampling.BILINEAR)
        draw.text((x + 5, y + 8), title, fill='black')
        canvas.paste(thumb, (x + (280 - thumb.width) // 2, y + 32 + (235 - thumb.height) // 2))
    diagnostics = result['diagnostics']
    draw.text((8, 562), f"Second pass: {diagnostics['second_status']} | min ratio={diagnostics['second_min_ratio']}", fill='black')
    draw.text((8, 580), 'Original pixels are unchanged. Zero overlap follows from candidate exclusion.', fill='black')
    path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(path)


def run(args):
    if (args.start < 1 or args.count < 1 or args.start + args.count - 1 > 850
            or args.grid < 2 or args.preview_count < 0 or not 1 <= args.gt_threshold <= 255
            or not np.isfinite(args.second_min_ratio) or not 0 <= args.second_min_ratio <= 1
            or not args.thresholds or any(not 1 <= p <= 100 for p in args.thresholds)):
        raise ValueError('Invalid image range, grid, thresholds, preview count or second-pass ratio')
    data, output = args.data.expanduser().resolve(), args.output.expanduser().resolve()
    images, masks = data / 'datasets/imgs/pascal', data / 'datasets/masks/pascal'
    fixation_path = data / 'datasets/fixations/pascalFix.mat'
    for source in (images, masks, fixation_path):
        if output.is_relative_to(source) or source.is_relative_to(output):
            raise ValueError(f'Output overlaps an input: {source}')
    ids = list(range(args.start, args.start + args.count))
    percentages = sorted(set(args.thresholds))
    paths = [images / f'{n}.jpg' for n in ids]
    if args.evaluation != 'none':
        paths += [masks / f'{n}.png' for n in ids]
    if args.evaluation == 'full':
        paths.append(fixation_path)
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(f'Missing input: {path}; see DUAL_RC.md for --evaluation options')
    parameters = dict(image_ids=ids, data=str(data), grid=args.grid,
                      frequency_percentages=percentages, second_min_ratio=args.second_min_ratio,
                      evaluation=args.evaluation, gt_threshold=args.gt_threshold,
                      preview_count=args.preview_count, rc_parameters=RC_PARAMS,
                      input_sha256={str(p): fingerprint(p) for p in paths},
                      dependencies={n: version(n) for n in ('numpy', 'Pillow', 'scipy', 'scikit-image')},
                      scripts={n: fingerprint(HERE / n) for n in (
                          'dual_rc.py', 'dual_rc_experiment.py', 'color_saliency.py', 'mask_utils.py',
                          'roi_evaluation.py', 'union_frequency_rectangles.py', 'visualize_fixed_regions.py')})
    if args.evaluation == 'full':
        parameters['dependencies']['h5py'] = version('h5py')
    identity = hashlib.sha256(json.dumps(parameters, sort_keys=True).encode()).hexdigest()
    protocol_path = output / 'protocol.json'
    if output.exists():
        if not args.resume or not protocol_path.is_file():
            raise ValueError('Choose a new output directory, or use --resume for the identical run')
        protocol = json.loads(protocol_path.read_text(encoding='utf-8'))
        if protocol.get('identity_sha256') != identity:
            raise ValueError('Resume inputs/settings/code changed; choose a new output directory')
    else:
        output.mkdir(parents=True)
        protocol = dict(schema=1, experiment='dual_rc_comparison', parameters=parameters,
                        identity_sha256=identity, coordinate_mode='stretch', methods=METHODS,
                        started_utc=datetime.now(timezone.utc).isoformat(),
                        second_pass_policy='exclude first regions from candidates and references; renormalize remaining area weights',
                        image_policy='unchanged RGB pixels; one segmentation; original spatial coordinates',
                        selection_policy='pixel-weighted Otsu; second Otsu uses remaining pixels only; raw relative-strength gate',
                        interpretation='experimental RC extension; in-sample descriptive statistics; zero overlap is imposed, not evidence of importance')
    protocol.update(status='running')
    write_json(protocol_path, protocol)
    reader = None
    try:
        reader = FixationReader(fixation_path) if args.evaluation == 'full' else None
        counts = {name: np.zeros((args.grid, args.grid), np.uint32) for name in METHODS}
        metric_rows, diagnostics = [], []
        (output / 'records').mkdir(exist_ok=True)
        for index, image_id in enumerate(ids, 1):
            image = read_rgb(images / f'{image_id}.jpg')
            truth = load_truth(data, image_id, image.size, args.evaluation, args.gt_threshold)
            points = reader.read(image_id, image.size) if reader else None
            record_path = output / 'records' / f'{image_id}.json'
            try:
                cached = json.loads(record_path.read_text()) if args.resume and record_path.is_file() else None
            except (OSError, ValueError):
                cached = None
            valid_cache = bool(isinstance(cached, dict) and cached.get('identity_sha256') == identity
                               and len(cached.get('metric_rows', [])) == len(METHODS)
                               and isinstance(cached.get('artifact_sha256'), dict) and cached['artifact_sha256']
                               and all((output / p).is_file() and fingerprint(output / p) == digest
                                       for p, digest in cached['artifact_sha256'].items()))
            if valid_cache:
                selected = {name: read_mask(output / 'masks' / name / f'{image_id}_mask.png') for name in METHODS}
                rows, diagnostic = cached['metric_rows'], cached['diagnostics']
            else:
                result = detect_two_pass_rc(np.asarray(image, np.uint8), args.second_min_ratio)
                selected = dict(single_rc=result['first_mask'], second_rc=result['second_mask'], dual_rc=result['union_mask'])
                artifacts = []
                for name, mask in selected.items():
                    path = output / 'masks' / name / f'{image_id}_mask.png'
                    save_mask(path, mask)
                    artifacts.append(path)
                for stage in ('first', 'second'):
                    path = output / 'responses' / stage / f'{image_id}.npy'
                    path.parent.mkdir(parents=True, exist_ok=True)
                    np.save(path, result[f'{stage}_response'])
                    artifacts.append(path)
                path = output / 'regions' / f'{image_id}.npz'
                path.parent.mkdir(exist_ok=True)
                np.savez_compressed(path, labels=result['labels'], sizes=result['sizes'],
                                    first_scores=result['first_region_scores'], second_scores=result['second_region_scores'])
                artifacts.append(path)
                if index <= args.preview_count:
                    path = output / 'examples' / f'image_{image_id:03d}.png'
                    preview(image, result, truth, path)
                    artifacts.append(path)
                diagnostic = dict(image_id=image_id, **result['diagnostics'])
                rows = [dict(image_id=image_id, method=name,
                             **measure(mask, truth, points, selected['single_rc'])) for name, mask in selected.items()]
                write_json(record_path, dict(identity_sha256=identity, diagnostics=diagnostic, metric_rows=rows,
                           artifact_sha256={str(p.relative_to(output)): fingerprint(p) for p in artifacts}))
            metric_rows.extend(rows)
            diagnostics.append(diagnostic)
            for name, mask in selected.items():
                mapped, _ = sample_mask(mask, args.grid, 'stretch')
                counts[name] += mapped.astype(np.uint32)
            print(f'[{index}/{len(ids)}] {image_id}: {"cached" if valid_cache else diagnostic["second_status"]}', flush=True)
        write_csv(output / 'per_image.csv', metric_rows)
        write_csv(output / 'method_comparison.csv', summary(metric_rows, ('method',)))
        write_csv(output / 'diagnostics.csv', diagnostics)
        np.testing.assert_array_equal(counts['dual_rc'], counts['single_rc'] + counts['second_rc'])
        frequency_dir = output / 'frequencies'
        frequency_dir.mkdir(exist_ok=True)
        rectangles, tiles, maxima = [], [], {}
        for name, count in counts.items():
            np.save(frequency_dir / f'{name}_count.npy', count)
            np.save(frequency_dir / f'{name}_frequency.npy', count / len(ids))
            heatmap(count / len(ids), f'{name}: N={len(ids)}').save(frequency_dir / f'{name}_frequency.png')
            maxima[name] = dict(maximum_images=int(count.max()), maximum_frequency=float(count.max() / len(ids)))
            for percent in percentages:
                region, rectangle, row = threshold_rectangle(count, len(ids), percent)
                record = dict(method=name, **row)
                rectangles.append(record)
                folder = output / 'thresholds' / name
                save_mask(folder / f'{percent:02d}_region_mask.png', region)
                save_mask(folder / f'{percent:02d}_rectangle_mask.png', rectangle)
                view = region_view(region, row['bbox_half_open'])
                view.save(folder / f'{percent:02d}_preview.png')
                if name == 'dual_rc':
                    tiles.append(tile(view, f'Frequency >= {percent}%', captions(record, len(ids))))
        sheet(tiles, 4, f'Two-pass RC union | N={len(ids)} | {args.grid} x {args.grid}',
              'Blue: high-frequency pixels | Red outline: bounding rectangle').save(output / 'dual_rc_threshold_overview.png')
        write_json(output / 'rectangles.json', rectangles)
        write_csv(output / 'rectangles.csv', [{**r, 'bbox_half_open': json.dumps(r['bbox_half_open'])} for r in rectangles])
        fixed_rows = []
        for image_id in ids:
            image = read_rgb(images / f'{image_id}.jpg')
            truth = load_truth(data, image_id, image.size, args.evaluation, args.gt_threshold)
            points = reader.read(image_id, image.size) if reader else None
            for row in rectangles:
                box = row['bbox_half_open']
                fixed_rows.append(dict(image_id=image_id, method=row['method'],
                                       frequency_percent=row['frequency_percent'], rectangle_exists=box is not None,
                                       **measure(rectangle_mask(box, args.grid, image.size), truth, points)))
        write_csv(output / 'fixed_per_image.csv', fixed_rows)
        write_csv(output / 'fixed_comparison.csv', summary(fixed_rows, ('method', 'frequency_percent')))
        statuses = {}
        for diagnostic in diagnostics:
            status = diagnostic['second_status']
            statuses[status] = statuses.get(status, 0) + 1
        write_json(output / 'summary.json', dict(images=len(ids), maximum_frequencies=maxima,
                   second_pass_status_counts=statuses, second_min_ratio=args.second_min_ratio,
                   note='No guarantee of human importance or a fixed region at 85% frequency'))
        protocol.update(status='completed', completed_utc=datetime.now(timezone.utc).isoformat())
        write_json(protocol_path, protocol)
    except Exception as exc:
        protocol.update(status='failed', error=str(exc))
        write_json(protocol_path, protocol)
        raise
    finally:
        if reader is not None:
            reader.close()
    print(f'Finished: {output}\nRead examples/, method_comparison.csv and summary.json', flush=True)
    return output


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, default=Path.home() / 'datasets/PASCAL-S')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--start', type=int, default=1)
    parser.add_argument('--count', type=int, default=20)
    parser.add_argument('--second-min-ratio', type=float, default=.1,
                        help='Skip pass-two selection if max remaining raw RC / max first raw RC < ratio (0..1; default .1)')
    parser.add_argument('--grid', type=int, default=320)
    parser.add_argument('--thresholds', type=int, nargs='+', default=DEFAULT_THRESHOLDS)
    parser.add_argument('--preview-count', type=int, default=20)
    parser.add_argument('--evaluation', choices=('full', 'objects', 'none'), default='full')
    parser.add_argument('--gt-threshold', type=int, default=128)
    parser.add_argument('--resume', action='store_true')
    return parser.parse_args(argv)


def main():
    try:
        run(parse_args())
    except (OSError, ValueError, RuntimeError, ImportError) as exc:
        raise SystemExit(f'Error: {exc}') from exc


if __name__ == '__main__':
    main()
