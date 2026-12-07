"""Known contrast examples and a real RC pipeline without model weights."""
import contextlib
import csv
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

from color_saliency import compute_rc
from dual_rc import detect_two_pass_rc, select_two_pass
from dual_rc_experiment import parse_args, run
from mask_utils import read_mask
from visualize_fixed_regions import parse_args as view_args, run as visualize


class ContrastTests(unittest.TestCase):
    def known_regions(self):
        # 10% primary, 80% background, 10% secondary. Distances are absolute
        # differences of features [10, 0, 2], with the spatial factor set to 1.
        labels = np.array([[0] + [1] * 8 + [2]])
        sizes = np.array([1, 8, 1])
        contrast = np.array([[0, 10, 8], [10, 0, 2], [8, 2, 0]], float)
        return labels, sizes, contrast

    def test_recompute_removes_primary_reference_and_discovers_secondary(self):
        labels, sizes, contrast = self.known_regions()
        result = select_two_pass(labels, sizes, contrast)
        np.testing.assert_allclose(result['first_region_scores'], [8.8, 1.2, 2.4])
        # Removing the first region from BOTH sides changes the scores, not
        # just their displayed values: background=2/9, secondary=16/9.
        np.testing.assert_allclose(result['second_region_scores'], [0, 2/9, 16/9])
        self.assertTrue(result['first_mask'][0, 0])
        self.assertEqual(int(result['first_mask'].sum()), 1)
        self.assertTrue(result['second_mask'][0, -1])
        self.assertEqual(int(result['second_mask'].sum()), 1)
        self.assertEqual(int(result['union_mask'].sum()), 2)
        self.assertFalse((result['first_mask'] & result['second_mask']).any())

    def test_weak_remaining_contrast_does_not_force_a_second_region(self):
        labels, sizes, contrast = self.known_regions()
        contrast[1, 2] = contrast[2, 1] = .001
        result = select_two_pass(labels, sizes, contrast)
        self.assertEqual(result['diagnostics']['second_status'], 'weak_remaining_contrast')
        self.assertFalse(result['second_mask'].any())
        np.testing.assert_array_equal(result['union_mask'], result['first_mask'])

    def test_uniform_image_and_indistinguishable_remainder_are_empty(self):
        image = np.full((40, 48, 3), 128, np.uint8)
        result = detect_two_pass_rc(image)
        self.assertFalse(result['union_mask'].any())
        self.assertEqual(result['diagnostics']['second_status'], 'empty_first_mask')
        labels, sizes, _ = self.known_regions()
        contrast = np.array([[0, 10, 10], [10, 0, 0], [10, 0, 0]], float)
        result = select_two_pass(labels, sizes, contrast, min_second_ratio=0)
        self.assertFalse(result['second_mask'].any())

    def test_single_rc_is_unchanged_and_input_is_not_modified(self):
        image = np.full((64, 80, 3), [35, 65, 90], np.uint8)
        image[12:42, 10:25] = [220, 160, 30]
        image[20:50, 55:65] = [60, 140, 110]
        before = image.copy()
        baseline = compute_rc(image)
        result = detect_two_pass_rc(image)
        np.testing.assert_array_equal(result['first_response'], baseline)
        np.testing.assert_array_equal(image, before)


class PipelineTests(unittest.TestCase):
    def test_full_evaluation_uses_native_gt_and_original_fixation_points(self):
        import h5py

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / 'data'
            images = data / 'datasets/imgs/pascal'
            masks = data / 'datasets/masks/pascal'
            fixes = data / 'datasets/fixations/pascalFix.mat'
            for folder in (images, masks, fixes.parent):
                folder.mkdir(parents=True)
            rgb = np.full((40, 60, 3), [25, 65, 95], np.uint8)
            rgb[10:30, 8:20] = [220, 160, 50]
            Image.fromarray(rgb).save(images / '1.jpg')
            truth = np.zeros((40, 60), np.uint8)
            truth[10:30, 8:20] = 255
            Image.fromarray(truth).save(masks / '1.png')
            with h5py.File(fixes, 'w') as stream:
                cells = stream.create_dataset('fixCell', (850, 1), dtype=h5py.ref_dtype)
                points = stream.create_dataset('points', data=[[11, 1, 11], [9, 1, 9]])
                cells[...] = np.full((850, 1), points.ref, dtype=h5py.ref_dtype)
            output = root / 'full'
            with contextlib.redirect_stdout(io.StringIO()):
                run(parse_args(['--data', str(data), '--output', str(output), '--count', '1',
                                '--grid', '8', '--thresholds', '85', '--preview-count', '0']))
            with (output / 'per_image.csv').open(encoding='utf-8-sig') as stream:
                rows = list(csv.DictReader(stream))
            for row in rows:
                selected = read_mask(output / 'masks' / row['method'] / '1_mask.png')
                overlap = np.count_nonzero(selected & (truth > 0))
                self.assertAlmostEqual(float(row['recall']), overlap / 240)
                expected_fixations = selected[[10, 0, 10], [8, 0, 8]].mean()
                self.assertAlmostEqual(float(row['fixation_point_coverage']), expected_fixations)
            with (output / 'fixed_per_image.csv').open(encoding='utf-8-sig') as stream:
                fixed = list(csv.DictReader(stream))
            for row in fixed:
                self.assertNotEqual(row['fixation_point_coverage'], '')

    def test_real_pipeline_resume_changed_parameter_and_visualizer(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / 'data'
            images = data / 'datasets/imgs/pascal'
            images.mkdir(parents=True)
            image = np.full((40, 60, 3), [25, 65, 95], np.uint8)
            image[10:30, 8:20] = [220, 160, 50]
            image[12:25, 42:51] = [70, 135, 115]
            Image.fromarray(image).save(images / '1.jpg')
            source_hash = hashlib.sha256((images / '1.jpg').read_bytes()).hexdigest()
            output = root / 'result'
            argv = ['--data', str(data), '--output', str(output), '--count', '1',
                    '--evaluation', 'none', '--grid', '8', '--thresholds', '20', '85',
                    '--preview-count', '1']
            with contextlib.redirect_stdout(io.StringIO()):
                run(parse_args(argv))
            for name in ('protocol.json', 'method_comparison.csv', 'per_image.csv',
                         'diagnostics.csv', 'fixed_comparison.csv', 'rectangles.csv',
                         'examples/image_001.png', 'frequencies/dual_rc_count.npy',
                         'regions/1.npz', 'responses/second/1.npy', 'dual_rc_threshold_overview.png'):
                self.assertTrue((output / name).is_file(), name)
            first = read_mask(output / 'masks/single_rc/1_mask.png')
            second = read_mask(output / 'masks/second_rc/1_mask.png')
            union = read_mask(output / 'masks/dual_rc/1_mask.png')
            np.testing.assert_array_equal(union, first | second)
            self.assertFalse((first & second).any())
            record = output / 'records/1.json'
            before = record.read_bytes()
            with contextlib.redirect_stdout(io.StringIO()):
                run(parse_args(argv + ['--resume']))
            self.assertEqual(before, record.read_bytes())
            with self.assertRaisesRegex(ValueError, 'changed'):
                run(parse_args(argv + ['--resume', '--second-min-ratio', '.2']))
            # A modified saved mask must not be silently accepted from cache.
            mask_path = output / 'masks/dual_rc/1_mask.png'
            mask_path.write_bytes(b'damaged')
            with contextlib.redirect_stdout(io.StringIO()):
                run(parse_args(argv + ['--resume']))
                view = visualize(view_args(['--result', str(output), '--thresholds', '20', '85']))
            np.testing.assert_array_equal(read_mask(mask_path), union)
            manifest = json.loads((view / 'manifest.json').read_text())
            self.assertEqual(manifest['method'], 'dual_rc')
            page = (view / 'index.html').read_text()
            self.assertIn('两次 RC 并集', page)
            self.assertNotIn('U²-Net', page)
            self.assertEqual(hashlib.sha256((images / '1.jpg').read_bytes()).hexdigest(), source_hash)


if __name__ == '__main__':
    unittest.main()
