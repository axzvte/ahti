"""Two RC passes on one unchanged region segmentation.

Pass two excludes first-pass regions as both candidates and references, then
renormalizes the area weights over the remaining regions. This is an experimental
extension of the existing RC implementation, not a claim made by the RC paper.
"""
from __future__ import annotations

import numpy as np
from scipy.spatial.distance import cdist
from skimage.segmentation import felzenszwalb

from color_saliency import RC_PARAMS, quantize_colors, validate_rgb
from mask_utils import otsu_mask


def extract_regions(rgb):
    """Match compute_rc's segmentation/features; reuse the contrast matrix twice."""
    image = validate_rgb(rgb)
    labels = felzenszwalb(image.astype(float) / 255,
                         scale=RC_PARAMS['segmentation_scale'],
                         sigma=RC_PARAMS['segmentation_sigma'],
                         min_size=RC_PARAMS['min_size'], channel_axis=-1)
    _, inverse = np.unique(labels.ravel(), return_inverse=True)
    labels = inverse.reshape(labels.shape)
    sizes = np.bincount(inverse)
    color_ids, colors = quantize_colors(image)
    hist = np.zeros((len(sizes), len(colors)), float)
    np.add.at(hist, (inverse, color_ids.ravel()), 1)
    hist /= sizes[:, None]
    yy, xx = np.indices(labels.shape)
    height, width = labels.shape
    centers = np.column_stack([
        np.bincount(inverse, weights=(xx.ravel() + .5) / width) / sizes,
        np.bincount(inverse, weights=(yy.ravel() + .5) / height) / sizes])
    distances = hist @ cdist(colors, colors) @ hist.T
    spatial = np.exp(-cdist(centers, centers) / RC_PARAMS['spatial_denominator'])
    np.fill_diagonal(spatial, 0)
    return labels, sizes, spatial * distances


def select_two_pass(labels, sizes, contrast, min_second_ratio=.1):
    """Pixel-weighted Otsu per pass, restricted to valid pixels in pass two.

    min_second_ratio gates the maximum remaining raw score relative to the first
    maximum. It is a configurable heuristic, not a calibrated importance cutoff.
    """
    labels, sizes, contrast = np.asarray(labels), np.asarray(sizes), np.asarray(contrast)
    n = len(sizes)
    if (labels.ndim != 2 or not labels.size or not np.issubdtype(labels.dtype, np.integer)
            or np.any(labels < 0) or np.any(labels >= n) or sizes.ndim != 1
            or contrast.shape != (n, n) or not np.all(np.isfinite(contrast))
            or np.any(contrast < -1e-8) or not np.all(np.isfinite(sizes)) or np.any(sizes <= 0)
            or not np.array_equal(np.bincount(labels.ravel(), minlength=n), sizes)
            or not np.isfinite(min_second_ratio) or not 0 <= min_second_ratio <= 1):
        raise ValueError('Invalid region labels, sizes, contrast matrix or second-pass ratio')
    first_scores = np.maximum(contrast @ (sizes / sizes.sum()), 0)
    first_response = first_scores[labels].astype(np.float32)
    first, first_threshold = otsu_mask(first_response)
    selected = np.zeros(n, bool)
    selected[np.unique(labels[first])] = True
    active = ~selected
    valid = active[labels]
    second_scores = np.zeros(n, float)
    second = np.zeros_like(first)
    second_threshold = None
    ratio = None
    if not first.any():
        status = 'empty_first_mask'
    elif active.sum() < 2:
        status = 'fewer_than_two_remaining_regions'
    else:
        # No pixel filling, no new image boundaries, and no contribution from
        # selected regions as references. Their candidate scores also stay zero.
        weights = sizes[active] / sizes[active].sum()
        second_scores[active] = np.maximum(contrast[np.ix_(active, active)] @ weights, 0)
        ratio = float(second_scores[active].max() / first_scores.max())
        if ratio < min_second_ratio:
            status = 'weak_remaining_contrast'
        else:
            valid_scores = second_scores[labels][valid].astype(np.float32)
            selection, second_threshold = otsu_mask(valid_scores)
            second[valid] = selection
            status = 'selected' if second.any() else 'constant_remaining_response'
    second_response = second_scores[labels].astype(np.float32)
    diagnostics = dict(
        regions=n, first_selected_regions=int(selected.sum()), remaining_regions=int(active.sum()),
        first_otsu_threshold=first_threshold, second_otsu_threshold=second_threshold,
        first_score_max=float(first_scores.max()), second_score_max=float(second_scores.max()),
        second_to_first_max_ratio=ratio, second_min_ratio=float(min_second_ratio), second_status=status,
        first_area_fraction=float(first.mean()), second_area_fraction=float(second.mean()),
        union_area_fraction=float((first | second).mean()),
        overlap_pixels=int(np.count_nonzero(first & second)))
    return dict(labels=labels, sizes=sizes, first_region_scores=first_scores,
                second_region_scores=second_scores, first_response=first_response,
                second_response=second_response, first_mask=first, second_mask=second,
                union_mask=first | second, valid_mask=valid, diagnostics=diagnostics)


def detect_two_pass_rc(rgb, min_second_ratio=.1):
    return select_two_pass(*extract_regions(rgb), min_second_ratio=min_second_ratio)
