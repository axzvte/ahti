"""Stronger baselines, genuine static changes and honest measured controls."""
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
import test_roi_input as roi_fixtures
from test_five_apps_experiment import runner


class StrongBaselineStudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)/'strong study with spaces'
        cls.root.mkdir()
        roi, data = cls.root/'roi', cls.root/'data'
        roi.mkdir(); data.mkdir()
        roi_fixtures.RoiInputTests().write_fixture(roi)
        for n in (1,2):
            Image.new('RGB',(37,29),(90+n,42,170)).save(data/f'{n}.jpg')
        cls.output = cls.root/'run'
        runner.prepare(runner.Args(output=cls.output,roi_run=roi,data=data,start=1,count=2,
                                   preset=None,compensation_study=True))
        cls.meta, cls.config = runner.load(cls.output)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_all_baselines_and_final_replacements_certify_but_flip_only_does_not(self):
        self.assertTrue(self.meta['compensation_study'])
        expected = dict(dct_shared=1,fir16=3,fft8=5,matmul2=2,conv3=5)
        for app,record in self.config['study']['applications'].items():
            plan = self.config['circuits'][app]
            self.assertLessEqual(record['baseline_mse_bound'],65.025)
            self.assertGreater(record['flip_only_mse_bound'],65.025)
            self.assertLessEqual(plan['global_mse_bound'],65.025)
            self.assertEqual(len(plan['unit_replacements'])+len(plan['exact_nodes']),expected[app])
            self.assertTrue(all(m['wce'] >= m['previous_wce'] for m in record['baseline_changes']))
            self.assertTrue(any(m['wce'] > m['previous_wce'] for m in record['baseline_changes']))
            self.assertGreaterEqual(plan['estimated_roi_flip_mse']+1e-9,record['reference_roi_flip_mse'])

    def test_same_baseline_cannot_be_mislabeled_as_stronger(self):
        reference = runner.read(self.output/'reference_frozen.json')
        with self.assertRaisesRegex(ValueError,'strictly higher-WCE'):
            runner.study.configure(reference,reference,'test')

    def test_flip_only_target_keeps_arithmetic_and_shares_final_lfsr_controller(self):
        bundle,manifest = runner.position.load_experiment(self.output/'hardware')
        self.assertEqual(len(manifest['targets']),35)
        for app in runner.APPS:
            targets = {t['version']:t for t in manifest['targets'] if t['application']==app}
            self.assertEqual(targets['roi_lfsr_events']['sources'][:2],
                             targets[runner.study.FLIP_VERSION]['sources'][:2])
            old = (bundle/f'rtl/{app}/flip_only.sv').read_text()
            new = (bundle/f'rtl/{app}/{runner.study.FLIP_VERSION}.sv').read_text()
            old = re.sub(rf'\b{app}_flip_only(_core)?\b',lambda m:app+'_control'+(m[1] or ''),old)
            new = re.sub(rf'\b{app}_{runner.study.FLIP_VERSION}(_core)?\b',lambda m:app+'_control'+(m[1] or ''),new)
            self.assertEqual(old.split('endmodule',1)[0],new.split('endmodule',1)[0])

    def test_measurement_counts_do_not_turn_certificate_rejection_into_observed_failure(self):
        counts = runner.study.measured_counts([
            dict(baseline_global_psnr=35,flip_only_global_psnr=29,processed_global_psnr=31),
            dict(baseline_global_psnr=40,flip_only_global_psnr=32,processed_global_psnr=33),
            dict(baseline_global_psnr=40,flip_only_global_psnr=34,processed_global_psnr=33)])
        self.assertEqual(counts,dict(baseline_global_pass=3,flip_only_global_pass=2,flip_only_global_fail=1,
            measured_restored_global_pass=1,measured_global_improved=2))

    def test_report_includes_controls_replacements_and_matched_area(self):
        output = self.output
        binary = output/'bin/fixed_roi_verify'
        binary.parent.mkdir(); binary.write_bytes(b'TEST FIXTURE')
        runner.save(output/'binary.json',dict(origin='TEST FIXTURE',sha256=runner.sha(binary)))
        directory = output/'images/fixture'; directory.mkdir(parents=True)
        rows = [dict(application=a,image=f'{n}.jpg',status='completed',global_pass=True,roi_decreased=True,
            baseline_global_psnr=40,baseline_roi_psnr=39,processed_global_psnr=31+n,
            processed_roi_psnr=20+n,flip_only_global_psnr=27+n*2,flip_only_roi_psnr=19+n)
            for a in runner.APPS for n in (1,2)]
        runner.write_csv(directory/'images.csv',rows); runner.save(directory/'summary.json',{})
        runner.save(output/'images_latest.json',dict(directory=str(directory),
            files={p:runner.sha(directory/p) for p in ('images.csv','summary.json')},binary_sha256=runner.sha(binary)))
        summaries = runner.report(output)
        self.assertTrue(all(r['flip_only_global_fail']==1 and r['measured_restored_global_pass']==1 for r in summaries))
        self.assertTrue(all(r['flip_only_area'] is None for r in summaries))
        dc = output/'hardware/dc/fixture'; dc.mkdir(parents=True)
        areas = [dict(application=a,method='lfsr_events',exact_area=1000,baseline_area=800,total_area=870,
            added_area=70,added_percent=8.75,saved_added_area=10,combinational_area=770,sequential_area=100)
            for a in runner.APPS]
        runner.write_csv(dc/'area_summary.csv',areas)
        (dc/'rtl_manifest.json').write_bytes((output/'hardware/rtl_320/manifest.json').read_bytes())
        for app in runner.APPS:
            folder=dc/f'{app}_{runner.study.FLIP_VERSION}'; folder.mkdir()
            (folder/'area.rpt').write_text('Total cell area: 850\n')
        runner.save(output/'dc_latest.json',dict(directory=str(dc),files={
            p.relative_to(dc).as_posix():runner.sha(p) for p in dc.rglob('*') if p.is_file()}))
        with patch.object(runner,'verification'):
            summaries = runner.report(output)
        self.assertTrue(all(r['flip_only_area']==850 and r['flip_overhead']==50 and
                            r['compensation_overhead']==20 for r in summaries))
        config = runner.read(output/'configurations.json')
        self.assertTrue(all(r['unit_replacements'] for r in config['fixed']))


if __name__ == '__main__':
    unittest.main()
