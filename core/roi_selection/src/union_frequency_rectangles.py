"""Shared rectangle statistics for RC masks."""
from __future__ import annotations

import numpy as np
from scipy.ndimage import label


def threshold_rectangle(counts, image_count, percent):
    """Integer image counts avoid rounding the frequency before thresholding."""
    required = (percent * image_count + 99) // 100
    region = counts >= required
    ys, xs = np.nonzero(region)
    rectangle = np.zeros_like(region)
    row = dict(frequency_percent=percent, minimum_images=required,
               selected_pixels=int(region.sum()), selected_area_fraction=float(region.mean()),
               bbox_half_open=None, width=None, height=None, rectangle_pixels=None,
               rectangle_area_fraction=None, fill_ratio=None,
               component_count=int(label(region, np.ones((3, 3), dtype=np.uint8))[1]))
    if xs.size:
        left, top = int(xs.min()), int(ys.min())
        right, bottom = int(xs.max()) + 1, int(ys.max()) + 1
        rectangle[top:bottom, left:right] = True
        area = (right-left) * (bottom-top)
        row.update(bbox_half_open=[left, top, right, bottom], width=right-left,
                   height=bottom-top, rectangle_pixels=area,
                   rectangle_area_fraction=area/region.size, fill_ratio=int(region.sum())/area)
    return region, rectangle, row
