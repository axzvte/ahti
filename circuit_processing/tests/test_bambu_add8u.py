"""Byte-domain IP checks and the complete DC handoff, without measuring area.

The Tcl recorder below only tests source loading and CSV arithmetic. Its dummy
reports must never be used as synthesis measurements.
"""
import csv
import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from test_dc_sources import HARNESS

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("bambu_add8u", ROOT / "hls/bambu/run_add8u.py")
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


@unittest.skipUnless(shutil.which("cc"), "C compiler required")
class Add8uNativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.directory = Path(cls.temp.name)
        cls.meta = runner.library()
        cls.values = runner.common.make_vectors(4096, 20261209)
        cls.results = {
            u: runner.native(cls.directory / u, u, cls.values, cls.meta["units"][u], "cc")
            for u in runner.UNITS
        }

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_unsigned_domain_cannot_wrap_negative_or_wider_operands(self):
        for a, b in ((-1, 0), (0, -1), (256, 0), (0, 256), (1.5, 0)):
            with self.subTest(a=a, b=b):
                with self.assertRaisesRegex(ValueError, "no truncation"):
                    runner.checked_operands(a, b)
        self.assertEqual(runner.checked_operands(255, 255), (255, 255))

    def test_all_units_are_exhaustively_audited_and_fir7_matches_canonical_c(self):
        for unit, wce in zip(runner.UNITS, (0, 1, 3, 7, 15, 16)):
            with self.subTest(unit=unit):
                audit, pairs, expected = self.results[unit]
                self.assertEqual(audit["pairs"], 65536)
                self.assertEqual(audit["wce"], wce)
                self.assertEqual(audit["windows"], 4487)
                self.assertEqual(len(expected), 4487)
                self.assertTrue(all(0 <= n <= 511 for n in pairs))
                self.assertGreater(max(pairs), 255)  # Preserve the ninth carry bit.
        audit, pairs, _ = self.results[runner.REFERENCE]
        self.assertEqual(pairs, [a+b for a in range(256) for b in range(256)])
        self.assertEqual(audit["fir7_max_absolute_error"], 0)
        self.assertEqual(audit["mae"], 0)

    def test_pinned_upstream_c_and_rtl_hashes_are_checked(self):
        temporary = self.directory / "changed_library"
        shutil.copytree(runner.LIBRARY, temporary)
        with (temporary / "add8u_6PT.v").open("ab") as stream:
            stream.write(b"// changed\n")
        with patch.object(runner, "LIBRARY", temporary):
            with self.assertRaisesRegex(ValueError, "Changed upstream"):
                runner.library()

    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "Icarus required")
    def test_official_rtl_matches_c_for_every_pair_for_every_unit(self):
        for unit in runner.UNITS:
            with self.subTest(unit=unit):
                runner.simulate_unit(self.directory / (unit + "_rtl"), unit,
                                     self.results[unit][1], runner.LIBRARY / (unit + ".v"))


class Add8uDcTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name) / "run with spaces"
        self.directory.mkdir()
        self.meta = runner.library()
        self.manifest = {"schema": 1, "status": "verified", "experiment": "fir7_add8u",
                         "reference": runner.REFERENCE, "units": list(runner.UNITS),
                         "clock_period_ns": 10, "variants": {}}
        for unit in runner.UNITS:
            target = self.directory / unit
            target.mkdir()
            _, sources = runner.make_ip(target / "ip", unit, 2.0)
            top = target / (f"fir7_{unit}.v")
            top.write_text(f"module fir7_{unit}(); endmodule\n")
            sources.append(top)
            self.manifest["variants"][unit] = {
                "exhaustive_ip_rtl_passed": True, "simulation": {"passed": True},
                "native_audit": {"wce": self.meta["units"][unit]["wce"], "mae": 0},
                "rtl": {str(p.relative_to(self.directory)): runner.common.sha256(p) for p in sources}}
        runner.common.write_json(self.directory / "manifest.json", self.manifest)

    def test_all_units_use_the_same_external_c_abi_with_a_nine_bit_result(self):
        for unit in runner.UNITS:
            xml = self.directory / unit / "ip/ip.xml"
            cells = ET.parse(xml).findall("./library/cell")
            self.assertEqual(len(cells), 3)
            for index, cell in enumerate(cells):
                self.assertEqual(cell.findtext("name"), f"ahti_add8u_{index}")
                ports = {p.attrib["id"]: p.find("structural_type_descriptor").attrib
                         for p in cell.findall("./circuit/module_o/port_o")}
                self.assertEqual(ports["a"], {"type": "UINT", "size": "32"})
                self.assertEqual(ports["return_port"], {"type": "INT", "size": "32"})
                text = (xml.parent / f"ahti_add8u_{index}.v").read_text()
                self.assertIn(f"{unit} core", text)
                self.assertIn("{23'b0,result}", text)

    def test_rejects_changed_or_missing_external_rtl_before_any_dc_launch(self):
        source = self.directory / "add8u_6R6/ip/add8u_6R6.v"
        args = SimpleNamespace(output=self.directory, dc_bin="unused", dc_lib="unused")
        for action in ("change", "remove"):
            with self.subTest(action=action):
                if action == "change":
                    source.write_text("changed\n")
                else:
                    source.unlink()
                with patch.object(runner.common, "execute") as execute:
                    with self.assertRaisesRegex(ValueError, "Missing or modified RTL"):
                        runner.dc(args)
                    execute.assert_not_called()

    def test_c_only_results_cannot_be_synthesized(self):
        self.manifest["status"] = "c_checked"
        runner.common.write_json(self.directory / "manifest.json", self.manifest)
        with self.assertRaisesRegex(ValueError, "verified"):
            runner.dc(SimpleNamespace(output=self.directory))

    @unittest.skipUnless(shutil.which("tclsh"), "Tcl required")
    def test_real_tcl_loads_all_dependencies_and_csv_uses_external_exact_reference(self):
        # Deliberately different dummy values exercise delta/reference selection.
        recorder = HARNESS.replace('puts $f "Total cell area: 1.0"',
            'set area [expr {$::env(DC_VARIANT) eq "add8u_1HG" ? 100.0 : 80.0}]\n'
            '    puts $f "Total cell area: $area"')
        harness = self.directory / "recorder.tcl"
        harness.write_text(recorder)
        shared = self.directory / "common_launcher"
        shared.write_text('#!/usr/bin/env bash\n'
            '[[ ${0##*/} == dc_shell ]] || exit 1\nexec ' +
            shlex.quote(shutil.which("tclsh")) + " " + shlex.quote(str(harness)) + ' "$@"\n')
        launcher = self.directory / "dc_shell"
        launcher.symlink_to(shared.name)
        library = self.directory / "stub.db"
        library.write_text("TEST RECORDER ONLY; NO TECHNOLOGY LIBRARY")
        log = self.directory / "analyzed.txt"
        args = SimpleNamespace(output=self.directory, dc_bin=str(launcher), dc_lib=str(library))
        with patch.dict(os.environ, {"DC_TEST_ANALYZE_LOG": str(log)}):
            runner.dc(args)
        lines = log.read_text().splitlines()
        for unit in runner.UNITS:
            self.assertIn(f"TARGET fir7 {unit}", lines)
            for relative in self.manifest["variants"][unit]["rtl"]:
                self.assertIn(str(self.directory / relative), lines)
        with (self.directory / "dc/area_summary.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 6)
        self.assertEqual(float(rows[0]["delta"]), 0)
        self.assertEqual(float(rows[-1]["delta"]), -20)
        self.assertEqual(float(rows[-1]["delta_percent"]), -20)
        self.assertEqual(float(rows[-1]["external_exact_area"]), 100)


if __name__ == "__main__":
    unittest.main()
