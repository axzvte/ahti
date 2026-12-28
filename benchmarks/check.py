"""Check the standalone benchmark catalog without compiling or running kernels."""
from pathlib import Path
import json
import re

ROOT = Path(__file__).resolve().parent


def check(root=ROOT):
    if not (root / "common/circuit_intrinsics.h").is_file():
        raise ValueError("Missing common header")
    sources = {p.resolve() for p in root.glob("*/src/*.c")}
    seen = set()
    profiles = sorted(root.glob("*/configs/*.json"))
    for path in profiles:
        record = json.loads(path.read_text(encoding="utf-8"))
        src = (path.parent / record["source"]).resolve()
        if src not in sources or src.parent != path.parents[1] / "src":
            raise ValueError(f"{path}: missing or misplaced source file")
        if not re.search(r"\b" + re.escape(record["entry"]) + r"\s*\(", src.read_text(encoding="utf-8")):
            raise ValueError(f"{path}: entry not found in {src.name}")
        seen.add(src)
    if not seen or seen != sources:
        raise ValueError(f"Unmapped source files: {sources - seen}")
    return len(sources), len(profiles)


if __name__ == "__main__":
    kernels, profiles = check()
    print(f"OK: {kernels} kernels, {profiles} profiles")
