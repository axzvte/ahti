import csv
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

MODULE = Path(__file__).with_name('experiment.py')


class ExperimentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.quiet = patch('sys.stdout', new_callable=io.StringIO)
        self.quiet.start()
        self.addCleanup(self.quiet.stop)
        spec = importlib.util.spec_from_file_location('bsds_experiment', MODULE)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.run = self.root / 'run'
        self.run.mkdir()
        self.config = {
            'grid': 320, 'bbox_half_open': [120, 135, 193, 201],
            'input_circuits': {'dct_shared': {'baseline': [
                {'node': n, 'unit': '5RP' if n in (10, 13, 16, 19, 22, 25, 28, 31) else 'exact'}
                for n in range(32)]}},
            'circuits': {'dct_shared': {'node': 10, 'bit': 4, 'exact_nodes': [],
                'unit_replacements': [], 'global_mse_bound': 50}},
        }
        (self.run / 'frozen.json').write_text(json.dumps(self.config))
        self.module.seal_selection(self.run)
        self.dataset = self.root / 'BSDS500'
        self.test = self.dataset / 'BSR/BSDS500/data/images/test'
        self.test.mkdir(parents=True)
        for name, color in [('2092.jpg', 20), ('100007.jpg', 90)]:
            Image.new('RGB', (481, 321), (color, color, color)).save(self.test / name)
        train = self.test.parent / 'train'
        train.mkdir()
        Image.new('RGB', (10, 10)).save(train / '999999.jpg')

    def prepare(self):
        return self.module.prepare_images(self.run, self.dataset, expected_count=2)

    def results(self):
        self.prepare()
        output = self.run / 'verify_20261114_120000'
        output.mkdir()
        digest = self.module.sha256(self.run / 'frozen.json')
        (output / 'summary.json').write_text(json.dumps({'config_sha256': digest, 'failures': []}))
        records = self.run / 'verification_requests'
        records.mkdir()
        (records / (output.name + '.json')).write_text(json.dumps({
            'config_sha256': digest,
            'dataset_manifest_sha256': self.module.sha256(self.run / 'input_320/images.json'),
            'images': 2, 'output': str(output.resolve()),
        }))
        fields = ['image', 'application', 'status', 'baseline_global_psnr',
                  'processed_global_psnr', 'baseline_roi_psnr', 'processed_roi_psnr']
        rows = [dict(zip(fields, ['1.jpg', 'dct_shared', 'completed', 40, 33, 35, 22])),
                dict(zip(fields, ['2.jpg', 'dct_shared', 'completed', 42, 31, 39, 24]))]
        with (output / 'images.csv').open('w', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        return output, rows, fields

    def test_resolves_only_official_test_directory(self):
        paths = self.module.resolve_test_images(self.dataset, expected_count=2)
        self.assertEqual([p.name for p in paths], ['100007.jpg', '2092.jpg'])
        self.assertEqual(self.module.resolve_test_images(self.test, expected_count=2), paths)
        with self.assertRaises(ValueError):
            self.module.resolve_test_images(self.test.parent / 'train', expected_count=1)

    def test_default_requires_all_200_images(self):
        with self.assertRaisesRegex(ValueError, '200'):
            self.module.prepare_images(self.run, self.dataset)
        self.assertFalse((self.run / 'input_320').exists())

    def test_mapping_preserves_names_and_hashes(self):
        self.prepare()
        prepared = self.run / 'input_320'
        manifest = json.loads((prepared / 'images.json').read_text())
        self.assertEqual(manifest['split'], 'test')
        self.assertEqual(manifest['count'], 2)
        self.assertEqual(manifest['images'][0]['source_name'], '100007.jpg')
        self.assertEqual(manifest['images'][0]['image'], '1.jpg')
        with Image.open(prepared / '1.jpg') as image:
            self.assertEqual(image.size, (320, 320))
        self.module.check_inputs(self.run)
        self.assertEqual(list(prepared.glob('*.jpg')).__len__(), 2)

    def test_corrupt_image_leaves_no_published_input_directory(self):
        (self.test / '2092.jpg').write_bytes(b'broken jpeg')
        with self.assertRaises(OSError):
            self.prepare()
        self.assertFalse((self.run / 'input_320').exists())

    def test_frozen_configuration_cannot_change_after_selection(self):
        (self.run / 'frozen.json').write_text('{}')
        with self.assertRaises(ValueError):
            self.prepare()

    def test_requires_the_high_approximation_dct_baseline(self):
        self.config['input_circuits']['dct_shared']['baseline'][10]['unit'] = '5QC'
        (self.run / 'frozen.json').write_text(json.dumps(self.config))
        other = self.root / 'other'
        other.mkdir()
        (other / 'frozen.json').write_text(json.dumps(self.config))
        with self.assertRaises(ValueError):
            self.module.seal_selection(other)

    def test_modified_prepared_image_is_rejected(self):
        self.prepare()
        (self.run / 'input_320/1.jpg').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.module.check_inputs(self.run)

    def test_summary_reports_paired_roi_drop_and_global_minimum(self):
        output, _, _ = self.results()
        report = self.module.summarize(self.run, output)
        self.assertEqual(report['mean_roi_psnr_drop_db'], 14)
        self.assertEqual(report['processed_global_minimum_db'], 31)
        self.assertEqual(report['completed_images'], 2)
        self.assertEqual(report['joint_pass'], 2)

    def test_summary_counts_failed_images_without_averaging_them(self):
        output, rows, fields = self.results()
        rows[1] = {key: rows[1][key] for key in ('image', 'application', 'status')}
        rows[1]['status'] = 'failed'
        with (output / 'images.csv').open('w', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        report = self.module.summarize(self.run, output)
        self.assertEqual(report['failed_images'], 1)
        self.assertEqual(report['mean_roi_psnr_drop_db'], 13)

    def test_summary_rejects_result_for_another_configuration(self):
        output, _, _ = self.results()
        (output / 'summary.json').write_text(json.dumps({'config_sha256': 'wrong'}))
        with self.assertRaises(ValueError):
            self.module.summarize(self.run, output)

    def test_summary_ignores_interrupted_newer_run(self):
        output, _, _ = self.results()
        (self.run / 'verify_99999999_partial').mkdir()
        report = self.module.summarize(self.run)
        self.assertEqual(report['verification_directory'], str(output.resolve()))

    def test_verification_summarizes_nonpassing_results_and_never_reselects(self):
        for index in range(198):
            Image.new('RGB', (10, 10), (50, 50, 50)).save(self.test / f'{300000+index}.jpg')
        self.module.prepare_images(self.run, self.dataset)
        fake_root = self.root / 'project'
        scripts = fake_root / 'circuit_processing/scripts'
        scripts.mkdir(parents=True)
        binary = fake_root / 'circuit_processing/build/fixed_roi_verify'
        binary.parent.mkdir()
        binary.touch()
        # Substitute only the external verifier process; no image circuit is run.
        (scripts / 'fixed_roi_pipeline.py').write_text('''
import hashlib, json, pathlib, sys
assert sys.argv[1] == 'verify'
assert '--apps' in sys.argv and sys.argv[sys.argv.index('--apps')+1] == 'dct_shared'
output = pathlib.Path(sys.argv[sys.argv.index('--output')+1]); output.mkdir()
config = pathlib.Path(sys.argv[sys.argv.index('--config')+1])
(output/'summary.json').write_text(json.dumps({'config_sha256':hashlib.sha256(config.read_bytes()).hexdigest()}))
(output/'images.csv').write_text('image,application,status,baseline_global_psnr,processed_global_psnr,baseline_roi_psnr,processed_roi_psnr\\n' + ''.join(f'{i}.jpg,dct_shared,completed,40,{29 if i==1 else 31},35,22\\n' for i in range(1,201)))
raise SystemExit(1)
''')
        self.module.ROOT = fake_root
        result = self.module.verify(self.run)
        self.assertEqual(result, 1)
        reports = list(self.run.glob('verify_*/bsds500_summary.json'))
        self.assertEqual(len(reports), 1)
        self.assertEqual(json.loads(reports[0].read_text())['processed_global_pass'], 199)
        request = next((self.run / 'verification_requests').glob('*.json'))
        self.assertEqual(json.loads(request.read_text())['images'], 200)

    def test_undefined_roi_drop_is_explicit_instead_of_silently_excluded(self):
        output, rows, fields = self.results()
        rows[0].update(baseline_roi_psnr='inf', processed_roi_psnr='inf')
        with (output / 'images.csv').open('w', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        report = self.module.summarize(self.run, output)
        self.assertEqual(report['undefined_roi_drop_images'], 1)
        self.assertIsNone(report['mean_roi_psnr_drop_db'])


if __name__ == '__main__':
    unittest.main()
