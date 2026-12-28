"""Register an existing image dataset or import its data files. Standard library only."""
import argparse
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tarfile
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent
URLS = {
    "PASCAL-S": "https://cbs.ic.gatech.edu/salobj/download/salObj.zip",
    "BSDS500": "https://www2.eecs.berkeley.edu/Research/Projects/CS/vision/grouping/BSR/BSR_bsds500.tgz",
}
SIZES = {"train": 200, "val": 100, "test": 200}


def nonempty(path):
    return path.is_file() and path.stat().st_size > 0


def inspect(root, name):
    if name == "PASCAL-S":
        for group, suffix in (("images", ".jpg"), ("ground_truth", ".png")):
            missing = [i for i in range(1, 851) if not nonempty(root / group / f"{i}{suffix}")]
            if missing:
                raise ValueError(f"{group}: {len(missing)} missing or empty, first IDs {missing[:5]}")
        gaze = nonempty(root / "fixations/pascalFix.mat")
        return "850 image/mask pairs, fixation file " + ("present" if gaze else "missing (optional)")
    for part, expected in SIZES.items():
        images = {p.stem for p in (root / "images" / part).glob("*.jpg") if nonempty(p)}
        truth = {p.stem for p in (root / "ground_truth" / part).glob("*.mat") if nonempty(p)}
        if len(images) != expected or images != truth:
            raise ValueError(f"{part}: expected {expected} pairs, got {len(images)} images, "
                             f"{len(truth)} labels, {len(images ^ truth)} unmatched IDs")
    return "500 image/annotation pairs"


def import_directory(source, name, dest, copy=False):
    if not source.is_dir():
        raise ValueError(f"Directory not found: {source}")
    if name == "PASCAL-S":
        variants = [
            {"images": "images", "ground_truth": "ground_truth", "fixations": "fixations"},
            {"images": "imgs/pascal", "ground_truth": "masks/pascal", "fixations": "fixations"},
        ]
        roots = [source, source / "datasets", source / "salObj/datasets"]
    else:
        variants = [{"images": "images", "ground_truth": k} for k in ("ground_truth", "groundTruth")]
        roots = [source, source / "data", source / "BSDS500/data", source / "BSR/BSDS500/data"]
    for root in roots:
        for mapping in variants:
            if all((root / mapping[k]).is_dir() for k in ("images", "ground_truth")):
                for target, relative in mapping.items():
                    folder = root / relative
                    if not folder.is_dir():
                        continue
                    if copy:
                        suffix = {"images": ".jpg", "fixations": ".mat",
                                  "ground_truth": ".png" if name == "PASCAL-S" else ".mat"}[target]
                        parts = SIZES if name == "BSDS500" else ("",)
                        for part in parts:
                            out = dest / target / part
                            out.mkdir(parents=True, exist_ok=True)
                            for item in (folder / part).glob("*" + suffix):
                                if item.is_file() and (item.stem.isdecimal() or item.name == "pascalFix.mat"):
                                    shutil.copyfile(item, out / item.name)
                    else:
                        (dest / target).symlink_to(folder.resolve(), target_is_directory=True)
                return
    raise ValueError(f"Unrecognized {name} directory: {source}")


def member_path(name, item):
    # Construct new relative names exclusively from known groups and numeric IDs.
    if name == "PASCAL-S":
        for group, pattern in (
            ("images", r"(?:^|/)imgs/pascal/([1-9][0-9]{0,2}\.jpg)$"),
            ("ground_truth", r"(?:^|/)masks/pascal/([1-9][0-9]{0,2}\.png)$"),
            ("fixations", r"(?:^|/)fixations/(pascalFix\.mat)$"),
        ):
            match = re.search(pattern, item)
            if match:
                return Path(group, match[1])
    else:
        match = re.search(r"(?:^|/)(images|groundTruth)/(train|val|test)/([0-9]+)\.(jpg|mat)$", item)
        if match:
            group, split, stem, ext = match.groups()
            if (group, ext) in {("images", "jpg"), ("groundTruth", "mat")}:
                return Path("images" if ext == "jpg" else "ground_truth", split, stem + "." + ext)
    return None


def unpack(archive, name, dest):
    total = 0

    def copy(item, size, reader):
        nonlocal total
        if PurePosixPath(item).is_absolute() or ".." in PurePosixPath(item).parts:
            return
        relative = member_path(name, item)
        if relative is None:
            return
        total += size
        if size <= 0 or total > 4 * 1024**3:
            raise ValueError(f"Invalid size at {item}")
        target = dest / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        with reader() as data, target.open("xb") as stream:
            shutil.copyfileobj(data, stream)
        if target.stat().st_size != size:
            raise ValueError(f"Incomplete member: {item}")

    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            for entry in z.infolist():
                if not entry.is_dir():
                    copy(entry.filename, entry.file_size, lambda: z.open(entry))
    else:
        with tarfile.open(archive, "r:*") as tar:
            for entry in tar:
                if entry.isfile():
                    copy(entry.name, entry.size, lambda: tar.extractfile(entry))


def install(name, source=None, download=False, root=ROOT, copy=False):
    target = root / name
    if os.path.lexists(target):
        raise FileExistsError(f"{target} already exists. Use check to inspect it.")
    with tempfile.TemporaryDirectory(prefix=".import-", dir=root) as tmp:
        stage = Path(tmp) / "data"
        stage.mkdir()
        if download:
            source = Path(tmp) / "archive"
            with urllib.request.urlopen(URLS[name], timeout=60) as response, source.open("xb") as out:
                if not response.geturl().startswith("https://"):
                    raise ValueError("Expected HTTPS")
                while block := response.read(1024 * 1024):
                    out.write(block)
                    if out.tell() > 3 * 1024**3:
                        raise ValueError("Archive exceeds 3 GiB")
        if source.is_dir():
            import_directory(source, name, stage, copy)
        elif source.is_file():
            unpack(source, name, stage)
        else:
            raise FileNotFoundError(source)
        summary = inspect(stage, name)
        if os.path.lexists(target):
            raise FileExistsError(target)
        stage.rename(target)
        return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("import", "download", "check"))
    parser.add_argument("dataset", choices=tuple(URLS))
    parser.add_argument("source", nargs="?", type=Path)
    parser.add_argument("--copy", action="store_true", help="Copy from directories instead of linking")
    args = parser.parse_args()
    if args.copy and (args.action != "import" or not args.source or not args.source.is_dir()):
        parser.error("--copy requires an existing source directory")
    if (args.action == "import") != (args.source is not None):
        parser.error("Only import requires a directory or archive")
    try:
        if args.action == "check":
            summary = inspect(ROOT / args.dataset, args.dataset)
        else:
            summary = install(args.dataset, args.source, args.action == "download", copy=args.copy)
    except (OSError, ValueError, tarfile.TarError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"{args.dataset}: {exc}\n")
    print(f"{args.dataset}: {summary}")


if __name__ == "__main__":
    main()
