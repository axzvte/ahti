"""Exact-reference arithmetic and unchanged legacy RTL/area comparisons."""
import csv
import ctypes
import json
import os
from pathlib import Path
import random
import shlex
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

from test_dc_sources import HARNESS
import test_roi_input as roi_fixtures

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT / 'hardware/scripts')]
from fixed_roi_pipeline import freeze
from generate_rtl import generate_bundle, PROFILES
from summarize_area import summarize


class ExactAreaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.directory = Path(cls.temp.name)
        cls.roi = cls.directory / 'synthetic ROI fixture'
        cls.roi.mkdir()
        roi_fixtures.RoiInputTests().write_fixture(cls.roi)
        args = dict(roi_run=cls.roi, threshold=90, circuit=[], min_bit=4,
                    max_evaluations=512, max_candidates=128)
        cls.configs, cls.bundles = {}, {}
        for family in ('original', 'changed'):
            path = cls.directory / (family + '.json')
            freeze(SimpleNamespace(**args, baseline=family, output=path,
                   reference=cls.directory/'original.json' if family == 'changed' else None))
            config = json.loads(path.read_text())
            cls.configs[family] = config
            for exact in (False, True):
                bundle = cls.directory / f'{family}_{exact}'
                generate_bundle(bundle, config, include_exact=exact)
                cls.bundles[family, exact] = bundle

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_adds_nine_exact_tops_without_changing_any_legacy_rtl_or_freeze(self):
        for family in ('original', 'changed'):
            old, new = (self.bundles[family, exact] for exact in (False, True))
            a, b = (json.loads((p/'manifest.json').read_text()) for p in (old, new))
            self.assertEqual(a['targets'], [t for t in b['targets'] if t['version'] != 'exact'])
            for relative in a['sha256']:
                self.assertEqual((old/relative).read_bytes(), (new/relative).read_bytes())
            exact = [t for t in b['targets'] if t['version'] == 'exact']
            self.assertEqual({t['application'] for t in exact}, set(PROFILES))
            for target in exact:
                self.assertEqual(target['sources'], [f"rtl/{target['application']}/exact.sv"])
                text = (new/target['sources'][0]).read_text()
                self.assertNotIn('approx_', text)
                self.assertNotIn('position(', text)
            self.assertEqual(self.configs[family], json.loads((self.directory/(family+'.json')).read_text()))

    def test_application_filter_keeps_the_same_frozen_baseline_and_rejects_typos(self):
        bundle = self.directory / 'filtered'
        generate_bundle(bundle, self.configs['original'], include_exact=True,
                        applications=['fir7', 'sobel7_mixed_approx'])
        manifest = json.loads((bundle/'manifest.json').read_text())
        self.assertEqual({t['application'] for t in manifest['targets']}, {'fir7', 'sobel7'})
        self.assertEqual(manifest['frozen_sha256'],
            json.loads((self.bundles['original', True]/'manifest.json').read_text())['frozen_sha256'])
        destination = self.directory / 'typo'
        with self.assertRaisesRegex(ValueError, 'application selection'):
            generate_bundle(destination, self.configs['original'], include_exact=True, applications=['typo'])
        self.assertFalse(destination.exists())

    @unittest.skipUnless(shutil.which('cc') and shutil.which('iverilog') and shutil.which('vvp'),
                         'C compiler and Icarus required')
    def test_all_nine_exact_rtl_tops_match_native_c_at_their_original_area_boundaries(self):
        directory = self.directory / 'functional'
        directory.mkdir()
        # The original area scope includes forward DCT coefficients, not the
        # software inverse. Reuse the C kernel's dct1d twice as its reference.
        wrapper = directory / 'forward.c'
        wrapper.write_text('''
void dct1d(int input[8], int output[8]);
void dct_area_reference(int input[64], double output[64]) {
 int rows[64], v[8], w[8];
 for(int r=0;r<8;r++) {
  for(int c=0;c<8;c++) v[c]=input[8*r+c]-128;
  dct1d(v,w);
  for(int k=0;k<8;k++) rows[8*r+k]=w[k];
 }
 for(int c=0;c<8;c++) {
  for(int r=0;r<8;r++) v[r]=rows[8*r+c];
  dct1d(v,w);
  for(int k=0;k<8;k++) output[8*k+c]=w[k];
 }
}
''')
        library = directory / 'exact.so'
        subprocess.run(['cc', '-std=c99', '-O2', '-shared', '-fPIC',
                        *map(str, sorted((ROOT/'kernels').glob('*.c'))), str(wrapper),
                        '-lm', '-o', str(library)], check=True, capture_output=True)
        native = ctypes.CDLL(str(library))
        bundle = self.bundles['original', True]
        targets = json.loads((bundle/'manifest.json').read_text())['targets']
        rng = random.Random(20261209)
        def pack(values, bits):
            return sum((int(v)&((1<<bits)-1)) << (bits*i) for i,v in enumerate(values))
        for target in targets:
            if target['version'] != 'exact':
                continue
            app = target['application']
            with self.subTest(app=app):
                profile = self.configs['original']['input_circuits'][PROFILES[app]]
                count = len(profile['ir']['inputs'])
                values = [[v]*count for v in (0, 128, 255)]
                values += [[255*(i%2) for i in range(count)]]
                values += [[255 if i==j else 0 for i in range(count)] for j in (0,count//2,count-1)]
                values += [[rng.randrange(256) for _ in range(count)] for _ in range(24)]
                expected = []
                for row in values:
                    inputs = (ctypes.c_int * count)(*row)
                    if app == 'fft8':
                        real, imag = (ctypes.c_int*8)(), (ctypes.c_int*8)()
                        native.fft8_forward(inputs, real, imag)
                        result = [v for pair in zip(real, imag) for v in pair]
                    else:
                        size = 64 if app == 'dct_shared' else len(profile['ir']['outputs'])
                        result = (ctypes.c_double*size)()
                        entry = 'dct_area_reference' if app == 'dct_shared' else profile['source']['entry']
                        getattr(native, entry)(inputs, result)
                    bits = 32 if app in ('fft8', 'dct_shared') else 8
                    expected.append(pack(result, bits))
                sample_bits = count*8
                result_bits = (512 if app == 'fft8' else 2048 if app == 'dct_shared'
                               else 8*len(profile['ir']['outputs']))
                port = ('coefficients' if app in ('fft8','dct_shared')
                        else 'pixel' if result_bits == 8 else 'pixels')
                test = directory / app
                test.mkdir()
                (test/'vectors.hex').write_text(''.join(
                    f'{(out<<sample_bits)|pack(row,8):0{(sample_bits+result_bits+3)//4}x}\n'
                    for row,out in zip(values, expected)))
                sequential = app in ('dct_shared','dwt97_shared')
                controls = ('.clk(clk),.rst_n(rst_n),.frame_start(1\'b0),.in_valid(in_valid),'
                            '.in_ready(in_ready),.out_valid(out_valid),' if sequential else '')
                procedure = '''
   while(in_ready!==1'b1) @(negedge clk);
   in_valid=1; @(negedge clk); in_valid=0;
   cycles=0;
   while(out_valid!==1'b1) begin
    cycles=cycles+1; if(cycles>1300) $fatal(1,"timeout");
    @(negedge clk);
   end
''' if sequential else '   #1;\n'
                bench = test/'tb.sv'
                bench.write_text(f'''module tb;
reg clk=0; always #5 clk=~clk;
reg rst_n=0,in_valid=0;
wire in_ready,out_valid;
reg [{sample_bits-1}:0] samples;
wire [{result_bits-1}:0] result;
reg [{sample_bits+result_bits-1}:0] vectors[0:{len(values)-1}];
integer i,cycles;
{target['top']} dut({controls}.samples(samples),.{port}(result));
initial begin
 $readmemh("vectors.hex",vectors);
 repeat(2) @(negedge clk); rst_n=1;
 for(i=0;i<{len(values)};i=i+1) begin
   samples=vectors[i][{sample_bits-1}:0];
{procedure}
   if(result!==vectors[i][{sample_bits+result_bits-1}:{sample_bits}])
    $fatal(1,"{app} mismatch vector %0d",i);
   @(negedge clk);
 end
 $display("PASS {app} {len(values)} C/RTL vectors"); $finish;
end
endmodule
''')
                subprocess.run(['iverilog', '-g2012', '-s', 'tb', '-o', str(test/'tb.out'),
                                *[str(bundle/p) for p in target['sources']], str(bench)],
                               check=True, capture_output=True, text=True)
                process = subprocess.run(['vvp', str(test/'tb.out')], cwd=test,
                                         check=True, capture_output=True, text=True, timeout=60)
                self.assertIn(f'PASS {app} {len(values)}', process.stdout)

    @unittest.skipUnless(shutil.which('tclsh'), 'Tcl recording harness required')
    def test_public_runner_uses_original_flow_without_images_or_bambu(self):
        harness = self.directory/'recorder.tcl'
        harness.write_text(HARNESS)
        launcher = self.directory/'dc_shell'
        launcher.write_text('#!/usr/bin/env bash\nexec '+shlex.quote(shutil.which('tclsh'))+
                            ' '+shlex.quote(str(harness))+' "$@"\n')
        lib = self.directory/'stub.db'
        lib.write_text('TEST RECORDER ONLY; NOT A TECHNOLOGY LIBRARY')
        for existing in (False, True):
            with self.subTest(reuse_freeze=existing):
                out = self.directory/f'public_{existing}'
                env = dict(os.environ, PYTHON_BIN=sys.executable, ROI_RUN=str(self.roi),
                           ROI_THRESHOLD='90', AREA_COMPARE_DIR=str(out), CIRCUIT_APPS='fir7 fft8',
                           DC_SHELL=str(launcher), DC_LIB=str(lib), DC_TEST_ANALYZE_LOG=str(out)+'.log',
                           DC_PERIOD='12.5', IMAGE_DIR='/not/needed', BAMBU_BIN='/not/needed')
                env.pop('AREA_FROZEN', None)
                if existing:
                    env['AREA_FROZEN'] = str(self.directory/'changed.json')
                    env['ROI_RUN'] = '/not/needed'
                process = subprocess.run(['bash', str(ROOT.parent/'run.sh'), 'area-compare'],
                                         env=env, capture_output=True, text=True, timeout=60)
                self.assertEqual(process.returncode, 0, process.stdout+process.stderr)
                with (out/'dc/area_summary.csv').open() as stream:
                    rows = list(csv.DictReader(stream))
                self.assertEqual({r['application'] for r in rows}, {'fir7', 'fft8'})
                self.assertTrue(all(float(r['exact_area']) == 1 for r in rows))  # Dummy reports.
                metadata = json.loads((out/'dc/dc_metadata.json').read_text())
                self.assertEqual(metadata['clock_period_ns'], 12.5)
                self.assertIn('not die area', metadata['area_metric'])
                self.assertFalse((out/'input_320').exists())
                repeat = subprocess.run(['bash', str(ROOT.parent/'run.sh'), 'area-compare'],
                                        env=env, capture_output=True, text=True, timeout=60)
                self.assertNotEqual(repeat.returncode, 0)
                self.assertIn('Use a new AREA_COMPARE_DIR', repeat.stderr)


class AreaSummaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name)
        self.manifest = dict(targets=[dict(application='fir7', version=v)
                              for v in ('exact','baseline','flip_only','processed')])
        (self.out/'rtl_manifest.json').write_text(json.dumps(self.manifest))
        for variant, area in zip(('exact','baseline','flip_only','processed'), (100,80,90,85)):
            directory = self.out/f'fir7_{variant}'
            directory.mkdir()
            (directory/'area.rpt').write_text(f'Total cell area: {area:.3e}\n')

    def test_exact_approximate_and_injected_area_deltas_have_distinct_denominators(self):
        summarize(self.out)
        with (self.out/'area_summary.csv').open() as stream:
            row = next(csv.DictReader(stream))
        for key, value in dict(exact_area=100, baseline_area=80, processed_area=85,
                               baseline_saving=20, baseline_saving_percent=20,
                               flip_overhead=10, compensation_overhead=-5,
                               total_overhead=5, total_overhead_percent=6.25,
                               processed_minus_exact=-15, processed_minus_exact_percent=-15).items():
            self.assertEqual(float(row[key]), value, key)

    def test_missing_exact_or_declared_flip_report_cannot_be_silently_substituted(self):
        for variant in ('exact', 'flip_only'):
            with self.subTest(variant=variant):
                path = self.out/f'fir7_{variant}/area.rpt'
                content = path.read_text()
                path.unlink()
                with self.assertRaisesRegex(ValueError, 'Missing completed area report'):
                    summarize(self.out)
                path.write_text(content)


if __name__ == '__main__':
    unittest.main()
