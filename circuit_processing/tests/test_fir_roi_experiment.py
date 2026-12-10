"""Exact ROI preservation, unchanged FIR logic and DC experiment handoff."""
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

import test_roi_input as roi_fixtures
from test_dc_sources import HARNESS

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts'), str(ROOT/'hardware/scripts')]
from generate_rtl import generate_bundle
from fir_roi_experiment import (METHODS, comparison_width, generate, load_experiment,
                                roi_logic, summarize_roi)


class FirRoiExperimentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.directory = Path(cls.temp.name)/'experiment with spaces'
        cls.directory.mkdir()
        cls.roi = cls.directory/'synthetic ROI fixture'
        cls.roi.mkdir()
        roi_fixtures.RoiInputTests().write_fixture(cls.roi)
        cls.output = cls.directory/'comparison'
        generate(cls.output, roi_run=cls.roi)
        cls.bundle, cls.manifest = load_experiment(cls.output)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_reachable_range_proof_retains_bits_when_projection_would_alias(self):
        self.assertEqual(comparison_width(129, 188), 8)
        self.assertEqual(comparison_width(140, 199), 8)
        for low, high in ((0,59), (256,300), (1,320)):
            with self.subTest(interval=(low,high)):
                self.assertEqual(comparison_width(low, high), 9)
        for low, high in ((0,0), (-1,10), (310,321)):
            with self.assertRaises(ValueError):
                comparison_width(low, high)
        # The original counter is still 9-bit, independent of comparator width.
        self.assertEqual(self.manifest['roi_comparison']['position_register_bits'],
                         dict(x=9, y=9, active=1))
        self.assertEqual(self.manifest['roi_comparison']['boundary_register_bits'], 0)

    def test_combination_keeps_modulo_256_instead_of_truncating_the_offset_to_six_bits(self):
        declarations, condition = roi_logic([129,140,188,199], 'combined')
        self.assertIn("wire [7:0] roi_dx=x[7:0]-8'd129;", declarations)
        self.assertIn("roi_dx<8'd59", condition)
        self.assertNotIn('[5:0]', declarations)
        # This regression would be missed by testing only the interval's edges.
        self.assertLess((193-129)&63, 59)
        self.assertGreaterEqual((193-129)&255, 59)
        for method in METHODS:
            self.assertIsInstance(roi_logic([129,140,188,199], method), tuple)
        with self.assertRaises(ValueError):
            roi_logic([129,140,188,199], 'typo')

    def test_original_files_and_each_arithmetic_core_are_byte_identical(self):
        config = json.loads((self.output/'frozen.json').read_text())
        legacy = self.directory/'legacy'
        generate_bundle(legacy, config, include_exact=True, applications=['fir7'])
        manifest = json.loads((legacy/'manifest.json').read_text())
        for source in manifest['sha256']:
            self.assertEqual((legacy/source).read_bytes(), (self.bundle/source).read_bytes())
        original = (self.bundle/'rtl/fir7/processed.sv').read_text().split('endmodule',1)[0]
        for method, version in METHODS.items():
            text = (self.bundle/f'rtl/fir7/{version}.sv').read_text()
            core = text.split('endmodule',1)[0]
            normalized = re.sub(rf'\bfir7_{version}_core\b', 'fir7_processed_core', core)
            self.assertEqual(normalized, original)
        with self.assertRaisesRegex(ValueError, 'new experiment output'):
            generate(self.output, roi_run=self.roi)

    def test_frozen_input_and_rtl_hashes_are_enforced(self):
        output = self.directory/'copy'
        generate(output, frozen=self.output/'frozen.json')
        bundle, _ = load_experiment(output)
        frozen_path = output/'frozen.json'
        frozen = frozen_path.read_text()
        frozen_path.write_text(frozen+' ')
        with self.assertRaisesRegex(ValueError, 'Frozen configuration changed'):
            load_experiment(output)
        frozen_path.write_text(frozen)
        (bundle/'rtl/fir7/roi_combined.sv').write_text('changed')
        with self.assertRaisesRegex(ValueError, 'Generated RTL changed'):
            load_experiment(output)

    @unittest.skipUnless(all(shutil.which(t) for t in ('iverilog','vvp','tclsh')),
                         'Icarus and Tcl are needed for the functional/DC-handoff test')
    def test_public_dc_entry_verifies_full_frame_and_uses_one_library_and_constraint_set(self):
        harness = self.directory/'dc_recorder.tcl'
        harness.write_text(HARNESS)
        launcher = self.directory/'dc_shell'
        launcher.write_text('#!/usr/bin/env bash\nexec '+shlex.quote(shutil.which('tclsh'))+
                            ' '+shlex.quote(str(harness))+' "$@"\n')
        library = self.directory/'dummy.db'
        library.write_text('TEST RECORDER ONLY: no technology library')
        analyze_log = self.directory/'analyzed.log'
        env = dict(os.environ, DC_SHELL=str(launcher), DC_LIB=str(library),
                   DC_PERIOD='12.5', DC_TEST_ANALYZE_LOG=str(analyze_log))
        process = subprocess.run([sys.executable, str(ROOT/'hardware/scripts/fir_roi_experiment.py'),
                                  'dc', '--output', str(self.output)], env=env,
                                 capture_output=True, text=True, timeout=420)
        self.assertEqual(process.returncode, 0, process.stdout+process.stderr)
        self.assertIn('PASS predicates: 102400', process.stdout)
        self.assertIn('PASS FIR7: 102400', process.stdout)
        report = json.loads((self.output/'verification/verification.json').read_text())
        self.assertEqual(report['status'], 'passed')
        self.assertEqual(report['manifest_sha256'],
                         hashlib.sha256((self.bundle/'manifest.json').read_bytes()).hexdigest())
        latest = json.loads((self.output/'latest_dc.json').read_text())
        dc = Path(latest['directory'])
        metadata = json.loads((dc/'dc_metadata.json').read_text())
        self.assertEqual(metadata['clock_period_ns'], 12.5)
        self.assertEqual(metadata['library_sha256'], hashlib.sha256(library.read_bytes()).hexdigest())
        targets = [line for line in analyze_log.read_text().splitlines() if line.startswith('TARGET ')]
        self.assertEqual(set(targets), {f'TARGET fir7 {v}' for v in ('exact','baseline',*METHODS.values())})
        with (dc/'area_summary.csv').open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual([r['method'] for r in rows], list(METHODS))
        # The Tcl recorder's 1.0 is a dummy report, never an area measurement.
        self.assertTrue(all(float(r['total_area']) == 1 for r in rows))
        self.assertTrue(all(r['saved_added_percent'] == '' for r in rows))

    def test_summary_distinguishes_total_area_reduction_from_added_area_reduction(self):
        directory = self.directory/'summary'
        directory.mkdir()
        (directory/'rtl_manifest.json').write_text(json.dumps(self.manifest))
        for version, area in zip(('exact','baseline',*METHODS.values()), (1000,800,1000,980,1010,970)):
            path = directory/f'fir7_{version}'
            path.mkdir()
            (path/'area.rpt').write_text(f'Total cell area: {area}\n'
                                        f'Combinational area: {area-100}\nNoncombinational area: 100\n')
        rows = {r['method']:r for r in summarize_roi(directory)}
        combined = rows['combined']
        self.assertEqual(combined['added_area'], 170)
        self.assertEqual(combined['saved_added_area'], 30)
        self.assertEqual(combined['saved_added_percent'], 15)
        self.assertEqual(combined['total_reduction_percent'], 3)
        self.assertEqual(combined['sequential_area'], 100)
        self.assertEqual(rows['offset']['saved_added_area'], -10)
        (directory/'fir7_roi_combined/area.rpt').write_text('Total cell area: nan\n')
        with self.assertRaisesRegex(ValueError, 'Invalid Total cell area'):
            summarize_roi(directory)


if __name__ == '__main__':
    unittest.main()
