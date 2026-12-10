"""FIR7 event/LFSR controllers, boundary alignment and original DC handoff."""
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

from test_dc_sources import HARNESS
import test_roi_input as roi_fixtures

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts'), str(ROOT/'hardware/scripts')]
from generate_rtl import generate_bundle
from fir_roi_experiment import (POSITION_METHODS, generate, load_experiment,
                                summarize_roi, experiment_methods)
from rtl_roi_events import lfsr_states, effective_box, emit_event_position


class FirPositionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.directory = Path(cls.temp.name)/'position experiment with spaces'
        cls.directory.mkdir()
        cls.roi = cls.directory/'synthetic ROI fixture'
        cls.roi.mkdir()
        roi_fixtures.RoiInputTests().write_fixture(cls.roi)
        cls.output = cls.directory/'comparison'
        generate(cls.output, roi_run=cls.roi, suite='position')
        cls.bundle, cls.manifest = load_experiment(cls.output)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_maximal_lfsr_sequence_and_offline_boundary_constants(self):
        states = lfsr_states()
        self.assertEqual(len(states), 511)
        self.assertEqual(set(states), set(range(1,512)))
        for i, state in enumerate(states):
            self.assertEqual((state>>1)|(((state^(state>>4))&1)<<8), states[(i+1)%511])
        text = (self.bundle/'rtl/common/roi_lfsr_events.sv').read_text()
        for position in (128,187,139,198,319):
            self.assertIn(f"9'd{states[position]}", text)
        self.assertNotIn("+1'b1", text)
        self.assertNotIn('$readmem', text)
        self.assertEqual(experiment_methods(self.manifest), POSITION_METHODS)
        self.assertEqual(self.manifest['roi_comparison']['declared_state_bits'],
                         dict(original=19,binary_events=21,lfsr_events=21))

    def test_original_references_and_fir_arithmetic_remain_byte_identical(self):
        config = json.loads((self.output/'frozen.json').read_text())
        legacy = self.directory/'legacy'
        generate_bundle(legacy, config, include_exact=True, applications=['fir7'])
        for path in (legacy/'rtl').rglob('*.sv'):
            self.assertEqual(path.read_bytes(), (self.bundle/path.relative_to(legacy)).read_bytes())
        original = (self.bundle/'rtl/fir7/processed.sv').read_text().split('endmodule',1)[0]
        for method, version in POSITION_METHODS.items():
            text = (self.bundle/f'rtl/fir7/{version}.sv').read_text()
            core = text.split('endmodule',1)[0]
            core = re.sub(rf'\bfir7_{version}_core\b', 'fir7_processed_core', core)
            self.assertEqual(core, original)
            if method != 'original':
                target = next(t for t in self.manifest['targets'] if t['version'] == version)
                self.assertEqual(target['sources'][:-1],
                                 ['rtl/common/evoapprox_units.sv',f'rtl/common/{version}.sv'])
                self.assertNotIn('wire interior=', text)
                self.assertNotIn('roi_position #', text)
        with self.assertRaisesRegex(ValueError, 'Unknown FIR7 comparison suite'):
            generate(self.directory/'invalid', roi_run=self.roi, suite='typo')

    def test_effective_geometry_is_exact_intersection_with_existing_fir_border_rule(self):
        profile = json.loads((self.output/'frozen.json').read_text())['input_circuits']['fir7']
        self.assertEqual(effective_box(profile,[129,140,188,199]), [129,140,188,199])
        self.assertEqual(effective_box(profile,[0,0,320,320]), [3,0,317,320])
        self.assertEqual(effective_box(profile,[0,0,3,320]), [0,0,0,0])
        self.assertEqual(effective_box(profile,[316,319,320,320]), [316,319,317,320])
        with self.assertRaisesRegex(ValueError, 'Invalid effective ROI'):
            emit_event_position([0,0,321,320])

    @unittest.skipUnless(all(shutil.which(t) for t in ('iverilog','vvp')), 'Icarus required')
    def test_controller_rtl_for_full_frame_edges_single_pixels_and_empty_regions(self):
        directory = self.directory/'controllers'
        directory.mkdir()
        boxes = ([129,140,188,199], [0,0,320,320], [0,0,1,1],
                 [319,319,320,320], [0,140,320,199], [129,0,188,320], [0,0,0,0])
        modules, instances, checks = [], [], []
        for i, box in enumerate(boxes):
            for lfsr in (False,True):
                name = f'c{i}_{int(lfsr)}'
                original = 'roi_lfsr_events' if lfsr else 'roi_binary_events'
                modules.append(emit_event_position(box,lfsr=lfsr).replace('module '+original+'(',
                                                                         'module '+name+'(',1))
                instances.append(f'wire a_{name},h_{name};\n{name} {name}_dut('
                    f'.clk(clk),.rst_n(rst_n),.frame_start(start),.advance(advance),'
                    f'.active(a_{name}),.roi_inside(h_{name}));\n')
                x = f'{name}_dut.x_state !== codes[ex]' if lfsr else f'{name}_dut.x !== ex'
                y = f'{name}_dut.y_state !== codes[ey]' if lfsr else f'{name}_dut.y !== ey'
                checks.append(f'''if(a_{name} !== running || {x} || {y})
 $fatal(1,"{name}: coordinate/active at %0d,%0d",ex,ey);
expected=(ex>={box[0]} && ex<{box[2]} && ey>={box[1]} && ey<{box[3]});
if(h_{name} !== expected) $fatal(1,"{name}: region at %0d,%0d",ex,ey);
''')
        (directory/'codes.hex').write_text(''.join(f'{v:03x}\n' for v in lfsr_states()[:320]))
        bench = ''.join(modules)+f'''module tb;
reg clk=0; always #5 clk=~clk;
reg rst_n=0,start=0,advance=0,running=0,expected;
reg [8:0] codes[0:319];
integer ex=0,ey=0,accepted=0,cycles=0;
{''.join(instances)}
task tick(input r,input s,input a);
begin
 @(negedge clk); rst_n=r; start=s; advance=a;
 if(!r) begin running=0; ex=0; ey=0; end
 #1;
 {''.join(checks)}
 @(posedge clk);
 if(!r) begin running=0; ex=0; ey=0; accepted=0; end
 else if(s) begin running=1; ex=0; ey=0; accepted=0; end
 else if(a && running) begin
  accepted=accepted+1;
  if(ex<319) ex=ex+1;
  else begin ex=0; if(ey<319) ey=ey+1; else running=0; end
 end
 #1; cycles=cycles+1; if(cycles>120000) $fatal(1,"timeout");
end
endtask
initial begin
 $readmemh("codes.hex",codes);
 tick(0,0,0); tick(1,0,1); tick(1,1,1);
 repeat(700) tick(1,0,1); tick(1,1,1);
 repeat(500) tick(1,0,1); tick(0,0,1);
 tick(1,0,1); tick(1,1,1);
 while(accepted<102400) tick(1,0,cycles%11!=0);
 repeat(3) tick(1,0,1); tick(1,1,1); repeat(350) tick(1,0,1);
 $display("PASS 14 controllers: full frame, edge, singleton, empty ROI and stalls"); $finish;
end
endmodule
'''
        (directory/'tb.sv').write_text(bench)
        subprocess.run(['iverilog','-g2012','-s','tb','-o','tb.out','tb.sv'],cwd=directory,
                       check=True,capture_output=True,text=True)
        result = subprocess.run(['vvp','tb.out'],cwd=directory,check=True,capture_output=True,
                                text=True,timeout=120)
        self.assertIn('PASS 14 controllers',result.stdout)

    @unittest.skipUnless(all(shutil.which(t) for t in ('iverilog','vvp','tclsh')), 'Icarus/Tcl required')
    def test_public_all_entry_verifies_then_synthesizes_five_original_flow_targets(self):
        harness = self.directory/'dc_recorder.tcl'
        harness.write_text(HARNESS)
        launcher = self.directory/'dc_shell'
        launcher.write_text('#!/usr/bin/env bash\nexec '+shlex.quote(shutil.which('tclsh'))+
                            ' '+shlex.quote(str(harness))+' "$@"\n')
        library = self.directory/'dummy.db'
        library.write_text('TEST RECORDER ONLY: no technology library')
        log = self.directory/'analyzed.log'
        env = dict(os.environ, DC_SHELL=str(launcher), DC_LIB=str(library),
                   DC_PERIOD='12.5', DC_TEST_ANALYZE_LOG=str(log))
        output = self.directory/'public entry'
        process = subprocess.run([sys.executable,str(ROOT/'hardware/scripts/fir_roi_experiment.py'),
            'all','--suite','position','--frozen',str(self.output/'frozen.json'),'--output',str(output)],
            env=env,capture_output=True,text=True,timeout=420)
        self.assertEqual(process.returncode,0,process.stdout+process.stderr)
        self.assertIn('PASS FIR7: 102400 pixels; 3 identical enables/outputs',process.stdout)
        latest = json.loads((output/'latest_dc.json').read_text())
        dc = Path(latest['directory'])
        metadata = json.loads((dc/'dc_metadata.json').read_text())
        self.assertEqual(metadata['clock_period_ns'],12.5)
        self.assertEqual(metadata['library_sha256'],hashlib.sha256(library.read_bytes()).hexdigest())
        records = [line for line in log.read_text().splitlines() if line.startswith('TARGET ')]
        self.assertEqual(set(records),{f'TARGET fir7 {v}' for v in ('exact','baseline',*POSITION_METHODS.values())})
        self.assertNotIn('lfsr_codes.hex',log.read_text())
        with (dc/'area_summary.csv').open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual([r['method'] for r in rows],list(POSITION_METHODS))
        self.assertEqual([int(r['declared_state_bits']) for r in rows],[19,21,21])
        self.assertTrue(all(float(r['total_area'])==1 for r in rows))  # Dummy reports only.
        self.assertTrue(all(r['added_sequential_area']=='' for r in rows))
        report = json.loads((dc/'verification.json').read_text())
        self.assertEqual(report['methods'],list(POSITION_METHODS))

    def test_area_summary_separates_added_sequential_and_combinational_area(self):
        directory = self.directory/'area summary'
        directory.mkdir()
        (directory/'rtl_manifest.json').write_text(json.dumps(self.manifest))
        for version,total,seq in (('exact',1000,0),('baseline',800,0),('processed',1000,100),
                                   ('roi_binary_events',980,110),('roi_lfsr_events',950,110)):
            path = directory/f'fir7_{version}'
            path.mkdir()
            (path/'area.rpt').write_text(f'Total cell area: {total}\n'
                f'Combinational area: {total-seq}\nNoncombinational area: {seq}\n')
        rows = {r['method']:r for r in summarize_roi(directory)}
        row = rows['lfsr_events']
        self.assertEqual(row['added_combinational_area'],40)
        self.assertEqual(row['added_sequential_area'],110)
        self.assertEqual(row['added_area'],150)
        self.assertEqual(row['saved_added_percent'],25)


if __name__ == '__main__':
    unittest.main()
