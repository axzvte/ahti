"""Audit immutable Git snapshots. Does not check out old branches or read datasets."""
import argparse
from collections import Counter
import csv
from io import BytesIO, StringIO
import json
from pathlib import Path
import subprocess
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
BASE = "c65cfbb1e81f2010490fb5056b5b24a7a9bf195e"
LAYOUT = "f0fcfb789bb11cba1c89be98a09f9e0598996f60"
UPLOAD = "f715d96a352cd8cc6bd4d13e78b5506ec41b3f8a"
ARCHIVE = "8ec4ca9110400a728c51cec6a317167ec348d663"
PREFIX = "experiments/archive/2026-12-25/"
CATALOG = ROOT / "experiments/report_index.csv"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def tree(commit, prefix=""):
    result = {}
    for line in git("ls-tree", "-r", commit).decode().splitlines():
        meta, path = line.split("\t")
        if path.startswith(prefix):
            result[path.removeprefix(prefix)] = meta.split()[2]
    return result


def read_json(oid):
    return json.loads(git("cat-file", "blob", oid))


def check_map():
    old, new = tree(BASE), tree(LAYOUT)
    with (ROOT / "docs/file_mapping.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    counts = Counter()
    pairs = {}
    for row in rows:
        a, b = row["原工程路径 (c65cfbb)"], row["整理后路径 (f0fcfb7)"]
        before, after = old.pop(a) if a else "", new.pop(b) if b else ""
        require((before, after) == (row["原文件 Git 对象"], row["整理版 Git 对象"]), a or b)
        if not a:
            kind = "新增"
        elif not b:
            kind = "无单独对应文件"
            require(row["处理状态"] in {"仅保留在原版本", "已合并", "待核对"}, a)
            if row["处理状态"] == "已合并":
                dest = row["合并到"]
                require(dest == "core/roi_selection/requirements.txt", a)
                deps = git("show", f"{LAYOUT}:{dest}").decode().splitlines()
                require({"numpy", "Pillow", "h5py", "scipy", "scikit-image>=0.24,<0.26"} <= set(deps), a)
        elif a == b:
            kind = "原位保留" if before == after else "原位修改"
        else:
            kind = "仅迁移" if before == after else "迁移并修改"
        require(kind == row["变动类型"] and row["核对依据"] and row["处理状态"], a or b)
        counts[kind] += 1
        if a and b:
            pairs[a] = b
        if b.startswith("benchmarks/") and b.endswith(".json"):
            first, second = read_json(before), read_json(after)
            first["source"] = "../src/" + Path(first["source"]).name
            require(first == second, b)
        if b.endswith("/unit_error_bounds.json"):
            first, second = read_json(before), read_json(after)
            first["sources"] = {k.replace("third_party/evoapproxlib/", "evoapproxlib/add12se/"): v
                                for k, v in first["sources"].items()}
            require(first == second, b)
    require(not old and not new, "Unmapped files")
    require(counts == {"原位保留": 1, "原位修改": 6, "仅迁移": 28, "迁移并修改": 17,
                       "无单独对应文件": 42, "新增": 12}, "Unexpected mapping totals")
    print(f"OK: {len(pairs)} pairs, 42 without standalone target, 12 additions")


def verify_images(path, rows, summary):
    apps = summary["applications"]
    require(set(apps) == {r["application"] for r in rows}, path)
    for app, metrics in apps.items():
        group = [r for r in rows if r["application"] == app]
        require(len(group) == len({r["image"] for r in group}) == metrics["images"], path)
        require(sum(r["status"] == "completed" for r in group) == metrics["completed"], path)
        for flag in ("global_pass", "roi_decreased", "roi_decreased_vs_compensated"):
            require(sum(r[flag] == "True" for r in group) == metrics[flag], path)
        joint = sum(r["global_pass"] == r["roi_decreased"] == "True" for r in group)
        require(joint == metrics["joint_pass"], path)


def reports():
    files = tree(ARCHIVE, PREFIX)
    require(files == tree(UPLOAD, "circuit_processing/results/"), "Report paths or contents changed")
    require(len(files) == 52 and len({p.split("/")[0] for p in files}) == 15, "Unexpected report count")
    yield ["批次", "批次内路径", "Git 对象", "数据行数", "逐应用完成数/记录数", "配置 SHA256", "归档链接"]
    for path, oid in files.items():
        batch, rel = path.split("/", 1)
        name = path.split("/")[-1]
        count = completed = config = ""
        if name == "psnr_results.xlsx":
            with ZipFile(BytesIO(git("cat-file", "blob", oid))) as book:
                require(book.testzip() is None and "xl/workbook.xml" in book.namelist(), path)
        elif name.endswith(".csv"):
            text = git("cat-file", "blob", oid).decode("utf-8-sig")
            rows = list(csv.DictReader(StringIO(text)))
            count = len(rows)
            if name == "images.csv":
                summary = read_json(files[path.removesuffix(name) + "summary.json"])
                verify_images(path, rows, summary)
        elif name == "summary.json":
            data = read_json(oid)
            config = data["config_sha256"]
            completed = " | ".join(f"{app} {v['completed']}/{v['images']}"
                                   for app, v in data["applications"].items())
        url = f"https://github.com/axzvte/ahti/blob/{ARCHIVE}/{PREFIX}{path}"
        yield [batch, rel, oid, count, completed, config, url]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-index", action="store_true", help="Regenerate report_index.csv")
    args = parser.parse_args()
    check_map()
    output = StringIO()
    csv.writer(output, lineterminator="\n").writerows(reports())
    if args.write_index:
        CATALOG.write_text(output.getvalue(), encoding="utf-8-sig", newline="")
    require(CATALOG.read_text(encoding="utf-8-sig") == output.getvalue(), "Report index out of date")
    print("OK: 52 historical reports in 15 batches")


if __name__ == "__main__":
    main()
