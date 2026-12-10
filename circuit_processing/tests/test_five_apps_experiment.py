"""Frozen dataset membership, physical/logical counts and final-area reporting."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile
import xml.etree.ElementTree as ET

from PIL import Image
import test_roi_input as roi_fixtures

ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT/'experiments/five_apps/run.py'
spec = importlib.util.spec_from_file_location('five_app_runner', ENTRY)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class FiveAppExperimentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)/'study with spaces'
        cls.root.mkdir()
        roi = cls.root/'roi'
        roi.mkdir()
        roi_fixtures.RoiInputTests().write_fixture(roi)
        data = cls.root/'data'
        data.mkdir()
        for i in (1, 2):
            Image.new('RGB', (41, 37), (i*73, 27, 95)).save(data/f'{i}.jpg')
        cls.output = cls.root/'run'
        cls.args = runner.Args(output=cls.output, roi_run=roi, data=data, start=1, count=2,
                               preset=ENTRY.with_name('baselines.json'))
        runner.prepare(cls.args)
        binary = cls.output/'bin/fixed_roi_verify'
        binary.parent.mkdir()
        binary.write_bytes(b'test fixture, never executable')
        runner.save(cls.output/'binary.json', dict(sha256=runner.sha(binary), origin='TEST FIXTURE'))
        cls.image_dir = cls.output/'images/fixture'
        cls.image_dir.mkdir(parents=True)
        cls.rows = [dict(application=a, image=f'{n}.jpg', status='completed', global_pass=True,
            roi_decreased=True, baseline_global_psnr=40+n, processed_global_psnr=30+n,
            baseline_roi_psnr=39+n, processed_roi_psnr=21+n) for a in runner.APPS for n in (1,2)]
        runner.write_csv(cls.image_dir/'images.csv', cls.rows)
        runner.save(cls.image_dir/'summary.json', dict(scope='TEST FIXTURE'))
        runner.save(cls.output/'images_latest.json', dict(directory=str(cls.image_dir), exit_code=0,
            files={p:runner.sha(cls.image_dir/p) for p in ('images.csv', 'summary.json')},
            binary_sha256=runner.sha(binary)))

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_preset_rejects_duplicate_or_unknown_groups(self):
        preset = runner.read(self.args.preset)
        preset['applications']['fir16']['approximate_groups']['5QC'] = [0]
        with self.assertRaisesRegex(ValueError, 'repeated or invalid'):
            runner.preset_profiles(preset)
        preset['applications']['fir16']['approximate_groups']['5QC'] = [15]
        with self.assertRaisesRegex(ValueError, 'repeated or invalid'):
            runner.preset_profiles(preset)

    def test_missing_images_rejected_before_output_creation(self):
        output = self.root/'missing_input_run'
        args = runner.Args(**(vars(self.args) | dict(output=output, count=3)))
        with self.assertRaisesRegex(ValueError, 'Missing source JPGs'):
            runner.prepare(args)
        self.assertFalse(output.exists())

    def test_duplicate_or_missing_image_rows_rejected(self):
        original = (self.image_dir/'images.csv').read_bytes()
        try:
            for rows in (self.rows[:-1], self.rows+[self.rows[0]]):
                runner.write_csv(self.image_dir/'images.csv', rows)
                with self.assertRaisesRegex(ValueError, 'Incomplete or duplicate'):
                    runner.image_rows(self.output, self.image_dir)
        finally:
            (self.image_dir/'images.csv').write_bytes(original)

    def test_prepared_image_and_frozen_configuration_tampering_rejected(self):
        for path in (self.output/'input_320/1.jpg', self.output/'frozen.json'):
            original = path.read_bytes()
            try:
                path.write_bytes(original+b' changed')
                with self.assertRaisesRegex(ValueError, 'changed'):
                    runner.load(self.output)
            finally:
                path.write_bytes(original)

    def test_report_pending_and_lfsr_area_selection_not_legacy_processed(self):
        rows = runner.report(self.output)
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(r['processed_area'] is None for r in rows))
        self.assertEqual(rows[0]['baseline_global_psnr_mean'], 41.5)
        self.assertEqual(rows[0]['processed_roi_psnr_minimum'], 22)
        self.assertEqual(runner.read(self.output/'report.json')['status'], 'images_complete_area_pending')
        dc = self.output/'hardware/dc/fixture'
        dc.mkdir(parents=True)
        area_rows = [dict(application=a, method=method, exact_area=1000, baseline_area=800,
            total_area=value, added_area=value-800, added_percent=(value-800)/8,
            saved_added_area=900-value, combinational_area=value-70, sequential_area=70)
            for a in runner.APPS for method,value in (('original',900),('binary_events',920),('lfsr_events',850))]
        runner.write_csv(dc/'area_summary.csv', area_rows)
        source = self.output/'hardware/rtl_320/manifest.json'
        (dc/'rtl_manifest.json').write_bytes(source.read_bytes())
        runner.save(self.output/'dc_latest.json', dict(directory=str(dc),
            files={p:runner.sha(dc/p) for p in ('area_summary.csv','rtl_manifest.json')}))
        try:
            with patch.object(runner, 'verification') as verify:
                rows = runner.report(self.output)
                verify.assert_called_once_with(self.output)
            self.assertTrue(all(r['processed_area'] == 850 and r['added_percent'] == 6.25 for r in rows))
            self.assertTrue(all(r['saved_position_area'] == 50 for r in rows))
            self.assertEqual(runner.read(self.output/'report.json')['status'], 'complete')
            with ZipFile(self.output/'report.xlsx') as book:
                for name in book.namelist():
                    if name.endswith(('.xml','.rels')):
                        ET.fromstring(book.read(name))
                self.assertEqual(len([n for n in book.namelist() if n.startswith('xl/worksheets/')]), 10)
        finally:
            (self.output/'dc_latest.json').unlink()
        # The real-DCT reused core has 4 physical approximate IPs, while the
        # expanded row/column graph uses those groups 64 times.
        units = runner.read_csv(self.output/'unit_usage.csv')
        dct = next(r for r in units if r['application']=='dct_shared' and r['stage']=='baseline' and r['unit']=='5QC')
        self.assertEqual((dct['marked_groups'],dct['expanded_marked_operations'],dct['rtl_approximate_ip_instances']),
                         ('4','64','4'))
        exact = next(r for r in units if r['application']=='dct_shared' and r['unit']=='exact')
        self.assertEqual(exact['rtl_approximate_ip_instances'], '')

    def test_infinity_is_retained_and_not_silently_dropped_from_mean(self):
        rows = [dict(image='a.jpg', p='inf'), dict(image='b.jpg', p='30')]
        metrics = runner.psnr_stats(rows, 'p')
        self.assertEqual(metrics['mean'], 'inf')
        self.assertEqual(metrics['finite_mean'], 30)
        self.assertEqual(metrics['infinite_count'], 1)
        self.assertEqual(metrics['worst_image'], 'b.jpg')


if __name__ == '__main__':
    unittest.main()
