"""First-pass equivalence, cache selection and threshold boundaries."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import color_saliency
from dual_rc import detect_two_pass_rc
from mask_utils import read_mask, sample_mask, write_json
from single_rc_experiment import GRID, parse_args, run


class SingleRCTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def process(self, *args):
        with contextlib.redirect_stdout(io.StringIO()):
            return run(parse_args([str(x) for x in args] + ['--output', str(self.root / 'out')]))

    def test_originals_match_first_masks_only(self):
        folder = self.root / 'datasets/imgs/pascal'
        folder.mkdir(parents=True)
        expected = np.zeros((GRID, GRID), np.uint32)
        for i in range(1, 4):
            rgb = np.full((72, 116, 3), [25, 65, 95], np.uint8)
            if i != 3:
                rgb[10:50, 8*i:20*i] = [220, 160, 50]
                rgb[12:40, 70:92] = [60, 140, 110]
            path = folder / f'{i}.jpg'
            Image.fromarray(rgb).save(path)
            with Image.open(path) as src:
                first = detect_two_pass_rc(np.array(src.convert('RGB')))['first_mask']
            expected += sample_mask(first, GRID, 'stretch')[0]
        with patch.object(color_saliency, 'compute_rc', wraps=color_saliency.compute_rc) as rc:
            out = self.process('--data', self.root, '--count', 3)
            self.assertEqual(rc.call_count, 3)
        self.assertGreater(int(expected.max()), 0)
        np.testing.assert_array_equal(np.load(out / 'single_rc_count.npy'), expected)
        rows = json.loads((out / 'rectangles.json').read_text())
        self.assertTrue(all(row['bbox_half_open'] is None for row in rows))
        self.assertFalse(read_mask(out / 'thresholds/80_rectangle_mask.png').any())
        with self.assertRaisesRegex(ValueError, 'already exists'):
            self.process('--data', self.root, '--count', 3)

    def fixture(self):
        result = self.root / 'dual'
        folder = result / 'frequencies'
        folder.mkdir(parents=True)
        write_json(result / 'protocol.json', dict(
            experiment='dual_rc_comparison', status='completed', coordinate_mode='stretch',
            methods=['single_rc', 'second_rc', 'dual_rc'],
            parameters=dict(grid=GRID, image_ids=list(range(1, 851)))))
        counts = np.zeros((GRID, GRID), np.uint32)
        counts[1, 1:6] = [679, 680, 722, 723, 765]
        counts[-1, -1] = 850
        np.save(folder / 'single_rc_count.npy', counts)
        np.save(folder / 'dual_rc_count.npy', np.full_like(counts, 850))
        return result

    def test_saved_first_counts_integer_thresholds_and_coordinates(self):
        result = self.fixture()
        with patch.object(color_saliency, 'compute_rc', side_effect=AssertionError):
            out = self.process('--from-dual', result)
        rows = json.loads((out / 'rectangles.json').read_text())
        self.assertEqual([r['frequency_percent'] for r in rows], list(range(80, 101)))
        self.assertEqual([rows[i]['minimum_images'] for i in (0, 1, 5, 10, 20)],
                         [680, 689, 723, 765, 850])
        self.assertEqual([rows[i]['selected_pixels'] for i in (0, 5, 10, 20)], [5, 3, 2, 1])
        self.assertEqual(rows[0]['bbox_half_open'], [2, 1, 320, 320])
        self.assertEqual(rows[-1]['bbox_half_open'], [319, 319, 320, 320])
        self.assertEqual(len(list((out / 'thresholds').glob('*.png'))), 63)
        self.assertEqual(int(read_mask(out / 'thresholds/100_rectangle_mask.png').sum()), 1)
        for path in ('threshold_overview.png', 'frequency_heatmap.png', 'index.html', 'rectangles.csv'):
            self.assertTrue((out / path).is_file())
        self.assertNotIn('并集', (out / 'index.html').read_text(encoding='utf-8'))

    def test_wrong_denominator_or_invalid_cache_rejected(self):
        result = self.fixture()
        with self.assertRaisesRegex(ValueError, 'completed'):
            self.process('--from-dual', result, '--count', 20)
        path = result / 'frequencies/single_rc_count.npy'
        np.save(path, np.full((GRID, GRID), 851, np.uint32))
        with self.assertRaisesRegex(ValueError, 'Invalid first-pass'):
            self.process('--from-dual', result)
        path.unlink()
        with self.assertRaises(FileNotFoundError):
            self.process('--from-dual', result)
        self.assertFalse((self.root / 'out').exists())


if __name__ == '__main__':
    unittest.main()
