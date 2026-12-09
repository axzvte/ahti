"""Exercise the real Bash/Tcl loader with a recording DC command stub.

The stub produces dummy reports only inside TemporaryDirectory; it does not
estimate area or stand in for technology-library Design Compiler synthesis.
"""
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TCLSH = shutil.which('tclsh')
APPLICATIONS = ('gaussian7','sobel7','dct_shared','dwt97_shared','fir7','fft8','fir16','conv3','matmul2')

HARNESS = r'''
proc define_design_lib {args} {}
proc set_app_var {args} {}
proc analyze {args} {
    set files [lindex $args end]
    set log [open $::env(DC_TEST_ANALYZE_LOG) a]
    puts $log "TARGET $::env(DC_APP) $::env(DC_VARIANT)"
    foreach file $files {
        if {![file isfile $file]} {error "Missing analyzed source: $file"}
        puts $log $file
    }
    puts $log END
    close $log
    return 1
}
proc elaborate {args} {}
proc current_design {args} {}
proc link {} {return 1}
proc check_design {} {return 1}
proc get_ports {args} {return {}}
proc sizeof_collection {args} {return 0}
proc create_clock {args} {}
proc all_inputs {} {return {}}
proc all_outputs {} {return {}}
proc set_input_delay {args} {}
proc set_output_delay {args} {}
proc compile {} {}
proc report_area {args} {
    set f [open [lindex $args end] w]
    puts $f "Total cell area: 1.0"
    close $f
}
proc report_timing {args} {
    set f [open [lindex $args end] w]; puts $f "TEST STUB"; close $f
}
proc report_constraint {args} {
    set f [open [lindex $args end] w]; puts $f "TEST STUB"; close $f
}
proc write {args} {
    set f [open [lindex $args end] w]; puts $f "// TEST STUB"; close $f
}
set flag [lsearch -exact $argv -f]
if {$flag < 0} {error "Expected -f script"}
source [lindex $argv [expr {$flag+1}]]
'''


@unittest.skipUnless(TCLSH, 'tclsh required to exercise the DC Tcl entry point')
class DcSourceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name)/'project with spaces'
        scripts = self.project/'circuit_processing/hardware/scripts'
        scripts.mkdir(parents=True)
        for name in ('run_dc_core_area.sh','synth_core_area.tcl','summarize_area.py'):
            shutil.copy2(ROOT/'hardware/scripts'/name,scripts/name)
        self.runner = scripts/'run_dc_core_area.sh'
        harness = self.project/'dc_harness.tcl'
        harness.write_text(HARNESS)
        launcher = self.project/'dc_stub.sh'
        launcher.write_text('#!/usr/bin/env bash\nexec '+shlex.quote(TCLSH)+' '+
                            shlex.quote(str(harness))+' "$@"\n')
        library = self.project/'test.db'
        library.write_text('TEST STUB: no technology library')
        self.bundle = self.project/'rtl bundle'
        self.bundle.mkdir()
        files = {
            'rtl/common/evoapprox_units.sv': 'module common_unit(); endmodule\n',
            'rtl/common/roi_position.sv': 'module roi_position(); endmodule\n',
            'rtl/common/roi_rect_position.sv': 'module roi_rect_position(); endmodule\n',
        }
        targets = []
        for app in APPLICATIONS:
            for variant in ('baseline','flip_only','processed'):
                top = f'{app}_{variant}'
                relative = f'rtl/{app}/{variant}.sv'
                dependencies = ['rtl/common/evoapprox_units.sv']
                instances = 'common_unit arithmetic();'
                if variant != 'baseline':
                    position = 'roi_rect_position' if app == 'fft8' else 'roi_position'
                    dependencies.append(f'rtl/common/{position}.sv')
                    instances += f'{position} position();'
                files[relative] = f'module {top}(); {instances} endmodule\n'
                targets.append(dict(application=app,version=variant,top=top,sources=dependencies+[relative]))
        self.manifest = dict(schema=1,targets=targets,sha256={})
        for relative,content in files.items():
            path = self.bundle/relative
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(content)
            self.manifest['sha256'][relative] = hashlib.sha256(content.encode()).hexdigest()
        (self.bundle/'manifest.json').write_text(json.dumps(self.manifest))
        self.log = self.project/'analyzed.txt'
        self.env = dict(os.environ,DC_SHELL=str(launcher),DC_LIB=str(library),
                        DC_AREA_BUNDLE=str(self.bundle),DC_TEST_ANALYZE_LOG=str(self.log))

    def run_loader(self, application='all'):
        return subprocess.run(['bash',str(self.runner),application],env=self.env,
                              capture_output=True,text=True,timeout=30)

    def records(self):
        result = {}
        for line in self.log.read_text().splitlines():
            if line.startswith('TARGET '):
                _,app,variant = line.split()
                current = result[app,variant] = []
            elif line != 'END':
                current.append(line)
        return result

    def test_real_bash_and_tcl_load_the_manifest_for_all_nine_apps(self):
        process = self.run_loader()
        self.assertEqual(process.returncode,0,process.stdout+process.stderr)
        actual = self.records()
        self.assertEqual(len(actual),27)
        for target in self.manifest['targets']:
            expected = [str(self.bundle/path) for path in target['sources']]
            self.assertEqual(actual[target['application'],target['version']],expected)

    def test_changed_dependency_is_rejected_before_any_dc_launch(self):
        (self.bundle/'rtl/common/roi_rect_position.sv').write_text('changed')
        process = self.run_loader()
        self.assertNotEqual(process.returncode,0)
        self.assertIn('Generated RTL changed',process.stderr)
        self.assertFalse(self.log.exists())

    def test_application_filter_loads_only_its_own_dependencies(self):
        process = self.run_loader('fir7')
        self.assertEqual(process.returncode,0,process.stdout+process.stderr)
        actual = self.records()
        self.assertEqual(set(actual),{('fir7','baseline'),('fir7','flip_only'),('fir7','processed')})
        for key,paths in actual.items():
            self.assertFalse(any('roi_rect_position' in path for path in paths))

    def test_exact_target_and_explicit_output_record_the_same_library_and_period(self):
        relative = 'rtl/fir7/exact.sv'
        source = self.bundle/relative
        source.parent.mkdir(parents=True,exist_ok=True)
        source.write_text('module fir7_exact(); endmodule\n')
        self.manifest['targets'].append(dict(application='fir7',version='exact',top='fir7_exact',sources=[relative]))
        self.manifest['sha256'][relative] = hashlib.sha256(source.read_bytes()).hexdigest()
        (self.bundle/'manifest.json').write_text(json.dumps(self.manifest))
        output = self.project/'comparison dc'
        self.env.update(DC_AREA_OUTPUT=str(output),DC_PERIOD='12.5')
        result = self.run_loader('fir7')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        actual = self.records()
        self.assertEqual(set(actual),{('fir7',v) for v in ('exact','baseline','flip_only','processed')})
        self.assertEqual(actual['fir7','exact'],[str(source)])
        metadata = json.loads((output/'dc_metadata.json').read_text())
        self.assertEqual(metadata['clock_period_ns'],12.5)
        self.assertEqual(metadata['library_sha256'],hashlib.sha256(Path(self.env['DC_LIB']).read_bytes()).hexdigest())
        self.assertIn('exact_area',(output/'area_summary.csv').read_text())
        prior_log = self.log.read_bytes()
        second = self.run_loader('fir7')
        self.assertNotEqual(second.returncode,0)
        self.assertIn('Use a new DC_AREA_OUTPUT',second.stderr)
        self.assertEqual(self.log.read_bytes(),prior_log)


if __name__ == '__main__':
    unittest.main()
