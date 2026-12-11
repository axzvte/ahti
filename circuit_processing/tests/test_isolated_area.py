"""Partition equivalence and DC orchestration; Tcl stub numbers are NOT area estimates."""
import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('isolated_area', ROOT/'experiments/isolated_area/run.py')
area = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(area)
from circuit_sources import load_profile


# Every command below is a recorder. Its cells, slack and area are TEST FIXTURES.
HARNESS = r'''
proc record {text} {set f [open $::env(DC_TEST_LOG) a]; puts $f "$::env(DC_TOP) $text"; close $f}
proc define_design_lib {args} {}
proc set_app_var {args} {}
proc read_ddc {file} {if {![file exists $file]} {error "Dependency not mapped"}; record "read_ddc $file"}
proc analyze {args} {foreach p [lindex $args end] {if {![file exists $p]} {error "Source missing"}}; record analyze}
proc elaborate {top} {
    set ::leaves {}; array unset ::refs; array unset ::areas
    if {[string match added_bit* $top]} {
        set ::leaves {xor_leaf}; set ::refs(xor_leaf) TEST_XOR; set ::areas(xor_leaf) 1.0
    } elseif {[string match added_control* $top]} {
        set ::leaves {flag_leaf}; set ::refs(flag_leaf) TEST_FF; set ::areas(flag_leaf) 2.0
    } else {
        set ::leaves {core_leaf}; set ::refs(core_leaf) TEST_CORE; set ::areas(core_leaf) 100.0
        if {[string match *normal_final $top]} {set ::areas(core_leaf) 90.0}
        if {[string match *partition* $top]} {
            set ::areas(core_leaf) 97.0
            if {[string match *final $top]} {set ::areas(core_leaf) 77.0}
            set ::refs(added_control) [lindex [split $::env(DC_PROTECT) "\n"] 1]
            set ::refs(arithmetic/added_flip) added_bit_flip
            set ::refs(added_control/flag_leaf) TEST_FF; set ::areas(added_control/flag_leaf) 2.0
            set ::refs(arithmetic/added_flip/xor_leaf) TEST_XOR; set ::areas(arithmetic/added_flip/xor_leaf) 1.0
            lappend ::leaves added_control/flag_leaf arithmetic/added_flip/xor_leaf
        }
    }
    record elaborate
}
proc current_design {args} {}
proc link {} {return 1}
proc check_design {} {return 1}
proc get_cells {args} {
    set filter [lindex $args end]
    if {[string match {*is_hierarchical == false*} $filter]} {return $::leaves}
    if {[string match {*is_hierarchical == true*} $filter]} {return {}}
    if {[string match {*ref_name ==*} $filter]} {
        set ref [lindex $filter end]; set cells {}
        foreach c {added_control arithmetic/added_flip} {
            if {[info exists ::refs($c)] && $::refs($c) eq $ref} {lappend cells $c}
        }
        return $cells
    }
    error "Unimplemented TEST filter: $filter"
}
proc get_object_name {c} {return $c}
proc get_attribute {c name} {
    if {[string match TEST_LIB/* $c] && $name eq "area"} {
        set cell [string range $c 9 end]
        return $::areas($cell)
    }
    if {$name eq "ref_name"} {return $::refs($c)}
    if {$name eq "area"} {record "instance_area $c"; return ""}
    if {$name eq "slack"} {return 1.0}
    error "Unimplemented TEST attribute"
}
proc get_lib_cells {args} {
    if {[lindex $args end-1] ne "-of_objects"} {error "TEST expects linked library-cell lookup"}
    return "TEST_LIB/[lindex $args end]"
}
proc foreach_in_collection {var collection body} {
    upvar 1 $var item
    foreach item $collection {uplevel 1 $body}
}
proc sizeof_collection {c} {return [llength $c]}
proc set_dont_touch {args} {record "protect [lindex $args 0]"}
proc ungroup {args} {record flatten}
proc get_ports {args} {return {}}
proc create_clock {args} {record clock}
proc all_inputs {} {return {input}}
proc all_outputs {} {return {output}}
proc remove_from_collection {a b} {return $a}
proc set_input_delay {args} {record input_delay}
proc set_output_delay {args} {record output_delay}
proc set_drive {args} {record "drive [lindex $args 0]"}
proc set_load {args} {record "load [lindex $args 0]"}
proc compile {} {
    record compile
    if {[info exists ::env(DC_TEST_MUTATE)] && [info exists ::areas(added_control/flag_leaf)]} {
        set ::areas(added_control/flag_leaf) 3.0
    }
}
proc report_area {args} {
    set total 0.0; foreach c $::leaves {set total [expr {$total + $::areas($c)}]}
    set f [open [lindex $args end] w]; puts $f "Total cell area: $total"; close $f
}
proc report_timing {args} {set f [open [lindex $args end] w]; puts $f "TEST STUB"; close $f}
proc report_constraint {args} {report_timing {*}$args}
proc report_units {args} {report_timing {*}$args}
proc get_timing_paths {args} {return {test_path}}
proc write {args} {
    record "write [lindex $args 1]"
    set f [open [lindex $args end] w]; puts $f "TEST STUB"; close $f
}
set index [lsearch -exact $argv -f]
source [lindex $argv [expr {$index+1}]]
'''


class IsolatedAreaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)/'paths with spaces'
        cls.root.mkdir()
        profiles = {app:load_profile(ROOT/f'configs/circuits/{app}.json') for app in area.APPS}
        plans = {}
        for app, profile in profiles.items():
            selected = next(op for op in profile['ir']['operations'] if 'unit_node' in op)
            plans[app] = dict(mode='ir_internal', node=selected['id'], unit_node=selected['unit_node'],
                bit=8, exact_nodes=[selected['unit_node']], unit_replacements=[])
        cls.frozen = cls.root/'frozen.json'
        cls.frozen.write_text(json.dumps(dict(bbox_half_open=area.BOX, input_circuits=profiles,
            circuits=plans, baseline_family='TEST FIXTURE')))
        cls.output = cls.root/'output'
        # Only certificate validation is bypassed for this hand-built test config.
        # C parsing, real RTL generation, extraction and simulation are unchanged.
        with patch.object(area.pipeline, 'check_frozen'), patch('generate_rtl.check_frozen'):
            area.generate(cls.output, cls.frozen)
        cls.manifest = area.pipeline.read_json(cls.output/'manifest.json')

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_only_new_blocks_are_preserved_and_all_variants_share_them(self):
        jobs = self.manifest['jobs']
        self.assertEqual(len(jobs), 31)
        self.assertEqual(len([j for j in jobs if j['protected']]), 10)
        for j in jobs:
            if '_locked_' in j['key']:
                self.assertEqual(j['protected'], j['deps'])
                self.assertEqual(len(j['deps']), 2)
                self.assertNotIn(j['top']+'_core', j['protected'])

    def test_dct_capture_is_counted_once_without_copying_existing_scheduler(self):
        bundle = self.output/'rtl_320'
        ctrl = (bundle/'rtl/added/dct_shared.sv').read_text()
        top = (bundle/'rtl/partition/dct_shared_final.sv').read_text()
        self.assertIn('reg block_inside;', ctrl)
        self.assertNotIn('reg busy', ctrl)
        self.assertNotIn('reg [3:0] phase', ctrl)
        self.assertNotIn('block_inside', top)
        self.assertIn('reg busy;reg [3:0] phase;', top)
        self.assertEqual(top.count('added_bit_flip added_flip('), 1)

    def test_changed_partition_contract_fails_closed(self):
        with self.assertRaisesRegex(ValueError, 'partition contract changed'):
            area.partition('fir16', 'unknown RTL', {}, 'changed_module')

    def test_rtl_tampering_is_rejected(self):
        path = self.output/'rtl_320/rtl/added/bit_flip.sv'
        old = path.read_bytes()
        try:
            path.write_bytes(old+b'// changed\n')
            with patch.object(area.pipeline, 'check_frozen'), self.assertRaisesRegex(ValueError, 'RTL changed'):
                area.load(self.output)
        finally:
            path.write_bytes(old)

    @unittest.skipUnless(shutil.which('iverilog') and shutil.which('vvp'), 'Icarus required')
    def test_real_fir_and_dct_full_frame_outputs_and_protocol(self):
        # The CLI validation also exercises FFT/matmul/conv with the actual freeze.
        # Keep the automatic regression focused on pixel and scheduled-block modes.
        reduced = dict(self.manifest, applications={a:self.manifest['applications'][a] for a in ('fir16','dct_shared')})
        with patch.object(area, 'load', return_value=(self.output, reduced)):
            receipt = area.verify(self.output)
        self.assertEqual(len(receipt['applications']), 4)
        self.assertTrue(all(r['status'] == 'passed' for r in receipt['applications'].values()))

    def stub(self):
        harness = self.root/'dc_harness.tcl'
        harness.write_text(HARNESS)
        launcher = self.root/'dc.sh'
        launcher.write_text('#!/bin/bash\nexec '+shlex.quote(shutil.which('tclsh'))+' '+
                            shlex.quote(str(harness))+' "$@"\n')
        library = self.root/'stub.db'
        library.write_text('TEST STUB, not a technology library')
        receipt = self.output/'verification/verification.json'
        receipt.parent.mkdir(exist_ok=True)
        area.save(receipt, dict(status='passed', scope='TEST STUB for orchestration only',
            manifest_sha256=area.digest(self.output/'manifest.json'),
            applications={f'{app}_{mode}':dict(status='passed') for app in area.APPS for mode in ('flip','final')}))
        return dict(DC_LIB=str(library), DC_SHELL=str(launcher), DC_TEST_LOG=str(self.root/'dc_trace.txt'))

    @unittest.skipUnless(shutil.which('tclsh'), 'Tcl recorder required')
    def test_bottom_up_order_preservation_inventory_and_negative_net_delta(self):
        with patch.dict(os.environ, self.stub()), patch.object(area, 'verify'), patch.object(area.pipeline, 'check_frozen'):
            area.dc(self.output)
        pointer = area.pipeline.read_json(self.output/'dc_latest.json')
        run = Path(pointer['directory'])
        result = area.pipeline.read_json(run/'report.json')
        self.assertTrue(all(r['added_blocks_area'] == 3 for r in result['applications']))
        self.assertTrue(all(r['locked_net_change'] < 0 for r in result['applications']))
        for r in result['applications']:
            self.assertAlmostEqual(r['locked_net_change'],
                r['added_blocks_area']+r['flip_context_change']+r['replacement_net_change'])
        lines = (self.root/'dc_trace.txt').read_text().splitlines()
        selected = [s.split(' ',1)[1] for s in lines if s.startswith('fir16_partition_final ')]
        self.assertLess(next(i for i,s in enumerate(selected) if s.startswith('read_ddc')), selected.index('analyze'))
        self.assertLess(next(i for i,s in enumerate(selected) if s.startswith('protect')), selected.index('compile'))
        self.assertIn('drive 0.0', selected)
        self.assertIn('load 0.0', selected)
        self.assertIn('library_sha256', result['metadata'])
        self.assertFalse(any(' instance_area ' in line for line in lines))

    @unittest.skipUnless(shutil.which('tclsh'), 'Tcl recorder required')
    def test_silent_change_to_protected_cells_is_rejected(self):
        with patch.dict(os.environ, self.stub() | dict(DC_TEST_MUTATE='1')), \
             patch.object(area, 'verify'), patch.object(area.pipeline, 'check_frozen'):
            with self.assertRaisesRegex(ValueError, 'Protected|protected'):
                area.dc(self.output)

    def test_missing_instance_area_stays_unknown_and_bad_values_name_the_row(self):
        path = self.root/'blank_area.tsv'
        path.write_text('name\treference\tarea\nu1\tTEST_XOR\t\n')
        self.assertEqual(area.cell_table(path), [('u1','TEST_XOR',None)])
        self.assertTrue(area.same_cells(area.cell_table(path), [('u1','TEST_XOR',1.0)]))
        self.assertFalse(area.same_cells(area.cell_table(path), [('u1','DIFFERENT_REFERENCE',1.0)]))
        for value in ('garbage','nan','0','-1'):
            path.write_text('name\treference\tarea\nu1\tTEST_XOR\t'+value+'\n')
            with self.assertRaisesRegex(ValueError, r'blank_area.tsv:2'):
                area.cell_table(path)
        path.write_text('name\treference\tarea\nu1\tTEST_XOR\n')
        with self.assertRaisesRegex(ValueError, 'Malformed inventory row'):
            area.cell_table(path)

    def test_reporting_update_does_not_bypass_other_hardware_guards(self):
        path = self.output/'manifest.json'
        original = path.read_bytes()
        manifest = area.pipeline.read_json(path)
        key = next(k for k in manifest['implementation_sha256'] if k.startswith('hardware/scripts/'))
        manifest['implementation_sha256'][key] = '0'*64
        try:
            area.save(path, manifest)
            with patch.object(area.pipeline, 'check_frozen'), self.assertRaisesRegex(ValueError, 'implementation changed'):
                area.load(self.output, report_only=True)
        finally:
            path.write_bytes(original)

    def test_latest_recovery_selects_manifest_timestamp_and_calls_no_synthesis(self):
        root = self.root/'latest_selector'
        for name, stamp in (('old',100), ('new',200)):
            path = root/'results'/f'isolated_area_{name}'
            path.mkdir(parents=True)
            (path/'manifest.json').write_text('{}')
            os.utime(path/'manifest.json', ns=(stamp,stamp))
        with patch.object(area, 'ROOT', root), patch.object(area, 'recover') as recover, \
             patch.object(area, 'dc', side_effect=AssertionError('must not synthesize')), \
             patch.object(sys, 'argv', ['run.py','recover','--latest']):
            area.main()
        recover.assert_called_once_with(root/'results/isolated_area_new', None)

    @unittest.skipUnless(shutil.which('tclsh'), 'Tcl recorder required')
    def test_recover_legacy_blank_areas_without_dc_or_touching_originals(self):
        with patch.dict(os.environ, self.stub()), patch.object(area, 'verify'), patch.object(area.pipeline, 'check_frozen'):
            area.dc(self.output)
        original = Path(area.pipeline.read_json(self.output/'dc_latest.json')['directory'])
        case = self.root/'legacy_failed_output'
        case.mkdir()
        shutil.copytree(self.output/'rtl_320', case/'rtl_320')
        shutil.copy2(self.output/'frozen.json', case/'frozen.json')
        manifest = dict(self.manifest)
        manifest['implementation_sha256'] = dict(manifest['implementation_sha256'])
        manifest['implementation_sha256'][str(Path(area.__file__).relative_to(ROOT))] = '0'*64
        area.save(case/'manifest.json', manifest)
        failed = case/'dc/run_20261211_120000'
        shutil.copytree(original, failed)
        area.save(failed/'manifest.json', manifest)
        receipt = area.pipeline.read_json(failed/'verification.json')
        receipt['manifest_sha256'] = area.digest(case/'manifest.json')
        area.save(failed/'verification.json', receipt)
        (failed/'checksums.json').unlink()
        for j in manifest['jobs']:
            for name in ('cells.tsv','protected_before.tsv','protected_after.tsv'):
                path = failed/j['key']/name
                with path.open() as stream:
                    lines = [line.rstrip('\n').split('\t') for line in stream]
                for row in lines[1:]:
                    row[-1] = ''
                path.write_text('\n'.join('\t'.join(row) for row in lines)+'\n')
        old_hashes = {str(p.relative_to(failed)):area.digest(p) for p in failed.rglob('*') if p.is_file()}
        with patch.object(area.pipeline, 'check_frozen'), \
             patch.object(area.subprocess, 'run', side_effect=AssertionError('recovery must not invoke DC or RTL')):
            result = area.recover(case)
        self.assertEqual(old_hashes,
            {str(p.relative_to(failed)):area.digest(p) for p in failed.rglob('*') if p.is_file()})
        report = area.pipeline.read_json(result/'report.json')
        self.assertTrue(all(r['added_blocks_area'] == 3 for r in report['applications']))
        self.assertTrue(all(r['area_sum_check'] == 'unavailable' and r['missing_instance_area'] > 0
                            for r in report['inventory_checks'].values()))
        self.assertIn('report_recovery', report['metadata'])
        self.assertFalse((result/'added_bit_flip/mapped.ddc').exists())
        # Repeated reporting must not put checksums.json inside its own hash list.
        with patch.object(area.pipeline, 'check_frozen'):
            area.finish(case, result, report_only=True)
        checksums = area.pipeline.read_json(result/'checksums.json')
        self.assertNotIn('checksums.json', checksums)
        self.assertTrue(all(area.digest(result/name) == value for name,value in checksums.items()))
        # Missing instance area cannot hide a genuine reference change.
        path = failed/'fir16_locked_final/protected_after.tsv'
        path.write_text(path.read_text().replace('TEST_FF', 'DIFFERENT_FF'))
        with patch.object(area.pipeline, 'check_frozen'), self.assertRaisesRegex(ValueError, 'protected block changed'):
            area.recover(case, failed)


if __name__ == '__main__':
    unittest.main()
