"""Deterministic regression tests; these do not claim pretrained-model quality."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

import h5py
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dual_u2net_experiment import dataset_mean, parse_args, run, suppress, two_pass
from mask_utils import read_mask, sample_mask
from roi_evaluation import FixationReader, measure, rectangle_mask, summary
from union_frequency_rectangles import threshold_rectangle


class TeleaTests(unittest.TestCase):
    def scene(self):
        rgb = np.full((48, 64, 3), [70, 140, 190], np.uint8)
        first = np.zeros((48, 64), bool)
        first[12:36, 25:40] = True
        rgb[first] = [220, 30, 20]
        return Image.fromarray(rgb), first

    def test_default_suppression_removes_a_silhouette_on_uniform_background(self):
        image, first = self.scene()
        scores = iter([first.astype(np.uint8) * 255, np.zeros(first.shape, np.uint8)])
        masks, repaired, *_ = two_pass(image, lambda _: (next(scores), {}), .5,
                                      np.array([100, 110, 120]))
        repaired = np.asarray(repaired)
        error = np.abs(repaired[first].astype(int) - [70, 140, 190])
        self.assertLessEqual(error.max(), 5, "The subject must blend into this known flat background")
        # A hand-selected strip far outside the removal boundary must be bit-identical.
        np.testing.assert_array_equal(repaired[:, :15], np.asarray(image)[:, :15])

    def test_second_pass_excludes_the_repaired_boundary_but_keeps_real_new_pixels(self):
        image, first = self.scene()
        second = np.zeros(first.shape, np.uint8)
        second[11, 30] = 255  # Outside first mask, inside its removal boundary.
        second[5, 5] = 255    # Independent, untouched background location.
        scores = iter([first.astype(np.uint8) * 255, second])
        masks, *_ = two_pass(image, lambda _: (next(scores), {}), .5, np.zeros(3))
        self.assertFalse(masks["added_dual"][11, 30])
        self.assertTrue(masks["added_dual"][5, 5])
        self.assertTrue(masks["dual_u2net"][first].all())

    def test_skip_second_pass_when_dilation_covers_the_whole_image(self):
        calls = []
        first = np.zeros((5, 5), np.uint8)
        first[2, 2] = 255

        def predict(_image):
            calls.append(1)
            return first, {}

        masks, *_ = two_pass(Image.new("RGB", (5, 5)), predict, .5, np.zeros(3))
        self.assertEqual(len(calls), 1)
        self.assertFalse(masks["added_dual"].any())


class PixelTests(unittest.TestCase):
    def test_suppression_changes_only_masked_native_pixels(self):
        rgb = np.arange(36, dtype=np.uint8).reshape(3, 4, 3)
        mask = np.zeros((3, 4), bool)
        mask[1, 2] = True
        output = np.asarray(suppress(Image.fromarray(rgb), mask, np.array([100, 120, 140])))
        np.testing.assert_array_equal(output[~mask], rgb[~mask])
        np.testing.assert_array_equal(output[mask], [[100, 120, 140]])
        np.testing.assert_array_equal(rgb, np.arange(36).reshape(3, 4, 3))

    def test_second_pass_union_and_uint8_threshold_boundary(self):
        image = Image.new("RGB", (3, 2), (15, 30, 45))
        calls = []
        first = np.array([[127, 128, 255], [0, 0, 0]], np.uint8)
        second = np.array([[128, 255, 0], [0, 0, 0]], np.uint8)

        def predict(view):
            calls.append(np.array(view))
            return (first if len(calls) == 1 else second), {}

        masks, erased, *_ = two_pass(image, predict, .5, np.array([100, 110, 120]), suppression="mean")
        self.assertEqual(len(calls), 2)
        self.assertEqual(masks["single_u2net"].sum(), 2)
        self.assertEqual(masks["added_dual"].sum(), 1)
        self.assertEqual(masks["dual_u2net"].sum(), 3)
        np.testing.assert_array_equal(calls[1][0, 1], [100, 110, 120])
        np.testing.assert_array_equal(calls[1][0, 0], [15, 30, 45])
        np.testing.assert_array_equal(np.array(erased), calls[1])

    def test_empty_and_full_first_mask_skip_uninformative_second_pass(self):
        for value in (0, 255):
            calls = []

            def predict(_image):
                calls.append(1)
                return np.full((2, 3), value, np.uint8), {}

            masks, *_ = two_pass(Image.new("RGB", (3, 2)), predict, .5, np.zeros(3))
            self.assertEqual(len(calls), 1)
            self.assertFalse(masks["added_dual"].any())

    def test_dataset_mean_is_weighted_by_pixels(self):
        with tempfile.TemporaryDirectory() as folder:
            a, b = Path(folder) / "a.png", Path(folder) / "b.png"
            Image.new("RGB", (1, 1), (10, 20, 30)).save(a)
            Image.new("RGB", (3, 1), (50, 60, 70)).save(b)
            mean, pixels = dataset_mean([a, b])
            np.testing.assert_allclose(mean, [40, 50, 60])
            self.assertEqual(pixels, 4)

    def test_metrics_and_repeated_fixation_records(self):
        pred = np.eye(2, dtype=bool)
        truth = np.array([[1, 1], [0, 0]], bool)
        points = (np.array([0, 0, 0, 1]), np.array([0, 0, 1, 1]))
        result = measure(pred, truth, points)
        self.assertEqual(result["precision"], .5)
        self.assertEqual(result["recall"], .5)
        self.assertAlmostEqual(result["iou"], 1 / 3)
        self.assertEqual(result["fixation_point_coverage"], .75)
        empty = measure(np.zeros_like(pred), truth, (np.array([], int), np.array([], int)))
        self.assertIsNone(empty["precision"])
        self.assertIsNone(empty["fixation_point_coverage"])
        self.assertEqual(empty["recall"], 0)

    def test_macro_mean_does_not_pool_image_sizes(self):
        a = dict(method="test", **measure(np.ones((1, 1), bool)))
        b = dict(method="test", **measure(np.zeros((20, 20), bool)))
        self.assertEqual(summary([a, b], ("method",))[0]["roi_area_fraction"], .5)

    def test_frequency_threshold_and_rectangle_gap(self):
        counts = np.zeros((4, 4), np.uint32)
        counts[0, 0] = counts[3, 3] = 723
        counts[1, 1] = 722
        region, rectangle, row = threshold_rectangle(counts, 850, 85)
        self.assertEqual(row["minimum_images"], 723)
        self.assertEqual(row["selected_pixels"], 2)
        self.assertEqual(row["bbox_half_open"], [0, 0, 4, 4])
        self.assertEqual(rectangle.sum(), 16)
        self.assertFalse(region[1, 1])

    def test_stretched_native_rectangle_pixel_centers(self):
        native = rectangle_mask([1, 1, 3, 3], 4, (8, 4))
        self.assertEqual(native.sum(), 8)
        self.assertTrue(native[1:3, 2:6].all())
        self.assertFalse(rectangle_mask(None, 4, (8, 4)).any())
        mapped, _ = sample_mask(native, 4, "stretch")
        np.testing.assert_array_equal(mapped, rectangle_mask([1, 1, 3, 3], 4, (4, 4)))


class FixationTests(unittest.TestCase):
    def test_matlab_rows_auxiliary_row_and_transposed_storage(self):
        for cell_shape in ((2, 1), (1, 2)):
            with self.subTest(cell_shape=cell_shape), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "fix.mat"
                with h5py.File(path, "w") as file:
                    cells = file.create_dataset("fixCell", cell_shape, dtype=h5py.ref_dtype)
                    a = file.create_dataset("a", data=[[1, 2, 1, 2], [1, 3, 1, 3], [100, 0, 7, 0]])
                    b = file.create_dataset("b", data=[[1, 1], [2, 3], [1, 1], [2, 3]])
                    cells[...] = np.array([a.ref, b.ref], dtype=h5py.ref_dtype).reshape(cell_shape)
                reader = FixationReader(path, expected_images=2)
                try:
                    for image_id in (1, 2):
                        rows, cols = reader.read(image_id, (3, 2))
                        np.testing.assert_array_equal(rows, [0, 1, 0, 1])
                        np.testing.assert_array_equal(cols, [0, 2, 0, 2])
                    with self.assertRaisesRegex(ValueError, "outside"):
                        reader.read(1, (1, 1))
                finally:
                    reader.close()


class ExperimentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data = self.root / "data"
        self.images = self.data / "datasets/imgs/pascal"
        self.labels = self.data / "datasets/masks/pascal"
        self.images.mkdir(parents=True)
        self.labels.mkdir(parents=True)
        for image_id in (1, 2, 3):
            rgb = np.random.default_rng(image_id).integers(0, 256, (48, 64, 3), dtype=np.uint8)
            Image.fromarray(rgb).save(self.images / f"{image_id}.jpg")
            truth = np.zeros((48, 64), np.uint8)
            truth[5:18, 5:18] = 255
            truth[26:35, 40:50] = 255
            Image.fromarray(truth).save(self.labels / f"{image_id}.png")
        fixes = self.data / "datasets/fixations/pascalFix.mat"
        fixes.parent.mkdir(parents=True)
        with h5py.File(fixes, "w") as file:
            cells = file.create_dataset("fixCell", (850, 1), dtype=h5py.ref_dtype)
            points = file.create_dataset("points", data=[[7, 28, 1, 7], [7, 43, 1, 7], [0, 0, 0, 0]])
            cells[...] = np.full((850, 1), points.ref, dtype=h5py.ref_dtype)
        self.weights = self.root / "fixture_weights.pth"
        self.weights.write_bytes(b"test double, not real U2-Net weights")
        self.output = self.root / "experiment"
        self.calls = 0

    def args(self, *extra):
        return parse_args(["--data", str(self.data), "--weights", str(self.weights),
                           "--count", "3", "--mean-count", "3", "--grid", "32",
                           "--thresholds", "80", "85", "90", "--preview-count", "2",
                           "--output", str(self.output), *extra])

    def predictor(self, image):
        self.calls += 1
        score = np.zeros((image.height, image.width), np.uint8)
        if self.calls % 2:
            score[5:18, 5:18] = 255
        else:
            score[26:35, 40:50] = 255
        return score, {"raw_min": 0., "raw_max": 1., "raw_mean": .2}

    def execute(self, *extra, predictor=None):
        with contextlib.redirect_stdout(io.StringIO()):
            run(self.args(*extra), predictor=predictor or self.predictor)

    def test_end_to_end_real_rc_gaze_fixed_statistics_and_resume(self):
        self.execute()
        self.assertEqual(self.calls, 6)
        protocol = json.loads((self.output / "protocol.json").read_text())
        self.assertEqual(protocol["status"], "completed")
        for image_id in (1, 2, 3):
            single = read_mask(self.output / "masks/single_u2net" / f"{image_id}_mask.png")
            dual = read_mask(self.output / "masks/dual_u2net" / f"{image_id}_mask.png")
            self.assertTrue(dual[single].all())
            self.assertEqual(int(dual.sum() - single.sum()), 90)
        import csv
        with (self.output / "method_comparison.csv").open(encoding="utf-8-sig") as stream:
            rows = {r["method"]: r for r in csv.DictReader(stream)}
        self.assertAlmostEqual(float(rows["dual_u2net"]["recall"]), 1.)
        self.assertGreater(float(rows["dual_u2net"]["fixation_point_coverage"]),
                           float(rows["single_u2net"]["fixation_point_coverage"]))
        records = json.loads((self.output / "rectangles.json").read_text())
        dual85 = next(r for r in records if r["method"] == "dual_u2net" and r["frequency_percent"] == 85)
        self.assertGreater(dual85["rectangle_pixels"], dual85["selected_pixels"])
        self.assertTrue((self.output / "examples/image_001.png").is_file())
        self.assertTrue((self.output / "fixed_examples/dual_u2net/1.png").is_file())
        before = (self.output / "method_comparison.csv").read_bytes()

        def forbidden(_):
            raise AssertionError("A complete resume should not rerun U2-Net")

        self.execute("--resume", predictor=forbidden)
        self.assertEqual(before, (self.output / "method_comparison.csv").read_bytes())
        # Incomplete/corrupt artifacts must be recomputed, not accepted as complete.
        (self.output / "masks/dual_u2net/2_mask.png").unlink()
        self.execute("--resume")
        self.assertEqual(self.calls, 8)

    def test_changed_weights_cannot_resume(self):
        self.execute()
        self.weights.write_bytes(b"different weights")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.execute("--resume")

    def test_telea_pilot_needs_only_the_selected_images_and_saves_removal_mask(self):
        try:
            self.execute("--mean-count", "850")
        except FileNotFoundError as exc:
            self.fail(f"Telea should not require unrelated mean-computation images: {exc}")
        self.assertFalse((self.output / "dataset_mean.json").exists())
        removal = read_mask(self.output / "masks/suppression/1_mask.png")
        self.assertTrue(removal[4, 10])  # Just outside the first 5:18 object boundary.
        with Image.open(self.output / "suppressed/1.png") as image:
            repaired = np.asarray(image)
        with Image.open(self.images / "1.jpg") as image:
            original = np.asarray(image.convert("RGB"))
        np.testing.assert_array_equal(repaired[~removal], original[~removal])

    def test_changed_dilation_cannot_reuse_cached_second_pass(self):
        self.execute()
        args = self.args("--resume")
        args.mask_dilate = 1
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(ValueError, "changed"):
            run(args, predictor=self.predictor)

    def test_saved_mean_cannot_change_during_resume(self):
        self.execute("--suppression", "mean")
        path = self.output / "dataset_mean.json"
        data = json.loads(path.read_text())
        data["fill_rgb_uint8"] = [0, 0, 0]
        path.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "suppression mean changed"):
            self.execute("--suppression", "mean", "--resume")

    def test_existing_output_and_input_overlap_are_rejected(self):
        self.output.mkdir()
        with self.assertRaisesRegex(ValueError, "new output"):
            self.execute()
        args = self.args()
        args.output = self.images / "results"
        with self.assertRaisesRegex(ValueError, "overlaps"):
            run(args, predictor=self.predictor)

    def test_missing_labels_require_explicit_no_evaluation_mode(self):
        for path in self.labels.glob("*.png"):
            path.unlink()
        with self.assertRaisesRegex(FileNotFoundError, "Missing input"):
            self.execute()
        self.assertFalse(self.output.exists())
        self.execute("--evaluation", "none")
        self.assertTrue((self.output / "fixed_comparison.csv").is_file())


if __name__ == "__main__":
    unittest.main()
