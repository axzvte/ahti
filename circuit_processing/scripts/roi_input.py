"""Read a validated fixed rectangle from legacy union or two-pass RC output."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np


def load_roi_rectangle(run, threshold):
    """Read the original statistics directory, never a visualization directory.

    Two-pass RC requires its saved integer counts so stale coordinates cannot be
    silently used as a different threshold. Legacy unions retain support for
    archived protocol/rectangle-only results, recording that counts were absent.
    """
    if type(threshold) is not int or not 1 <= threshold <= 100:
        raise ValueError('ROI frequency threshold must be an integer in 1..100')
    run = Path(run).expanduser().resolve()
    protocol_path, rectangles_path = run / 'protocol.json', run / 'rectangles.json'
    try:
        protocol = json.loads(protocol_path.read_text(encoding='utf-8'))
        rows = json.loads(rectangles_path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise ValueError('Expected protocol.json and rectangles.json in the original ROI run directory') from exc
    if protocol.get('status') != 'completed' or protocol.get('coordinate_mode') != 'stretch':
        raise ValueError('Expected a completed ROI run using stretch coordinates')
    experiment = protocol.get('experiment')
    if experiment == 'dual_rc_comparison':
        parameters = protocol.get('parameters', {})
        grid, ids = parameters.get('grid'), parameters.get('image_ids')
        if (not isinstance(ids, list) or not ids or any(type(n) is not int or n < 1 for n in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError('Invalid image IDs in the two-pass RC protocol')
        method, images = 'dual_rc', len(ids)
        require_counts = True
    elif experiment is None and protocol.get('feature') == 'rc':
        grid, images = protocol.get('grid'), protocol.get('count')
        method, experiment = 'union', 'legacy_u2net_rc_union'
        require_counts = False
    else:
        raise ValueError('Expected a legacy RC union or dual_rc_comparison ROI run')
    if type(grid) is not int or grid != 320:
        raise ValueError('The circuit pipeline requires a 320x320 ROI grid')
    if type(images) is not int or images < 1:
        raise ValueError('ROI image count must be positive')
    if not isinstance(rows, list):
        raise ValueError('Expected a rectangle row list')
    matches = [r for r in rows if isinstance(r, dict) and r.get('method') == method
               and type(r.get('frequency_percent')) is int and r['frequency_percent'] == threshold]
    if len(matches) != 1 or matches[0].get('bbox_half_open') is None:
        raise ValueError(f'The selected {method} threshold has no unique nonempty rectangle')
    row, box = matches[0], matches[0]['bbox_half_open']
    if (not isinstance(box, list) or len(box) != 4 or any(type(v) is not int for v in box)
            or not 0 <= box[0] < box[2] <= grid or not 0 <= box[1] < box[3] <= grid):
        raise ValueError('Invalid half-open ROI rectangle')
    required = (threshold * images + 99) // 100
    count_path = run / 'frequencies' / f'{method}_count.npy'
    selected = row.get('selected_pixels')
    paths = [protocol_path, rectangles_path]
    if count_path.is_file():
        try:
            counts = np.load(count_path, allow_pickle=False)
        except (OSError, ValueError) as exc:
            raise ValueError(f'Cannot read ROI integer counts: {count_path}') from exc
        if (counts.shape != (grid, grid) or not np.issubdtype(counts.dtype, np.integer)
                or np.any(counts < 0) or np.any(counts > images)):
            raise ValueError('Invalid ROI counts: expected a 320x320 integer array in 0..N')
        region = counts >= required
        ys, xs = np.nonzero(region)
        actual_box = ([int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
                      if xs.size else None)
        if (actual_box != box or row.get('minimum_images', required) != required
                or row.get('selected_pixels', int(region.sum())) != int(region.sum())):
            raise ValueError('ROI rectangle/threshold differs from the saved integer counts')
        selected = int(region.sum())
        paths.append(count_path)
    elif require_counts:
        raise ValueError(f'Two-pass RC needs its original integer counts: {count_path}')
    if selected is not None and (type(selected) is not int or not 0 < selected <= grid**2):
        raise ValueError('Invalid high-frequency selected pixel count')
    area = (box[2] - box[0]) * (box[3] - box[1])
    return dict(selection='bounding_rectangle', experiment=experiment, method=method,
                run=str(run), grid=grid, images=images, frequency_percent=threshold,
                minimum_images=required, bbox_half_open=box,
                selected_pixels=selected, selected_area_fraction=selected / grid**2 if selected is not None else None,
                rectangle_pixels=area, rectangle_area_fraction=area / grid**2,
                counts_verified=count_path.is_file(),
                sha256={p.relative_to(run).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths})
