"""Check one experiment's sample assignments across one or more local CSVs."""
import argparse
import csv
from pathlib import Path


def check(paths):
    seen = {}
    for path in paths:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = csv.DictReader(stream)
            if rows.fieldnames != ["dataset", "image_id", "split"]:
                raise ValueError(f"{path}: expected dataset,image_id,split")
            count = 0
            for row in rows:
                count += 1
                location = f"{path}:{rows.line_num}"
                if None in row or not all(v and v.strip() for v in row.values()):
                    raise ValueError(f"{location}: malformed or missing field")
                dataset, image_id, split = (v.strip() for v in row.values())
                if dataset not in ("PASCAL-S", "BSDS500") or not image_id.isascii() or not image_id.isdecimal():
                    raise ValueError(f"{location}: expected PASCAL-S or BSDS500 and a numeric ID")
                key = dataset, int(image_id)
                if key[1] < 1 or (dataset == "PASCAL-S" and key[1] > 850):
                    raise ValueError(f"{location}: invalid image ID")
                if key in seen:
                    previous, first = seen[key]
                    issue = "duplicate" if split == previous else "overlap"
                    raise ValueError(f"{location}: {issue} {key}, {previous} ({first}) / {split}")
                seen[key] = split, location
            if not count:
                raise ValueError(f"{path}: empty manifest")
    return len(seen)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifests", nargs="+", type=Path)
    try:
        print(f"OK: {check(parser.parse_args().manifests)} unique samples")
    except (ValueError, OSError, csv.Error) as exc:
        parser.error(str(exc))
