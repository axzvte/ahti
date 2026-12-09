"""Check the isolated HLS port, real external IP, and verified DC handoff.

The DC stub only records Tcl inputs; its reports are not area measurements.
Set BAMBU_BIN explicitly to include the slower real C-to-RTL integration test.
"""
import csv
import ctypes
import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from test_dc_sources import HARNESS

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("bambu_runner", ROOT / "hls/bambu/run.py")
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


@unittest.skipUnless(shutil.which("cc"), "C compiler required")
class BambuReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.directory = Path(cls.temp.name)
        cls.values = runner.make_vectors(4096, 20261209)
        cls.outputs, cls.report = runner.native_check(cls.directory / "native", cls.values)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_hls_c_matches_the_original_exact_and_approximate_kernels(self):
        self.assertEqual(self.report["vectors_per_variant"], 4487)
        self.assertTrue(self.report["passed"])
        self.assertGreater(self.report["exact_vs_5te_different_outputs"], 0)
        # High bytes must stay unsigned through the external IP interface.
        self.assertEqual(self.outputs["exact"][128], 128)
        self.assertEqual(self.outputs["5te"][128], 131)
        self.assertEqual(self.outputs["exact"][255], 255)

    def test_range_contract_is_exhaustive_for_each_unmasked_ip_model(self):
        audit = self.report["ip_range_audit"]
        self.assertEqual(audit["pairs_per_site"], 65536)
        self.assertEqual(audit["call_sites"], [0, 1, 2])
        self.assertEqual((audit["output_min"], audit["output_max"]), (8, 502))
        self.assertEqual(audit["unsigned_bits"], 9)

    def test_invalid_ip_output_cannot_silently_be_truncated(self):
        for invalid in (-1, 512):
            with self.subTest(value=invalid):
                def broken(a, b):
                    return invalid
                lib = SimpleNamespace(ahti_add5te_0=broken)
                with self.assertRaisesRegex(ValueError, "9-bit IP range invalid"):
                    runner.audit_pixel_range(lib)

    def test_legacy_and_verified_callers_have_identical_results(self):
        outputs, report = runner.native_check(self.directory / "native_legacy", self.values,
                                              ip_range="legacy")
        self.assertEqual(outputs, self.outputs)
        self.assertEqual(report["ip_range_mode"], "legacy")

    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "Icarus required")
    def test_external_verilog_matches_vendor_c_for_all_byte_pairs(self):
        ip = self.directory / "ip"
        xml, sources = runner.make_ip(ip)
        definitions = ET.parse(xml).findall("./library/cell")
        self.assertEqual(len(definitions), 3)
        for cell in definitions:
            ports = {p.attrib["id"]: p.find("structural_type_descriptor").attrib
                     for p in cell.findall("./circuit/module_o/port_o")}
            self.assertEqual(ports["a"], {"type": "UINT", "size": "32"})
            self.assertEqual(ports["return_port"], {"type": "INT", "size": "32"})
        native = ctypes.CDLL(str(self.directory / "native/reference.so"))
        adder = native.ahti_add5te_0
        adder.argtypes = [ctypes.c_uint, ctypes.c_uint]
        adder.restype = ctypes.c_int
        expected = ip / "pairs.hex"
        expected.write_text("".join(f"{((adder(a,b) & 0xffffffff)<<16) | (a<<8) | b:012x}\n"
                                    for a in range(256) for b in range(256)))
        tb = ip / "tb.sv"
        tb.write_text('''module tb;
reg [47:0] pairs[0:65535];
reg [31:0] a,b;
wire signed [31:0] y0,y1,y2;
integer i;
ahti_add5te_0 u0(.clock(1'b0),.reset(1'b0),.start_port(1'b0),.a(a),.b(b),.return_port(y0));
ahti_add5te_1 u1(.clock(1'b0),.reset(1'b0),.start_port(1'b0),.a(a),.b(b),.return_port(y1));
ahti_add5te_2 u2(.clock(1'b0),.reset(1'b0),.start_port(1'b0),.a(a),.b(b),.return_port(y2));
initial begin
 $readmemh("pairs.hex",pairs);
 for(i=0;i<65536;i=i+1) begin
  a={24'b0,pairs[i][15:8]}; b={24'b0,pairs[i][7:0]}; #1;
  if(y0!==pairs[i][47:16] || y1!==y0 || y2!==y0) $fatal(1,"pair %0d",i);
 end
 $display("PASS 65536 byte pairs"); $finish;
end
endmodule
''')
        runner.execute([runner.tool("iverilog"), "-g2012", "-s", "tb", "-o", str(ip / "tb.vvp"),
                        *map(str, sources), str(tb)], ip, ip / "compile.log")
        result = runner.execute([runner.tool("vvp"), str(ip / "tb.vvp")], ip, ip / "sim.log")
        self.assertIn("PASS 65536 byte pairs", result)

    @unittest.skipUnless(os.environ.get("BAMBU_BIN") and shutil.which("iverilog") and shutil.which("vvp"),
                         "Set BAMBU_BIN and install Icarus to run real HLS integration")
    def test_real_bambu_generated_rtl_matches_c(self):
        args = SimpleNamespace(bambu=os.environ["BAMBU_BIN"], vectors=256, seed=42,
                               cc="cc", output=self.directory / "hls_run", clock_period=10.0,
                               ip_range="verified")
        self.assertEqual(runner.run(args), 0)
        manifest = json.loads((args.output / "manifest.json").read_text())
        self.assertEqual(manifest["status"], "verified")
        self.assertEqual(manifest["ip_range_mode"], "verified")
        for variant in runner.VARIANTS:
            self.assertTrue(manifest["variants"][variant]["simulation"]["passed"])
            self.assertTrue(runner.checked_rtl(args.output, manifest, variant))
            self.assertEqual(manifest["variants"][variant]["hls_structure"]["data_register_bits"], 0)
            self.assertEqual(manifest["variants"][variant]["hls_structure"]["states"], 1)


class BambuDcHandoffTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name) / "run with spaces"
        self.out.mkdir()
        self.manifest = {"schema": 1, "status": "verified", "clock_period_ns": 10,
                         "variants": {}}
        for variant in runner.VARIANTS:
            source = self.out / variant / "rtl/core.v"
            dependency = source.parent / "dependency.v"
            source.parent.mkdir(parents=True)
            source.write_text(f"module fir7_{variant}(); endmodule\n")
            dependency.write_text("module external_ip(); endmodule\n")
            self.manifest["variants"][variant] = {
                "simulation": {"passed": True},
                "rtl": {str(p.relative_to(self.out)): runner.sha256(p) for p in (source, dependency)}}
        runner.write_json(self.out / "manifest.json", self.manifest)

    def test_rejects_missing_dependency_and_unverified_run(self):
        manifest = json.loads(json.dumps(self.manifest))
        manifest["status"] = "unverified"
        with self.assertRaisesRegex(ValueError, "verified"):
            runner.checked_rtl(self.out, manifest, "exact")
        dependency = self.out / "5te/rtl/dependency.v"
        dependency.unlink()
        with self.assertRaisesRegex(ValueError, "Missing or modified RTL"):
            runner.checked_rtl(self.out, self.manifest, "5te")

    def test_rejects_modified_rtl_before_dc_launch(self):
        (self.out / "5te/rtl/core.v").write_text("changed")
        args = SimpleNamespace(output=self.out, dc_bin="irrelevant", dc_lib="irrelevant")
        with patch.object(runner, "execute") as execute:
            with self.assertRaisesRegex(ValueError, "Missing or modified RTL"):
                runner.dc(args)
            execute.assert_not_called()

    def test_installer_rejects_unsupported_path_without_downloading(self):
        destination = self.out / "tool install"
        process = subprocess.run(["bash", str(ROOT / "hls/bambu/install_bambu.sh"), str(destination)],
                                 capture_output=True, text=True, timeout=5)
        self.assertNotEqual(process.returncode, 0)
        self.assertIn("without whitespace", process.stderr)
        self.assertFalse(destination.exists())

    def test_failed_command_reports_log_tail_and_keeps_full_log(self):
        log = self.out / "failed.log"
        command = [runner.tool("bash"), "-c", 'printf "launcher rejected\\n"; exit 1']
        with self.assertRaisesRegex(RuntimeError, "launcher rejected"):
            runner.execute(command, self.out, log)
        self.assertEqual(log.read_text(), "launcher rejected\n")

    @unittest.skipUnless(shutil.which("tclsh"), "Tcl required for the DC loader test")
    def test_dc_entry_loads_complete_manifests_with_spaces(self):
        self.manifest["ip_range_mode"] = "verified"
        runner.write_json(self.out / "manifest.json", self.manifest)
        harness = self.out / "dc_harness.tcl"
        harness.write_text(HARNESS)
        launcher = self.out / "dc_stub.sh"
        launcher.write_text("#!/usr/bin/env bash\nexec " + shlex.quote(runner.tool("tclsh")) +
                            " " + shlex.quote(str(harness)) + ' "$@"\n')
        library = self.out / "stub.db"
        library.write_text("TEST ONLY, NOT A TECHNOLOGY LIBRARY")
        log = self.out / "analyzed.txt"
        args = SimpleNamespace(output=self.out, dc_bin=str(launcher), dc_lib=str(library))
        with patch.dict(os.environ, {"DC_TEST_ANALYZE_LOG": str(log)}):
            self.assertEqual(runner.dc(args), 0)
        actual = log.read_text().splitlines()
        for variant in runner.VARIANTS:
            self.assertIn(f"TARGET fir7 {variant}", actual)
            for relative in self.manifest["variants"][variant]["rtl"]:
                self.assertIn(str(self.out / relative), actual)
        self.assertTrue((self.out / "dc/area_summary.csv").is_file())
        with (self.out / "dc/area_summary.csv").open() as stream:
            self.assertEqual(next(csv.DictReader(stream))["ip_range_mode"], "verified")

    @unittest.skipUnless(shutil.which("tclsh"), "Tcl required for the DC launcher test")
    def test_dc_launcher_keeps_symlink_name_for_legacy_dispatch(self):
        # Synopsys installations can link dc_shell to a shared launcher whose
        # dispatch depends on the invocation name. Resolving that link breaks it.
        harness = self.out / "launcher_harness.tcl"
        harness.write_text(HARNESS)
        shared = self.out / "common_shell"
        shared.write_text(
            '#!/usr/bin/env bash\n'
            'if [[ ${0##*/} != dc_shell ]]; then\n'
            '  echo "Error: The script is not supported." >&2\n'
            '  exit 1\n'
            'fi\n'
            'exec ' + shlex.quote(runner.tool("tclsh")) + " " + shlex.quote(str(harness)) + ' "$@"\n')
        launcher = self.out / "dc_shell"
        launcher.symlink_to(shared.name)
        library = self.out / "launcher_test.db"
        library.write_text("TEST ONLY, NOT A TECHNOLOGY LIBRARY")
        log = self.out / "launcher_analyzed.txt"
        args = SimpleNamespace(output=self.out, dc_bin=str(launcher), dc_lib=str(library))
        with patch.dict(os.environ, {"DC_TEST_ANALYZE_LOG": str(log)}):
            self.assertEqual(runner.dc(args), 0)
        self.assertIn("TARGET fir7 exact", log.read_text())
        self.assertIn("TARGET fir7 5te", log.read_text())
        with (self.out / "dc/area_summary.csv").open() as stream:
            # Existing verified runs had no mode field and must remain legacy.
            self.assertEqual(next(csv.DictReader(stream))["ip_range_mode"], "legacy")


if __name__ == "__main__":
    unittest.main()
