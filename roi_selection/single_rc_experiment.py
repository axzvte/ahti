#!/usr/bin/env python3
"""Run only the first RC pass, or rethreshold its saved counts on the same grid."""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image

from mask_utils import heatmap, otsu_mask, sample_mask, write_csv, write_json
from visualize_fixed_regions import captions, region_view, sheet, threshold_regions, tile

GRID = 320
PERCENTAGES = tuple(range(80, 101))
HERE = Path(__file__).resolve().parent


def first_counts(data, ids):
    # Lazy import so reusing the first-pass counts needs only Pillow and NumPy.
    from color_saliency import RC_PARAMS, compute_rc

    paths = [data / 'datasets/imgs/pascal' / f'{n}.jpg' for n in ids]
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(f'Missing PASCAL-S image: {path}')
    counts = np.zeros((GRID, GRID), np.uint32)
    for index, path in enumerate(paths, 1):
        with Image.open(path) as source:
            response = compute_rc(np.asarray(source.convert('RGB'), dtype=np.uint8))
        mask, _ = otsu_mask(response)
        mapped, _ = sample_mask(mask, GRID, 'stretch')
        counts += mapped
        if index == 1 or index % 10 == 0 or index == len(ids):
            print(f'Single RC: {index}/{len(ids)}', flush=True)
    return counts, dict(mode='originals', data=str(data), rc_parameters=RC_PARAMS)


def saved_counts(result, ids):
    protocol = json.loads((result / 'protocol.json').read_text(encoding='utf-8'))
    params = protocol['parameters']
    if (protocol.get('experiment') != 'dual_rc_comparison'
            or protocol.get('status') != 'completed'
            or protocol.get('coordinate_mode') != 'stretch'
            or 'single_rc' not in protocol.get('methods', [])
            or params.get('image_ids') != ids or params.get('grid') != GRID):
        raise ValueError(f'Expected a completed dual RC run for image IDs 1..{len(ids)} '
                         f'with a {GRID}x{GRID} stretch grid')
    path = result / 'frequencies/single_rc_count.npy'
    counts = np.load(path, allow_pickle=False)
    if (counts.shape != (GRID, GRID) or not np.issubdtype(counts.dtype, np.integer)
            or np.any(counts < 0) or np.any(counts > len(ids))):
        raise ValueError(f'Invalid first-pass counts in {path}')
    return counts, dict(mode='saved_first_pass', path=str(path),
                        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                        rc_parameters=params.get('rc_parameters'))


def write_page(output, rows, n, peak):
    # Static, local HTML: each threshold links to the corresponding full-size PNG.
    cards = []
    for row in rows:
        p = row['frequency_percent']
        box = row['bbox_half_open']
        label = str(box) if box else '无满足阈值的像素'
        cards.append(f'''<article><h2>频率 ≥ {p}%</h2>
<p>至少 {row['minimum_images']} / {n} 张<br>
高频像素 {100 * row['selected_area_fraction']:.4f}% · 矩形 {100 * row['rectangle_area_fraction']:.4f}%<br>
{label}</p>
<a href="thresholds/{p}_region_preview.png"><img src="thresholds/{p}_region_preview.png"
alt="{p}% 高频区域"></a></article>''')
    page = f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>单次 RC · 频率与固定矩形</title>
<style>
body{{max-width:1400px;margin:2em auto;padding:0 16px;font:16px/1.6 system-ui;color:#172338}}
main{{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr))}}
article{{padding:12px;border:1px solid #dae1ea;border-radius:8px}}h2,p{{margin:0 0 8px}}
img{{display:block;width:100%}}a{{color:#1751b5}}
</style><h1>单次 RC · 80%–100%</h1>
<p>{n} 张图像，{GRID} × {GRID} 网格。最高检出频率为 {peak}/{n}（{100*peak/n:.4f}%）。</p>
<p>蓝色为达到阈值的像素，红框为外接矩形。坐标从 0 开始，右、下边界不包含。</p>
<p><a href="threshold_overview.png">总览图</a> · <a href="frequency_heatmap.png">频率热图</a>
 · <a href="rectangles.csv">坐标与面积表</a></p>
<main>{''.join(cards)}</main></html>'''
    (output / 'index.html').write_text(page, encoding='utf-8')


def run(args):
    if not 1 <= args.count <= 850:
        raise ValueError('--count must be in 1..850')
    ids = list(range(1, args.count + 1))
    output = (args.output or HERE / 'results' / datetime.now().strftime(
        f'single_rc_{args.count}_%Y%m%d_%H%M%S_%f')).expanduser().resolve()
    if output.exists():
        raise ValueError(f'Output already exists: {output}. Choose a new directory.')
    if args.from_dual:
        source = args.from_dual.expanduser().resolve()
        if output.is_relative_to(source):
            raise ValueError('Keep output outside the original dual RC run')
        counts, provenance = saved_counts(source, ids)
    else:
        data = (args.data or Path.home() / 'datasets/PASCAL-S').expanduser().resolve()
        if output.is_relative_to(data / 'datasets/imgs/pascal'):
            raise ValueError('Keep output outside the original image directory')
        counts, provenance = first_counts(data, ids)

    rows, regions, boxes = threshold_regions(counts, args.count, PERCENTAGES, 'single_rc')
    peak = int(counts.max())
    output.mkdir(parents=True)
    folder = output / 'thresholds'
    folder.mkdir()
    np.save(output / 'single_rc_count.npy', counts)
    heatmap(counts / args.count, f'Single RC | N={args.count}').save(output / 'frequency_heatmap.png')
    panels = []
    for row, region, box in zip(rows, regions, boxes):
        p = row['frequency_percent']
        for name, mask in [('region', region), ('rectangle', box)]:
            Image.fromarray(mask.astype(np.uint8) * 255).save(folder / f'{p}_{name}_mask.png')
        view = region_view(region, row['bbox_half_open'])
        view.save(folder / f'{p}_region_preview.png')
        panels.append(tile(view, f'Frequency >= {p}%', captions(row, args.count)))
    sheet(panels, 4, f'Single RC | N={args.count} | {GRID} x {GRID}',
          'Blue: high-frequency pixels | Red outline: bounding rectangle').save(output / 'threshold_overview.png')
    write_json(output / 'rectangles.json', rows)
    write_csv(output / 'rectangles.csv', [
        {**r, 'bbox_half_open': json.dumps(r['bbox_half_open'])} for r in rows])
    write_page(output, rows, args.count, peak)
    write_json(output / 'summary.json', dict(
        method='single_rc', source=provenance, image_ids=ids, grid=GRID, coordinate_mode='stretch',
        thresholds=PERCENTAGES, maximum_images=peak, maximum_frequency=peak / args.count,
        rectangle_coordinates='0-based half-open [left,top,right,bottom)'))
    print(f'Peak: {peak}/{args.count} ({100*peak/args.count:.4f}%)')
    if not rows[0]['selected_pixels']:
        print('No pixel reached 80%. All 21 rectangles are empty. See frequency_heatmap.png.')
    print(f'Finished: {output}\nOpen index.html or threshold_overview.png')
    return output


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--data', type=Path, help='PASCAL-S root (default: ~/datasets/PASCAL-S)')
    source.add_argument('--from-dual', type=Path, help='Read only the first-pass count map of a completed dual RC run')
    parser.add_argument('--count', type=int, default=850, help='Images 1..N (default 850)')
    parser.add_argument('--output', type=Path, help='New output folder (default: timestamped under roi_selection/results)')
    return parser.parse_args(argv)


if __name__ == '__main__':
    try:
        run(parse_args())
    except (OSError, ValueError, KeyError, ImportError) as exc:
        raise SystemExit(f'Error: {exc}') from exc
