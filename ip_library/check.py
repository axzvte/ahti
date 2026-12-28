"""Verify that IP sources still match their recorded metadata."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def check(root=ROOT):
    bounds = json.loads((root / "metadata/unit_error_bounds.json").read_text(encoding="utf-8"))
    costs = json.loads((root / "metadata/nangate45_unit_costs.json").read_text(encoding="utf-8"))
    files = {p.relative_to(root).as_posix() for p in root.glob("evoapproxlib/add12se/*.c")}
    expected = {f"evoapproxlib/add12se/add12se_{key}.c" for key in bounds["units"]}
    if not files or files != expected or not expected.issubset(bounds["sources"]):
        raise ValueError("IP metadata does not match source files")
    if set(bounds["units"]) - set(costs["unit_area_um2"]):
        raise ValueError("Missing area metadata")
    for rel, expected_hash in bounds["sources"].items():
        path = (root / rel).resolve()
        if not path.is_relative_to(root) or hashlib.sha256(path.read_bytes()).hexdigest() != expected_hash:
            raise ValueError(f"Source changed: {rel}")
    return len(files)


if __name__ == "__main__":
    print(f"OK: {check()} IP sources")
