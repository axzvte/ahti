"""Validate rethresholding completed runs without invoking U2-Net."""
import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from visualize_fixed_regions import parse_args, run, threshold_regions


class FixedRegionTests(unittest.TestCase):
    def fixture(self, root):
        result = root / "experiment"
        (result / "frequencies").mkdir(parents=True)
        # 80%: two disconnected points; 85%: one; 90%: empty.
        counts = np.zeros((4, 4), np.uint32)
        counts[1, 1], counts[2, 3] = 723, 680
        np.save(result / "frequencies/dual_u2net_count.npy", counts)
        protocol = dict(status="completed", experiment="dual_u2net_comparison",
                        coordinate_mode="stretch", parameters=dict(
                            image_ids=list(range(1, 851)), grid=4, data="/missing/old/path"))
        (result / "protocol.json").write_text(json.dumps(protocol), encoding="utf-8")
        image_dir = root / "relocated/datasets/imgs/pascal"
        image_dir.mkdir(parents=True)
        Image.new("RGB", (8, 4), (20, 100, 150)).save(image_dir / "1.jpg")
        return result, root / "relocated"

    def test_integer_threshold_boundary_gaps_and_empty_region(self):
        counts = np.zeros((4, 4), np.uint32)
        counts[1, 1], counts[2, 3] = 723, 680
        rows, regions, rectangles = threshold_regions(counts, 850, [80, 85, 90])
        self.assertEqual([r["minimum_images"] for r in rows], [680, 723, 765])
        self.assertEqual(rows[0]["bbox_half_open"], [1, 1, 4, 3])
        self.assertEqual(rows[0]["selected_pixels"], 2)
        self.assertEqual(rows[0]["rectangle_pixels"], 6)
        self.assertTrue(rectangles[0][1, 2])  # Low-frequency gap belongs to the rectangle.
        self.assertFalse(regions[0][1, 2])
        self.assertEqual(rows[1]["bbox_half_open"], [1, 1, 2, 2])
        self.assertIsNone(rows[2]["bbox_half_open"])
        self.assertEqual(rows[2]["rectangle_area_fraction"], 0)
        self.assertFalse(rectangles[2].any())

    def test_completed_run_outputs_overviews_native_overlays_and_preserves_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result, data = self.fixture(root)
            before = {p: hashlib.sha256(p.read_bytes()).hexdigest()
                      for p in result.rglob("*") if p.is_file()}
            args = parse_args(["--result", str(result), "--data", str(data),
                               "--thresholds", "80", "85", "90", "--image-ids", "1"])
            with contextlib.redirect_stdout(io.StringIO()):
                output = run(args)
            for name in ("frequency_heatmap.png", "threshold_overview.png", "rectangles.csv",
                         "rectangles.json", "examples/image_001_thresholds.png", "index.html"):
                self.assertTrue((output / name).is_file(), name)
            with Image.open(output / "examples/image_001/85.png") as image:
                overlay = np.array(image)
                self.assertEqual(image.size, (8, 4))
            with Image.open(data / "datasets/imgs/pascal/1.jpg") as image:
                original = np.array(image.convert("RGB"))
            # Grid [1,1,2,2) covers exactly x=2,3 and y=1 in this 8x4 original.
            changed = np.any(overlay != original, axis=2)
            expected = np.zeros((4, 8), bool)
            expected[1, 2:4] = True
            np.testing.assert_array_equal(changed, expected)
            np.testing.assert_array_equal(
                np.array(Image.open(output / "examples/image_001/90.png")), original)
            for path, digest in before.items():
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)
            manifest = json.loads((output / "manifest.json").read_text())
            self.assertEqual(manifest["method"], "dual_u2net")
            self.assertEqual(manifest["images"], 850)
            self.assertEqual(manifest["example_image_ids"], [1])
            with self.assertRaisesRegex(ValueError, "already exists"):
                run(args)

    def test_overview_only_does_not_need_original_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, _ = self.fixture(Path(tmp))
            with contextlib.redirect_stdout(io.StringIO()):
                output = run(parse_args(["--result", str(result), "--preview-count", "0"]))
            self.assertTrue((output / "threshold_overview.png").is_file())

    def test_incomplete_protocol_or_invalid_counts_fail_before_creating_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, _ = self.fixture(Path(tmp))
            path = result / "protocol.json"
            protocol = json.loads(path.read_text())
            protocol["status"] = "running"
            path.write_text(json.dumps(protocol))
            args = parse_args(["--result", str(result), "--preview-count", "0"])
            with self.assertRaisesRegex(ValueError, "completed"):
                run(args)
            protocol["status"] = "completed"
            path.write_text(json.dumps(protocol))
            np.save(result / "frequencies/dual_u2net_count.npy", np.full((4, 4), 851, np.uint32))
            with self.assertRaisesRegex(ValueError, "counts"):
                run(args)
            self.assertFalse((result / "fixed_region_visualization").exists())


if __name__ == "__main__":
    unittest.main()
