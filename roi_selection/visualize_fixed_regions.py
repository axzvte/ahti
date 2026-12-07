#!/usr/bin/env python3
"""Visualize frequency thresholds of an existing two-pass U2-Net or RC run.

Reads saved integer counts; no model, weights, GT or fixation files are needed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from mask_utils import heatmap, overlay, write_csv, write_json
from roi_evaluation import rectangle_mask

METHOD = "dual_u2net"
EXPERIMENTS = {
    "dual_u2net_comparison": ("dual_u2net", "Two-pass U2-Net union", "两次 U²-Net 并集"),
    "dual_rc_comparison": ("dual_rc", "Two-pass RC union", "两次 RC 并集"),
}
BLUE = (37, 99, 235)
RED = (220, 38, 38)
TILE = 320
GAP = 16


def threshold_regions(counts, image_count, percentages, method=METHOD):
    """Match the experiment's integer ceil threshold and half-open grid boxes."""
    rows, regions, rectangles = [], [], []
    for percent in percentages:
        required = (percent * image_count + 99) // 100
        region = counts >= required
        rectangle = np.zeros_like(region)
        ys, xs = np.nonzero(region)
        box = None
        if xs.size:
            box = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
            left, top, right, bottom = box
            rectangle[top:bottom, left:right] = True
        rows.append(dict(method=method, frequency_percent=percent, minimum_images=required,
                         selected_pixels=int(region.sum()), selected_area_fraction=float(region.mean()),
                         bbox_half_open=box, rectangle_pixels=int(rectangle.sum()),
                         rectangle_area_fraction=float(rectangle.mean())))
        regions.append(region)
        rectangles.append(rectangle)
    return rows, regions, rectangles


def font(size):
    for name in ("DejaVuSans.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default()


def outline(image, box, grid):
    if box is not None:
        left, top, right, bottom = box
        x, y = left * image.width / grid, top * image.height / grid
        ImageDraw.Draw(image).rectangle(
            (x, y, max(x, right * image.width / grid - 1),
             max(y, bottom * image.height / grid - 1)), outline=RED, width=2)
    return image


def region_view(region, box):
    rgb = np.full((*region.shape, 3), 247, np.uint8)
    rgb[region] = BLUE
    view = Image.fromarray(rgb).resize((TILE, TILE), Image.Resampling.NEAREST)
    return outline(view, box, region.shape[0])


def fixed_overlay(image, box, grid):
    # Use the same original pixel-center membership as the quantitative evaluation.
    native = rectangle_mask(box, grid, image.size)
    result = overlay(image, native, RED, opacity=.30)
    ys, xs = np.nonzero(native)
    if xs.size:
        ImageDraw.Draw(result).rectangle(
            (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())), outline=RED, width=2)
        # Pillow may extend a stroke beyond degenerate one-pixel rectangles.
        pixels = np.array(result)
        pixels[~native] = np.asarray(image)[~native]
        result = Image.fromarray(pixels)
    return result


def tile(view, title, lines):
    panel = Image.new("RGB", (TILE, TILE + 120), "white")
    draw = ImageDraw.Draw(panel)
    draw.text((4, 4), title, font=font(20), fill="black")
    for index, line in enumerate(lines):
        draw.text((4, 32 + index * 20), line, font=font(15), fill=(60, 60, 60))
    fitted = ImageOps.contain(view, (TILE, TILE), Image.Resampling.LANCZOS)
    panel.paste(fitted, ((TILE - fitted.width) // 2, 120 + (TILE - fitted.height) // 2))
    return panel


def captions(row, images):
    box = row["bbox_half_open"]
    return [f"At least {row['minimum_images']} / {images} images",
            f"High-frequency area: {100 * row['selected_area_fraction']:.2f}%",
            f"Fixed rectangle area: {100 * row['rectangle_area_fraction']:.2f}%",
            f"Box: {box}" if box is not None else "EMPTY: no fixed rectangle"]


def sheet(tiles, columns, title, legend):
    columns = min(columns, len(tiles))
    height = tiles[0].height
    rows = (len(tiles) + columns - 1) // columns
    canvas = Image.new("RGB", (GAP + columns * (TILE + GAP), 85 + rows * (height + GAP)), "white")
    draw = ImageDraw.Draw(canvas)
    draw.text((GAP, 10), title, font=font(22), fill="black")
    draw.text((GAP, 44), legend, font=font(16), fill=(60, 60, 60))
    for index, panel in enumerate(tiles):
        canvas.paste(panel, (GAP + index % columns * (TILE + GAP), 85 + index // columns * (height + GAP)))
    return canvas


def write_index(output, rows, image_ids, images, method_title="两次 U²-Net 并集"):
    """A local HTML viewer with a threshold slider; all assets stay relative."""
    payload = json.dumps(dict(rows=rows, ids=image_ids), ensure_ascii=True)
    page = '''<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>两次 U²-Net 并集：固定区域对比</title>
<style>
body{font:16px system-ui,sans-serif;max-width:1400px;margin:24px auto;padding:0 20px;color:#1f2937}
label{margin-right:20px}input{width:240px}select{font:inherit}
.views{display:flex;flex-wrap:wrap;gap:20px}.views figure{margin:0;flex:1;min-width:260px}
.views img{width:100%;height:360px;object-fit:contain;background:#f7f7f7}
.overview{max-width:100%;height:auto;border:1px solid #ddd}figcaption{margin:10px 0}
#stats{line-height:1.8}a{color:#1d4ed8}
</style>
<h1>两次 U²-Net 并集：不同频率阈值下的固定区域</h1>
<p>共 IMAGES 张图像；逐图取并集后统计检出频率。蓝色为达到阈值的像素，红色为其外接矩形。</p>
<label>频率阈值 <input id="threshold" type="range" min="0" value="0"><b id="percent"></b></label>
<label id="imageLabel">示例图像 <select id="imageId"></select></label>
<p id="stats"></p><div class="views">
<figure><img id="region"><figcaption>高频像素与固定矩形（统一坐标）</figcaption></figure>
<figure id="originalFigure"><img id="original"><figcaption>原图</figcaption></figure>
<figure id="overlayFigure"><img id="overlay"><figcaption>最终固定矩形在原图上的覆盖</figcaption></figure>
</div>
<h2>全部阈值并排对比</h2><a href="threshold_overview.png"><img class="overview" src="threshold_overview.png"></a>
<div id="examples"></div>
<p><a href="frequency_heatmap.png">频率热图</a> · <a href="rectangles.csv">坐标与面积表</a></p>
<p>坐标为统一网格中的 [left, top, right, bottom)，右、下边界不包含；面积占比按统一网格计算。
频率反映本批图像中的检出次数，不等同于人类注意概率；外接矩形可能包含低频空隙。</p>
<script>
const data = PAYLOAD;
const slider=document.getElementById('threshold'), select=document.getElementById('imageId');
const byId=id=>document.getElementById(id), pad=id=>String(id).padStart(3,'0');
slider.max=data.rows.length-1;
for(const id of data.ids){const o=document.createElement('option');o.value=id;o.textContent=id;select.append(o);}
for(const id of data.ids){const p=document.createElement('p'),a=document.createElement('a');
  a.href=`examples/image_${pad(id)}_thresholds.png`;a.textContent=`图像 ${id}：全部阈值并排对比`;p.append(a);byId('examples').append(p);}
if(!data.ids.length)for(const id of ['imageLabel','originalFigure','overlayFigure'])byId(id).hidden=true;
function update(){const r=data.rows[Number(slider.value)],p=String(r.frequency_percent).padStart(2,'0');
  byId('percent').textContent=r.frequency_percent+'%';
  byId('stats').textContent=`至少 ${r.minimum_images} / IMAGES 张检出；高频像素面积 ${(100*r.selected_area_fraction).toFixed(2)}%；固定矩形面积 ${(100*r.rectangle_area_fraction).toFixed(2)}%；`+
    (r.bbox_half_open?`坐标 [${r.bbox_half_open.join(', ')}]`:'空区域：没有满足阈值的像素');
  byId('region').src=`thresholds/${p}_region_preview.png`;
  if(data.ids.length){const folder=`examples/image_${pad(select.value)}`;
    byId('original').src=folder+'/original.png';byId('overlay').src=folder+'/'+p+'.png';}}
slider.addEventListener('input',update);select.addEventListener('change',update);update();
</script></html>'''
    page = page.replace("两次 U²-Net 并集", method_title)
    page = page.replace("IMAGES", str(images)).replace("PAYLOAD", payload)
    (output / "index.html").write_text(page, encoding="utf-8")


def run(args):
    result = args.result.expanduser().resolve()
    protocol_path = result / "protocol.json"
    protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
    if (protocol.get("experiment") not in EXPERIMENTS or
            protocol.get("status") != "completed" or protocol.get("coordinate_mode") != "stretch"):
        raise ValueError("Expected a completed two-pass U2-Net or RC run with stretch coordinates")
    method, title, method_title = EXPERIMENTS[protocol["experiment"]]
    params = protocol["parameters"]
    ids, grid = params["image_ids"], params["grid"]
    if (not ids or any(type(n) is not int or n < 1 for n in ids) or
            len(set(ids)) != len(ids) or type(grid) is not int or grid < 2):
        raise ValueError("Invalid image IDs or grid in protocol.json")
    percentages = sorted(set(args.thresholds if args.thresholds is not None
                             else params.get("frequency_percentages", list(range(80, 91)))))
    if (not percentages or any(not 1 <= p <= 100 for p in percentages)
            or args.preview_count < 0 or not 1 <= args.columns <= 8):
        raise ValueError("Use integer thresholds 1..100, preview count >= 0 and columns 1..8")
    count_path = result / "frequencies" / f"{method}_count.npy"
    counts = np.load(count_path, allow_pickle=False)
    if (counts.shape != (grid, grid) or not np.issubdtype(counts.dtype, np.integer)
            or np.any(counts < 0) or np.any(counts > len(ids))):
        raise ValueError("Invalid counts: expected a grid of integer image counts in 0..N")
    example_ids = list(dict.fromkeys(args.image_ids)) if args.image_ids is not None else ids[:args.preview_count]
    if not set(example_ids) <= set(ids):
        raise ValueError("Example image IDs must belong to this experiment")
    data = (args.data if args.data is not None else Path(params["data"])).expanduser().resolve()
    image_dir = data / "datasets/imgs/pascal"
    image_paths = {n: image_dir / f"{n}.jpg" for n in example_ids}
    for path in image_paths.values():
        if not path.is_file():
            raise FileNotFoundError(f"Missing original: {path}; use --data for a moved dataset, or --preview-count 0")
    output = (args.output if args.output is not None else result / "fixed_region_visualization").expanduser().resolve()
    if (result.is_relative_to(output) or output.is_relative_to(image_dir) or image_dir.is_relative_to(output)):
        raise ValueError("Visualization output must be separate from experiment inputs and original images")
    if output.exists():
        raise ValueError(f"Output already exists: {output}; choose another --output directory")
    rows, regions, rectangles = threshold_regions(counts, len(ids), percentages, method)
    output.mkdir(parents=True)
    threshold_dir = output / "thresholds"
    threshold_dir.mkdir()
    tiles = []
    for row, region, rectangle in zip(rows, regions, rectangles):
        percent = row["frequency_percent"]
        for suffix, mask in (("region", region), ("rectangle", rectangle)):
            Image.fromarray(mask.astype(np.uint8) * 255).save(threshold_dir / f"{percent:02d}_{suffix}_mask.png")
        view = region_view(region, row["bbox_half_open"])
        view.save(threshold_dir / f"{percent:02d}_region_preview.png")
        tiles.append(tile(view, f"Frequency >= {percent}%", captions(row, len(ids))))
    sheet(tiles, args.columns, f"{title} | N={len(ids)} | {grid} x {grid}",
          "Blue: high-frequency pixels | Red outline: final bounding rectangle").save(output / "threshold_overview.png")
    heatmap(counts / len(ids), f"{title}: N={len(ids)}").save(output / "frequency_heatmap.png")
    for image_id, path in image_paths.items():
        with Image.open(path) as source:
            original = source.convert("RGB")
        folder = output / "examples" / f"image_{image_id:03d}"
        folder.mkdir(parents=True)
        original.save(folder / "original.png")
        views = [tile(original, f"Original | image {image_id}", ["Same original for every threshold", "Aspect ratio preserved"])]
        for row in rows:
            view = fixed_overlay(original, row["bbox_half_open"], grid)
            view.save(folder / f"{row['frequency_percent']:02d}.png")
            views.append(tile(view, f"Frequency >= {row['frequency_percent']}%", captions(row, len(ids))))
        sheet(views, args.columns, f"{title} fixed rectangles | image {image_id} | N={len(ids)}",
              "Red fill: entire final rectangle | Areas refer to the common grid").save(
                  output / "examples" / f"image_{image_id:03d}_thresholds.png")
        print(f"Rendered example {image_id}", flush=True)
    write_json(output / "rectangles.json", rows)
    write_csv(output / "rectangles.csv", [{**r, "bbox_half_open": json.dumps(r["bbox_half_open"])} for r in rows])
    write_index(output, rows, example_ids, len(ids), method_title)
    write_json(output / "manifest.json", dict(
        schema=1, method=method, source_result=str(result), images=len(ids), grid=grid,
        thresholds=percentages, example_image_ids=example_ids, data=str(data),
        source_sha256={str(p.relative_to(result)): hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in (protocol_path, count_path)},
        coordinate_mode="stretch", rectangle_coordinates="0-based half-open [left,top,right,bottom)",
        interpretation="in-sample selection frequency; not human attention probability"))
    print(f"Finished: {output}\nOpen index.html or threshold_overview.png", flush=True)
    return output


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--result", type=Path, required=True, help="Completed dual_u2net_experiment.py or dual_rc_experiment.py output")
    parser.add_argument("--data", type=Path, help="PASCAL-S root; defaults to the saved protocol path")
    parser.add_argument("--output", type=Path, help="New directory; defaults to RESULT/fixed_region_visualization")
    parser.add_argument("--thresholds", type=int, nargs="+", help="Frequency percentages 1..100; default: saved experiment thresholds")
    parser.add_argument("--image-ids", type=int, nargs="+", help="Specific experiment image IDs for original overlays")
    parser.add_argument("--preview-count", type=int, default=6, help="First N examples; 0 disables originals; --image-ids overrides")
    parser.add_argument("--columns", type=int, default=4, help="Panels per overview row (1..8)")
    return parser.parse_args(argv)


def main():
    try:
        run(parse_args())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise SystemExit(f"Error: {exc}") from exc


if __name__ == "__main__":
    main()
