"""Independent DSP references, certified selection, and RTL data/control checks."""
import copy
import ctypes
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts'), str(ROOT/'hardware/scripts')]
from circuit_sources import load_profile
from fixed_roi_pipeline import APPS, next_error_grade, unit_bounds
from rtl_area import area_position_rtl, area_rect_position_rtl, emit_area_stencil
from rtl_fft import core_profile, emit_fft8, selected_site
from rtl_units import generate_units
import unit_policy

BOX = [129, 140, 188, 199]


class FirFftTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.directory = Path(cls.temp.name)
        cc = shutil.which('cc')
        if not cc:
            raise unittest.SkipTest('C compiler required for independent kernel/adder checks')
        library = cls.directory/'kernels.so'
        subprocess.run([cc, '-std=c99', '-O2', '-shared', '-fPIC',
                        str(ROOT/'kernels/fir7.c'), str(ROOT/'kernels/fft8.c'),
                        *map(str, sorted((ROOT/'third_party/evoapproxlib').glob('add12se_*.c'))),
                        '-lm', '-o', str(library)], check=True, capture_output=True)
        cls.native = ctypes.CDLL(str(library))
        cls.native.fir7_kernel.restype = cls.native.fft8_kernel.restype = None
        cls.native.fft8_forward.restype = None
        cls.profiles = {name: load_profile(ROOT/f'configs/circuits/{name}.json') for name in ('fir7','fft8')}
        cls.fft_core = core_profile(ROOT, cls.profiles['fft8']['baseline'])
        cls.plans = {}
        costs = json.loads((ROOT/'configs/nangate45_unit_costs.json').read_text())
        for name, profile in cls.profiles.items():
            plan = unit_policy.plan(profile, unit_bounds(), costs, 320, BOX)
            plan['unit_node'] = next(op['unit_node'] for op in profile['ir']['operations']
                                     if op['id'] == plan['node'])
            cls.plans[name] = plan

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def run_ir(self, profile, pixels, plan=None, flip=False, exact=False):
        values = {item['id']: int(value) for item, value in zip(profile['ir']['inputs'], pixels)}
        assignments = {item['node']: item['unit'] for item in profile['baseline']}
        if plan:
            assignments.update({item['node']: item['unit'] for item in plan['unit_replacements']})
            assignments.update({group: 'exact' for group in plan['exact_nodes']})
        def operand(value):
            return values[value] if isinstance(value, str) else value
        for op in profile['ir']['operations']:
            args = list(map(operand, op['args']))
            a = args[0]
            kind = op['op']
            if kind in ('add', 'sub'):
                b = args[1] if kind == 'add' else -args[1]
                unit = assignments.get(op.get('unit_node'), 'exact')
                if exact or unit == 'exact':
                    value = a+b
                else:
                    self.assertTrue(-2048 <= a <= 2047 and -2048 <= b <= 2047)
                    function = getattr(self.native, 'add12se_'+unit)
                    function.argtypes = [ctypes.c_uint64, ctypes.c_uint64]
                    function.restype = ctypes.c_uint64
                    value = function(int(b)&4095, int(a)&4095)&8191
                    if value&4096:
                        value -= 8192
            elif kind == 'scale': value = a*op['factor']
            elif kind == 'round_shift':
                scaled = a/(1 << op['bits'])
                value = math.floor(scaled+.5) if scaled >= 0 else math.ceil(scaled-.5)
            elif kind == 'shift': value = int(a) >> op['bits']
            elif kind == 'clamp': value = min(op['max'], max(op['min'], a))
            elif kind == 'abs': value = abs(a)
            elif kind == 'round_even': value = round(a)
            elif kind == 'trunc': value = math.trunc(a)
            else: raise AssertionError(kind)
            if flip and op['id'] == plan['node']:
                value = int(value) ^ (1 << plan['bit'])
            values[op['id']] = value
        return np.asarray([operand(item['value']) for item in profile['ir']['outputs']])

    def test_fir_against_direct_convolution_and_exact_ir(self):
        vectors = np.vstack([np.zeros(7), np.full(7,255), np.eye(7)*255,
                             np.random.default_rng(1).integers(0,256,(96,7))]).astype(int)
        for vector in vectors:
            output = (ctypes.c_double*1)()
            self.native.fir7_kernel((ctypes.c_int*7)(*vector), output)
            expected = math.floor(np.dot(vector,[1,6,15,20,15,6,1])/64+.5)
            self.assertEqual(output[0], expected)
            self.assertEqual(self.run_ir(self.profiles['fir7'], vector, exact=True)[0], expected)

    def test_fft_complex_coefficients_order_sign_and_reconstruction(self):
        vectors = np.vstack([np.full(8,128), np.zeros(8), np.full(8,255), np.eye(8)*255,
                             np.random.default_rng(2).integers(0,256,(128,8))]).astype(int)
        for vector in vectors:
            source = (ctypes.c_int*8)(*vector)
            real, imag = (ctypes.c_int*8)(), (ctypes.c_int*8)()
            self.native.fft8_forward(source, real, imag)
            coefficient = np.asarray(real)+1j*np.asarray(imag)
            np.testing.assert_array_equal(
                self.run_ir(self.fft_core, vector, exact=True),
                np.asarray(list(zip(real,imag))).ravel())
            reference = np.fft.fft(vector-128)
            self.assertLessEqual(float(np.max(np.abs(coefficient.real-reference.real))), .51)
            self.assertLessEqual(float(np.max(np.abs(coefficient.imag-reference.imag))), .51)
            output = (ctypes.c_double*8)()
            self.native.fft8_kernel(source, output)
            expected = np.clip(np.fft.ifft(coefficient).real+128,0,255)
            np.testing.assert_allclose(output, expected, atol=2e-12, rtol=0)
            np.testing.assert_allclose(self.run_ir(self.profiles['fft8'], vector, exact=True), output,
                                       atol=2e-12, rtol=0)
            np.testing.assert_array_equal(np.rint(output).astype(int), vector)

    def test_original_and_changed_certificates_keep_the_disturbance_floor(self):
        costs = json.loads((ROOT/'configs/nangate45_unit_costs.json').read_text())
        for name, profile in self.profiles.items():
            self.assertIn(name, APPS)
            original = self.plans[name]
            self.assertLessEqual(original['global_mse_bound'], unit_policy.FRAME_MSE_LIMIT)
            change = next_error_grade(profile, unit_bounds())
            changed = unit_policy.with_units(profile, [dict(node=change['node'],unit=change['unit'])])
            plan = unit_policy.plan(changed, unit_bounds(), costs, 320, BOX,
                                   minimum_roi_flip_mse=original['estimated_roi_flip_mse'])
            self.assertLessEqual(plan['global_mse_bound'], unit_policy.FRAME_MSE_LIMIT)
            self.assertGreaterEqual(plan['estimated_roi_flip_mse']+1e-9,
                                    original['estimated_roi_flip_mse'])
        self.assertEqual(unit_policy.frame_weights(self.profiles['fft8'],320,320,BOX)[:3],
                         (354,12446,8))

    def test_fft_source_mapping_rejects_an_arithmetic_mismatch(self):
        profile, plan = self.profiles['fft8'], self.plans['fft8']
        core = core_profile(ROOT, profile['baseline'])
        selected_site(profile, core, plan)
        changed = copy.deepcopy(profile)
        operation = next(op for op in changed['ir']['operations'] if 'unit_node' in op)
        operation['args'][0] = 0
        with self.assertRaisesRegex(ValueError, 'arithmetic differs'):
            selected_site(changed, core, plan)

    @unittest.skipUnless(shutil.which('iverilog') and shutil.which('vvp'), 'Icarus Verilog optional')
    def test_rtl_outputs_roi_stalls_frame_end_and_restart(self):
        for name in ('fir7','fft8'):
            with self.subTest(application=name):
                profile, plan = self.profiles[name], self.plans[name]
                vector = [3,99,104,222,17,64,131,254][:len(profile['ir']['inputs'])]
                if name == 'fir7':
                    rtl = emit_area_stencil(profile,plan,name,'processed',BOX)
                    core, mapped = profile, plan
                    output, width, step = 'pixel', 8, 1
                else:
                    rtl = emit_fft8(ROOT,profile,plan,'processed',BOX)
                    core = core_profile(ROOT,profile['baseline'])
                    mapped = plan | {'node': selected_site(profile,core,plan)}
                    output, width, step = 'coefficients', 512, 8
                def packed(values,bits):
                    return sum((int(value)&((1<<bits)-1)) << (bits*i) for i,value in enumerate(values))
                plain = packed(self.run_ir(core,vector,mapped),8 if name=='fir7' else 32)
                flipped = packed(self.run_ir(core,vector,mapped,flip=True),8 if name=='fir7' else 32)
                self.assertNotEqual(plain,flipped)
                sample = packed(vector,8)
                columns, rows = 320//step, 320
                left, right = (BOX[0]+step-1)//step, BOX[2]//step
                bench = f'''
module tb;
reg clk=0; always #5 clk=~clk;
reg rst_n=0, frame_start=0, in_valid=0;
wire in_ready; wire [{width-1}:0] result;
{name}_processed dut(.clk(clk),.rst_n(rst_n),.frame_start(frame_start),
 .in_valid(in_valid),.in_ready(in_ready),.samples({8*len(vector)}'h{sample:x}),.{output}(result));
integer i, cycle, row, column, pass;
reg [{width-1}:0] expected;
initial begin
 repeat(2) @(negedge clk); rst_n=1;
 for(pass=0;pass<2;pass=pass+1) begin
  frame_start=1; in_valid=0; @(negedge clk); frame_start=0;
  i=0; cycle=0;
  while(i<{columns*rows}) begin
   in_valid=(cycle%5!=0); #1;
   row=i/{columns}; column=i%{columns};
   expected=(in_valid && column>={left} && column<{right} && row>={BOX[1]} && row<{BOX[3]})
      ? {width}'h{flipped:x} : {width}'h{plain:x};
   if(in_ready!==1'b1 || result!==expected) $fatal(1,"ROI/data mismatch at %0d",i);
   if(in_valid) i=i+1;
   cycle=cycle+1; @(negedge clk);
  end
  in_valid=1; #1;
  if(in_ready!==1'b0 || result!=={width}'h{plain:x}) $fatal(1,"Frame did not stop");
 end
 $display("PASS"); $finish;
end
endmodule
'''
                source = self.directory/(name+'.sv')
                source.write_text(generate_units(ROOT)+area_position_rtl()+area_rect_position_rtl()+rtl+bench)
                executable = self.directory/(name+'.out')
                subprocess.run(['iverilog','-g2012','-s','tb','-o',str(executable),str(source)],
                               check=True,capture_output=True,text=True)
                result = subprocess.run(['vvp',str(executable)],check=True,capture_output=True,text=True,timeout=60)
                self.assertIn('PASS',result.stdout)


if __name__ == '__main__':
    unittest.main()
