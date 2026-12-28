"""Locate PASCAL-S files without depending on the current working directory."""
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[3]


def default_data():
    local = PROJECT / "datasets" / "PASCAL-S"
    previous = Path.home() / "datasets" / "PASCAL-S"
    return previous if not local.exists() and previous.is_dir() else local


def pascal_paths(root):
    root = Path(root)
    if (root / "images").is_dir():
        return root / "images", root / "ground_truth", root / "fixations" / "pascalFix.mat"
    native = root / "datasets"
    return native / "imgs/pascal", native / "masks/pascal", native / "fixations/pascalFix.mat"
