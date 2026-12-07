"""PASCAL-S object/gaze metrics, evaluated at original image coordinates."""
from __future__ import annotations

import csv
from pathlib import Path

import numpy as np

METRICS = ("roi_area_fraction", "precision", "recall", "iou",
           "fixation_point_coverage", "added_area_fraction", "added_precision")


def ratio(numerator: int, denominator: int) -> float | None:
    return float(numerator / denominator) if denominator else None


def measure(mask: np.ndarray, truth: np.ndarray | None = None,
            fixations: tuple[np.ndarray, np.ndarray] | None = None,
            first_mask: np.ndarray | None = None) -> dict:
    """Undefined denominators stay None; all ratios are fractions, not percent."""
    mask = np.asarray(mask, dtype=bool)
    if mask.ndim != 2 or not mask.size:
        raise ValueError("Expected a nonempty two-dimensional mask")
    result = dict.fromkeys(METRICS)
    result["roi_area_fraction"] = float(mask.mean())
    if truth is not None:
        truth = np.asarray(truth, dtype=bool)
        if truth.shape != mask.shape:
            raise ValueError("Prediction and human object mask dimensions differ")
        overlap = int(np.count_nonzero(mask & truth))
        result.update(precision=ratio(overlap, int(mask.sum())),
                      recall=ratio(overlap, int(truth.sum())),
                      iou=ratio(overlap, int(np.count_nonzero(mask | truth))))
    if fixations is not None:
        rows, cols = fixations
        if len(rows) != len(cols):
            raise ValueError("Fixation coordinate arrays differ in length")
        if len(rows):
            if (np.any(rows < 0) or np.any(rows >= mask.shape[0]) or
                    np.any(cols < 0) or np.any(cols >= mask.shape[1])):
                raise ValueError("Fixation coordinates exceed image dimensions")
            result["fixation_point_coverage"] = float(mask[rows, cols].mean())
    if first_mask is not None:
        if first_mask.shape != mask.shape:
            raise ValueError("First-pass and current mask dimensions differ")
        added = mask & ~first_mask
        result["added_area_fraction"] = float(added.mean())
        if truth is not None:
            result["added_precision"] = ratio(int(np.count_nonzero(added & truth)),
                                              int(added.sum()))
    return result


class FixationReader:
    """Original PASCAL-S MATLAB v7.3 fixCell, 1-based [row, column]."""

    def __init__(self, path: Path, expected_images: int = 850):
        try:
            import h5py
        except ImportError as exc:
            raise RuntimeError("Install gaze evaluation dependency: pip install h5py") from exc
        self.file = h5py.File(path, "r")
        if "fixCell" not in self.file:
            self.file.close()
            raise ValueError("pascalFix.mat is missing fixCell")
        self.cells = self.file["fixCell"]
        if self.cells.shape not in ((expected_images, 1), (1, expected_images)):
            self.file.close()
            raise ValueError(f"Expected a row/column of {expected_images} fixation cells")
        self.count = expected_images

    def read(self, image_id: int, size: tuple[int, int]):
        if not 1 <= image_id <= self.count:
            raise ValueError("Invalid fixation image ID")
        ref = (self.cells[image_id - 1, 0] if self.cells.shape[0] == self.count
               else self.cells[0, image_id - 1])
        data = np.asarray(self.file[ref], dtype=np.float64)
        if data.ndim != 2:
            raise ValueError(f"Image {image_id}: fixation data must be two-dimensional")
        # Some original entries have a third auxiliary row; never use it as a weight.
        if data.shape[0] in (2, 3):
            points = data[:2].T
        elif data.shape[1] in (2, 3):
            points = data[:, :2]
        else:
            raise ValueError(f"Image {image_id}: unsupported fixation shape {data.shape}")
        if not np.all(np.isfinite(points)):
            raise ValueError(f"Image {image_id}: nonfinite fixation coordinates")
        rows, cols = points[:, 0].astype(np.int64) - 1, points[:, 1].astype(np.int64) - 1
        width, height = size
        if (np.any(rows < 0) or np.any(rows >= height) or
                np.any(cols < 0) or np.any(cols >= width)):
            raise ValueError(f"Image {image_id}: fixation coordinates outside original image")
        return rows, cols

    def close(self):
        self.file.close()


def rectangle_mask(box: list[int] | None, grid: int,
                   size: tuple[int, int]) -> np.ndarray:
    """Original pixel-center membership in a stretched, half-open grid box."""
    width, height = size
    if box is None:
        return np.zeros((height, width), dtype=bool)
    left, top, right, bottom = box
    x = (np.arange(width) + .5) * grid / width
    y = (np.arange(height) + .5) * grid / height
    return ((y[:, None] >= top) & (y[:, None] < bottom) &
            (x[None, :] >= left) & (x[None, :] < right))


def summary(rows: list[dict], group_fields: tuple[str, ...]) -> list[dict]:
    """Macro averages: one image, one vote; no pooling of pixels/fixations."""
    groups = {}
    for row in rows:
        groups.setdefault(tuple(row[name] for name in group_fields), []).append(row)
    result = []
    for key, subset in groups.items():
        item = dict(zip(group_fields, key))
        item["images"] = len(subset)
        for metric in METRICS:
            values = np.asarray([r[metric] for r in subset if r[metric] is not None], float)
            item[metric] = float(values.mean()) if values.size else None
            item[metric + "_valid_images"] = int(values.size)
        result.append(item)
    return result


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
