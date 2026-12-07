"""ROI provenance/geometry checks before selecting or generating hardware."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from roi_input import load_roi_rectangle


class RoiInputTests(unittest.TestCase):
    def write_fixture(self, root, legacy=False):
        protocol = (dict(status='completed', feature='rc', coordinate_mode='stretch', grid=320, count=850)
                    if legacy else dict(status='completed', experiment='dual_rc_comparison',
                                        coordinate_mode='stretch', parameters=dict(
                                            grid=320, image_ids=list(range(1, 851)))))
        method = 'union' if legacy else 'dual_rc'
        (root / 'protocol.json').write_text(json.dumps(protocol))
        counts = np.zeros((320, 320), np.uint32)
        # Two disconnected pixels at 90%, plus an 85% pixel outside their box.
        counts[140, 129] = counts[198, 187] = 765
        counts[124, 106] = 723
        (root / 'frequencies').mkdir()
        np.save(root / 'frequencies' / f'{method}_count.npy', counts)
        rows = [dict(method=method, frequency_percent=90, minimum_images=765,
                     selected_pixels=2, bbox_half_open=[129, 140, 188, 199]),
                dict(method=method, frequency_percent=85, minimum_images=723,
                     selected_pixels=3, bbox_half_open=[106, 124, 188, 199])]
        (root / 'rectangles.json').write_text(json.dumps(rows))
        return rows

    def test_dual_rc_90_uses_full_half_open_rectangle_and_correct_image_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write_fixture(root)
            result = load_roi_rectangle(root, 90)
            self.assertEqual(result['bbox_half_open'], [129, 140, 188, 199])
            self.assertEqual(result['images'], 850)
            self.assertEqual(result['minimum_images'], 765)
            self.assertEqual(result['method'], 'dual_rc')
            self.assertEqual(result['rectangle_pixels'], 3481)
            self.assertEqual(result['selected_pixels'], 2)
            self.assertAlmostEqual(result['rectangle_area_fraction'], 3481 / 102400)
            self.assertEqual(set(result['sha256']), {'protocol.json', 'rectangles.json', 'frequencies/dual_rc_count.npy'})
            self.assertEqual(load_roi_rectangle(root, 85)['bbox_half_open'], [106, 124, 188, 199])

    def test_legacy_union_remains_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write_fixture(root, legacy=True)
            self.assertEqual(load_roi_rectangle(root, 90)['method'], 'union')

    def test_wrong_or_duplicate_method_and_stale_rectangle_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = self.write_fixture(root)
            path = root / 'rectangles.json'
            rows[0]['method'] = 'single_rc'
            path.write_text(json.dumps(rows))
            with self.assertRaisesRegex(ValueError, 'unique'):
                load_roi_rectangle(root, 90)
            rows[0]['method'] = 'dual_rc'
            path.write_text(json.dumps(rows + [rows[0]]))
            with self.assertRaisesRegex(ValueError, 'unique'):
                load_roi_rectangle(root, 90)
            rows[0]['bbox_half_open'] = [128, 140, 188, 199]
            path.write_text(json.dumps(rows))
            with self.assertRaisesRegex(ValueError, 'counts'):
                load_roi_rectangle(root, 90)

    def test_incomplete_wrong_grid_missing_counts_and_out_of_range_counts_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write_fixture(root)
            protocol_path = root / 'protocol.json'
            protocol = json.loads(protocol_path.read_text())
            protocol['status'] = 'running'
            protocol_path.write_text(json.dumps(protocol))
            with self.assertRaisesRegex(ValueError, 'completed'):
                load_roi_rectangle(root, 90)
            protocol['status'] = 'completed'
            protocol['parameters']['grid'] = 300
            protocol_path.write_text(json.dumps(protocol))
            with self.assertRaisesRegex(ValueError, '320'):
                load_roi_rectangle(root, 90)
            protocol['parameters']['grid'] = 320
            protocol_path.write_text(json.dumps(protocol))
            counts = root / 'frequencies/dual_rc_count.npy'
            counts.unlink()
            with self.assertRaisesRegex(ValueError, 'counts'):
                load_roi_rectangle(root, 90)
            np.save(counts, np.full((320, 320), 851, np.uint32))
            with self.assertRaisesRegex(ValueError, 'counts'):
                load_roi_rectangle(root, 90)


if __name__ == '__main__':
    unittest.main()
