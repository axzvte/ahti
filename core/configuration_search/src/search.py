"""Inspect or select static benchmark assignments without changing source JSON."""
import argparse
import json
from pathlib import Path

from unit_policy import select

ROOT = Path(__file__).resolve().parents[3]
METADATA = ROOT / "ip_library" / "metadata"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def profiles():
    return {p.stem: p for p in sorted((ROOT / "benchmarks").glob("*/configs/*.json"))}


def report(path, limit):
    profile = read(path)
    if not (path.parent / profile["source"]).is_file():
        raise ValueError(f"Missing source for {path.name}")
    bounds = read(METADATA / "unit_error_bounds.json")["units"]
    areas = read(METADATA / "nangate45_unit_costs.json")
    chosen = select(profile, bounds, areas, limit)
    costs = areas["unit_area_um2"]
    changes = []
    for before, after in zip(profile["baseline"], chosen["baseline"]):
        old, new = before["unit"], after["unit"]
        if old != new:
            changes.append(dict(node=before["node"], before=old, after=new,
                                wce_before=bounds[old]["wce"], wce_after=bounds[new]["wce"],
                                unit_area_before_um2=costs[old], unit_area_after_um2=costs[new]))
    return dict(config=path.relative_to(ROOT).as_posix(), max_wce=limit,
                groups=len(chosen["baseline"]), changes=changes, baseline=chosen["baseline"])


def main():
    catalog = profiles()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", nargs="?", choices=sorted(catalog))
    parser.add_argument("--max-wce", type=int, help="additional limit per approximate group")
    args = parser.parse_args()
    if not args.config:
        if args.max_wce is not None:
            parser.error("provide a configuration name with --max-wce")
        for name, path in catalog.items():
            print(name, path.relative_to(ROOT).as_posix())
        return
    try:
        print(json.dumps(report(catalog[args.config], args.max_wce), indent=2))
    except (KeyError, ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
