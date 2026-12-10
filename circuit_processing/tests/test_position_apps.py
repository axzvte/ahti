"""All-app geometry, unchanged arithmetic and position/DC protocol checks."""
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import test_roi_input as roi_fixtures
from test_dc_sources import HARNESS

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts'),str(ROOT/'hardware/scripts')]
import position_experiment as experiment
from generate_rtl import generate_bundle,PROFILES
from rtl_area import area_rect_position_rtl
from rtl_roi_events import emit_event_position,event_control,lfsr_states


class PositionAppsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.directory = Path(cls.temp.name)/'all apps with spaces'
        cls.directory.mkdir()
        cls.roi = cls.directory/'synthetic ROI fixture'
        cls.roi.mkdir()
        roi_fixtures.RoiInputTests().write_fixture(cls.roi)
        cls.output = cls.directory/'experiment'
        experiment.generate(cls.output,roi_run=cls.roi,applications=['all'])
        cls.bundle,cls.manifest = experiment.load_experiment(cls.output)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_geometry_uses_original_pixel_strip_or_full_tile_rule(self):
        records = self.manifest['position_comparison']['applications']
        self.assertEqual(set(records),set(PROFILES))
        for app in ('gaussian7','sobel7','fir7','fir16','conv3'):
            self.assertEqual(records[app]['side'],[320,320])
            self.assertEqual(records[app]['bounds'],[129,140,188,199])
        for app in ('dct_shared','dwt97_shared'):
            self.assertEqual(records[app]['side'],[40,40])
            self.assertEqual(records[app]['bounds'],[17,18,23,24])
            self.assertEqual(records[app]['declared_state_bits'],
                             dict(original=14,binary_events=16,lfsr_events=16))
        self.assertEqual(records['fft8']['side'],[40,320])
        self.assertEqual(records['fft8']['bounds'],[17,140,23,199])
        self.assertEqual(records['matmul2']['side'],[160,160])
        self.assertEqual(records['matmul2']['bounds'],[65,70,94,99])
        self.assertEqual(len(experiment.select_apps()),8)
        self.assertNotIn('fir7',experiment.select_apps())
        self.assertEqual(experiment.select_apps(['sobel7_mixed_approx']),['sobel7'])
        with self.assertRaisesRegex(ValueError,'Unknown application'):
            experiment.select_apps(['typo'])
        for width in (6,8,9):
            self.assertEqual(set(lfsr_states(width)),set(range(1,1<<width)))

    def test_all_old_references_and_arithmetic_or_schedule_are_byte_identical(self):
        config = json.loads((self.output/'frozen.json').read_text())
        legacy = self.directory/'legacy'
        generate_bundle(legacy,config,include_exact=True)
        old = json.loads((legacy/'manifest.json').read_text())
        for source in old['sha256']:
            self.assertEqual((legacy/source).read_bytes(),(self.bundle/source).read_bytes())
        for app in PROFILES:
            original = (self.bundle/f'rtl/{app}/processed.sv').read_text()
            for method,version in list(experiment.METHODS.items())[1:]:
                text = (self.bundle/f'rtl/{app}/{version}.sv').read_text()
                normalized = re.sub(rf'\b{app}_{version}(_core)?\b',
                                    lambda m:f'{app}_processed'+(m[1] or ''),text)
                if app == 'dwt97_shared':
                    strip = lambda s: re.sub(r'wire active[\s\S]*?wire flip_site','wire flip_site',s,count=1)
                    self.assertEqual(strip(normalized),strip(original))
                else:
                    self.assertEqual(normalized.split('endmodule',1)[0],original.split('endmodule',1)[0])
                if app == 'dct_shared':
                    self.assertIn('block_inside<=roi_inside;',text)
                if app == 'dwt97_shared':
                    self.assertIn('flip_tile <= roi_inside;',text)
                target = next(t for t in self.manifest['targets'] if
                              t['application']==app and t['version']==version)
                self.assertEqual(len(target['sources']),3)
                self.assertTrue(all('verification' not in p for p in target['sources']))

    def test_app_specific_controller_hash_is_checked(self):
        source = self.bundle/'rtl/common/pos_fft8_roi_lfsr_events.sv'
        original = source.read_bytes()
        try:
            source.write_text('changed')
            with self.assertRaisesRegex(ValueError,'Generated RTL changed'):
                experiment.load_experiment(self.output)
        finally:
            source.write_bytes(original)

    def test_dwt_composition_rejects_changes_to_real_arithmetic(self):
        experiment.dwt_identity(self.bundle)
        source = self.bundle/'rtl/dwt97_shared/roi_lfsr_events.sv'
        original = source.read_bytes()
        try:
            text = original.decode()
            self.assertIn('multiplier_input * coefficient',text)
            source.write_text(text.replace('multiplier_input * coefficient','multiplier_input + coefficient',1))
            with self.assertRaisesRegex(ValueError,'compositional verification is invalid'):
                experiment.dwt_identity(self.bundle)
        finally:
            source.write_bytes(original)

    def test_summary_uses_each_app_baseline_and_keeps_negative_savings(self):
        directory = self.directory/'numeric summary'
        directory.mkdir()
        manifest = json.loads(json.dumps(self.manifest))
        manifest['position_comparison']['applications'] = {
            app:manifest['position_comparison']['applications'][app] for app in ('gaussian7','dct_shared')}
        (directory/'rtl_manifest.json').write_text(json.dumps(manifest))
        for app,base,lfsr in (('gaussian7',800,950),('dct_shared',900,1050)):
            for version,total,seq in (('exact',1200,500),('baseline',base,500),('processed',1000,600),
                                       ('roi_binary_events',980,610),('roi_lfsr_events',lfsr,610)):
                path = directory/f'{app}_{version}'
                path.mkdir()
                (path/'area.rpt').write_text(f'Total cell area: {total}\n'
                    f'Combinational area: {total-seq}\nNoncombinational area: {seq}\n')
        rows = {(r['application'],r['method']):r for r in experiment.summarize(directory)}
        gaussian = rows['gaussian7','lfsr_events']
        self.assertEqual(gaussian['added_area'],150)
        self.assertEqual(gaussian['added_sequential_area'],110)
        self.assertEqual(gaussian['added_combinational_area'],40)
        self.assertEqual(gaussian['saved_added_percent'],25)
        self.assertEqual(rows['dct_shared','lfsr_events']['saved_added_percent'],-50)

    @unittest.skipUnless(all(shutil.which(t) for t in ('iverilog','vvp')),'Icarus required')
    def test_rectangular_and_block_controller_grids_full_frames_and_edge_cases(self):
        directory = self.directory/'controller tests'
        directory.mkdir()
        # Arithmetic is a one-bit output probe here. The real eight-application
        # arithmetic/full-frame comparisons run through position_experiment.check.
        for nx,ny in ((40,40),(40,320),(160,160)):
            wx,wy = (nx-1).bit_length(),(ny-1).bit_length()
            for bounds in ([1,1,nx-1,ny-1],[0,0,nx,ny],[nx-1,ny-1,nx,ny],[0,0,0,0]):
                with self.subTest(grid=(nx,ny),bounds=bounds):
                    g = dict(side=[nx,ny],widths=[wx,wy],bounds=bounds,sequential=False,
                             input_bits=8,output_bits=8,output_port='pixel',latency=0,accepted_samples=nx*ny)
                    modules = [area_rect_position_rtl()]
                    for method,version in experiment.METHODS.items():
                        if method == 'original':
                            l,t,r,b = bounds
                            control = f'''wire active; wire [{wx-1}:0] x; wire [{wy-1}:0] y;
wire accept=in_valid && in_ready;
roi_rect_position #(.STEP_X({320//nx}),.STEP_Y({320//ny})) position(
 .clk(clk),.rst_n(rst_n),.frame_start(frame_start),.advance(accept),.active(active),.x(x),.y(y));
assign in_ready=active && rst_n && !frame_start;
wire flip_enable=accept && x>={l} && x<{r} && y>={t} && y<{b};
'''
                        else:
                            use_lfsr = method == 'lfsr_events'
                            module = f'toy_pos_{method}'
                            modules.append(emit_event_position(bounds,lfsr=use_lfsr,
                                           side_x=nx,side_y=ny,module=module))
                            control = event_control(lfsr=use_lfsr,module=module)
                        modules.append(f'''module toy_{version}(input wire clk,rst_n,frame_start,in_valid,
 output wire in_ready,input wire [7:0] samples,output wire [7:0] pixel);
{control}assign pixel=samples ^ {{7'd0,flip_enable}};
endmodule
''')
                    (directory/'tb.sv').write_text('\n'.join(modules)+experiment.bench('toy',g))
                    for axis,width,side in zip(('x','y'),(wx,wy),(nx,ny)):
                        (directory/f'codes_{axis}.hex').write_text(''.join(f'{v:x}\n' for v in lfsr_states(width)[:side]))
                    subprocess.run(['iverilog','-g2012','-s','tb','-o','tb.out','tb.sv'],cwd=directory,
                                   capture_output=True,text=True,check=True)
                    process = subprocess.run(['vvp','tb.out'],cwd=directory,capture_output=True,text=True,
                                             check=True,timeout=120)
                    self.assertIn(f'PASS toy: {nx*ny} accepted samples',process.stdout)

    @unittest.skipUnless(shutil.which('tclsh'),'Tcl required')
    def test_dc_handoff_uses_all_targets_and_reports_per_application(self):
        harness = self.directory/'recorder.tcl'
        harness.write_text(HARNESS)
        launcher = self.directory/'dc_shell'
        launcher.write_text('#!/usr/bin/env bash\nexec '+shlex.quote(shutil.which('tclsh'))+
                            ' '+shlex.quote(str(harness))+' "$@"\n')
        library = self.directory/'dummy.db'
        library.write_text('TEST RECORDER ONLY; NOT A TECHNOLOGY LIBRARY')
        log = self.directory/'analyzed.log'
        env = dict(DC_SHELL=str(launcher),DC_LIB=str(library),DC_TEST_ANALYZE_LOG=str(log),DC_PERIOD='12.5')
        def verification_stub(output,*,full_dwt=False):
            # Handoff test only; real RTL verification is an independent check.
            work = Path(output)/'verification'
            work.mkdir(exist_ok=True)
            (work/'verification.json').write_text('{"status":"test-handoff-only"}')
        with patch.dict(os.environ,env),patch.object(experiment,'verify',side_effect=verification_stub) as verified:
            dc = experiment.synthesize(self.output)
        verified.assert_called_once_with(self.output,full_dwt=False)
        metadata = json.loads((dc/'dc_metadata.json').read_text())
        self.assertEqual(metadata['clock_period_ns'],12.5)
        self.assertEqual(metadata['library_sha256'],hashlib.sha256(library.read_bytes()).hexdigest())
        records = [line for line in log.read_text().splitlines() if line.startswith('TARGET ')]
        expected = {f'TARGET {a} {v}' for a in PROFILES for v in ('exact','baseline',*experiment.METHODS.values())}
        self.assertEqual(set(records),expected)
        with (dc/'area_summary.csv').open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows),27)
        self.assertTrue(all(float(r['total_area'])==1 for r in rows)) # Dummy reports, not measured area.
        self.assertEqual({r['application'] for r in rows},set(PROFILES))
        self.assertTrue(all(r['added_sequential_area']=='' for r in rows))


if __name__ == '__main__':
    unittest.main()
