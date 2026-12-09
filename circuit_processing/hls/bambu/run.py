#!/usr/bin/env python3
"""Optional FIR7 Bambu experiment; no dependency on the image/ROI pipeline."""
import argparse
import csv
import ctypes
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]  # circuit_processing
SCHEMA = 1
VARIANTS = ("exact", "5te")
IP_RANGE_MODES = ("verified", "legacy")
SCOPE = "FIR7 arithmetic core + Bambu interface/controller; excludes ROI/bit-flip/image buffering"


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def tool(name):
    resolved = shutil.which(str(name))
    if not resolved:
        raise ValueError(f"Cannot find {name}; see {HERE / 'README.md'}")
    return str(Path(resolved).absolute())


def execute(command, cwd, log, env=None):
    with log.open("w") as output:
        result = subprocess.run(command, cwd=cwd, env=env, stdout=output,
                                stderr=subprocess.STDOUT, check=False)
    if result.returncode:
        tail = "\n".join(log.read_text(errors="replace").splitlines()[-40:])
        raise RuntimeError(f"Command failed ({result.returncode}); see {log}\n{tail}")
    return log.read_text(errors="replace")


def source_paths():
    return [HERE / "fir7.c", HERE / "models.c", HERE / "run.py",
            ROOT / "kernels/fir7.c", ROOT / "kernels/circuit_intrinsics.h",
            ROOT / "configs/circuits/fir7.json",
            ROOT / "hardware/scripts/rtl_units.py",
            ROOT / "hardware/scripts/synth_core_area.tcl",
            *sorted((ROOT / "third_party/evoapproxlib").glob("add12se_*.c"))]


def make_vectors(random_count, seed):
    if random_count < 0:
        raise ValueError("--vectors must be nonnegative")
    rng = random.Random(seed)
    # All constant byte levels, single impulses and all binary corner windows.
    values = [tuple([x] * 7) for x in range(256)]
    values += [tuple(255 if j == i else 0 for j in range(7)) for i in range(7)]
    values += [tuple(255 if (bits >> j) & 1 else 0 for j in range(7))
               for bits in range(128)]
    values += [tuple(rng.randrange(256) for _ in range(7)) for _ in range(random_count)]
    return values


def audit_pixel_range(lib):
    """Exhaustive call-site proof; never infer a safe range from image samples."""
    minimum, maximum = None, None
    for i in range(3):
        function = getattr(lib, f"ahti_add5te_{i}")
        function.argtypes = [ctypes.c_uint, ctypes.c_uint]
        function.restype = ctypes.c_int
        for a in range(256):
            for b in range(256):
                value = function(a, b)  # unmasked model; not the specialized HLS caller
                if value < 0 or value > 511:
                    raise ValueError(f"FIR7 9-bit IP range invalid at node {i}, ({a},{b}): {value}")
                minimum = value if minimum is None else min(minimum, value)
                maximum = value if maximum is None else max(maximum, value)
    return {"passed": True, "scope": "FIR7 unsigned-byte pair calls only",
            "input_a": [0, 255], "input_b": [0, 255], "pairs_per_site": 65536,
            "call_sites": [0, 1, 2], "output_min": minimum, "output_max": maximum,
            "unsigned_bits": 9, "identity_mask": 511}


def native_check(out, values, cc="cc", ip_range="verified"):
    """Compare the typed HLS port to the original kernel, not a Python rewrite."""
    profile = json.loads((ROOT / "configs/circuits/fir7.json").read_text())
    if ip_range not in IP_RANGE_MODES:
        raise ValueError(f"Unknown IP range mode: {ip_range}")
    if profile["baseline"] != [{"node": i, "unit": "5TE"} for i in range(3)]:
        raise ValueError("FIR7 baseline changed; update this prototype's explicit IP mapping first")
    out.mkdir(parents=True, exist_ok=True)
    compiler = tool(cc)
    # Reuse canonical kernel text with only the marked operation substituted.
    # Pre-include the header so its exact intrinsic definition is not macro-expanded.
    reference = out / "canonical_5te.c"
    reference.write_text(
        f'#include "{(ROOT / "kernels/circuit_intrinsics.h").as_posix()}"\n'
        'extern int ahti_add5te_0(unsigned int, unsigned int);\n'
        '#define circuit_add(id,a,b) ahti_add5te_0((a),(b))\n'
        '#define fir7_kernel fir7_canonical_5te\n'
        f'#include "{(ROOT / "kernels/fir7.c").as_posix()}"\n')
    commands = []
    for variant in VARIANTS:
        command = [compiler, "-std=c99", "-O2", "-fPIC", "-c", str(HERE / "fir7.c"),
                   f"-DAHTI_APPROX_5TE={int(variant == '5te')}",
                   f"-DAHTI_FIR7_PIXEL_RANGE={int(ip_range == 'verified')}",
                   "-o", str(out / f"{variant}.o")]
        execute(command, out, out / f"compile_{variant}.log")
        commands.append(command)
    library = out / "reference.so"
    command = [compiler, "-std=c99", "-O2", "-shared", "-fPIC",
               str(out / "exact.o"), str(out / "5te.o"), str(HERE / "models.c"),
               str(ROOT / "kernels/fir7.c"), str(reference),
               str(ROOT / "third_party/evoapproxlib/add12se_5TE.c"),
               "-lm", "-o", str(library)]
    execute(command, out, out / "compile_reference.log")
    commands.append(command)
    lib = ctypes.CDLL(str(library))
    range_audit = audit_pixel_range(lib)
    outputs = {variant: [] for variant in VARIANTS}
    for variant, canonical in (("exact", "fir7_kernel"), ("5te", "fir7_canonical_5te")):
        actual = getattr(lib, f"fir7_{variant}")
        actual.argtypes = [ctypes.c_ubyte] * 7
        actual.restype = ctypes.c_ubyte
        expected = getattr(lib, canonical)
        expected.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_double)]
        expected.restype = None
        for row in values:
            result = (ctypes.c_double * 1)()
            expected((ctypes.c_int * 7)(*row), result)
            found = actual(*row)
            if found != result[0]:
                raise ValueError(f"{variant} C mismatch for {row}: {found} != {result[0]}")
            outputs[variant].append(found)
    different = sum(a != b for a, b in zip(outputs["exact"], outputs["5te"]))
    if not different:
        raise ValueError("No approximate/exact difference observed; check the 5TE binding")
    report = {"passed": True, "vectors_per_variant": len(values),
              "exact_vs_5te_different_outputs": different, "commands": commands,
              "ip_range_mode": ip_range, "ip_range_audit": range_audit}
    write_json(out / "report.json", report)
    return outputs, report


def make_ip(out):
    """Use the existing EvoApproxLib Boolean-to-Verilog translator, no new model."""
    out.mkdir(parents=True, exist_ok=True)
    spec = importlib.util.spec_from_file_location("ahti_rtl_units", ROOT / "hardware/scripts/rtl_units.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    units = out / "approx_units.v"
    units.write_text(module.generate_units(ROOT))
    technology = ET.Element("technology")
    library = ET.SubElement(technology, "library")
    ET.SubElement(library, "name").text = "ahti_5te"
    rtl = [units]
    for i in range(3):
        name = f"ahti_add5te_{i}"
        wrapper = out / f"{name}.v"
        wrapper.write_text(
            f"// Scalar ABI adapter for FIR7 node {i}; clock/reset/start are unused.\n"
            f"module {name}(input clock, reset, start_port,\n"
            "  output signed [31:0] return_port, input [31:0] a, b);\n"
            "  wire [12:0] sum;\n"
            "  approx_5TE core(.A(a[11:0]), .B(b[11:0]), .Y(sum));\n"
            "  assign return_port = {{19{sum[12]}}, sum};\nendmodule\n")
        rtl.append(wrapper)
        cell = ET.SubElement(library, "cell")
        ET.SubElement(cell, "name").text = name
        # Scheduling estimate only; mapped timing must be checked in DC.
        ET.SubElement(cell, "operation", operation_name=name, bounded="1",
                      cycles="1", execution_time="2")
        circuit = ET.SubElement(ET.SubElement(cell, "circuit"), "module_o", id=name)
        ET.SubElement(circuit, "structural_type_descriptor", id_type=name)
        for port, direction, kind, size in (
                ("clock", "IN", "BOOL", 1), ("reset", "IN", "BOOL", 1),
                ("start_port", "IN", "BOOL", 1), ("return_port", "OUT", "INT", 32),
                ("a", "IN", "UINT", 32), ("b", "IN", "UINT", 32)):
            attrs = {"is_clock": "1"} if port == "clock" else {}
            item = ET.SubElement(circuit, "port_o", id=port, dir=direction, **attrs)
            ET.SubElement(item, "structural_type_descriptor", type=kind, size=str(size))
        ET.SubElement(circuit, "NP_functionality", LIBRARY=name,
                      VERILOG_FILE_PROVIDED=str(wrapper))
    ET.indent(technology)
    xml = out / "ip.xml"
    ET.ElementTree(technology).write(xml, encoding="utf-8", xml_declaration=True)
    return xml, rtl


def testbench(top, count):
    return f"""`timescale 1ns/1ps
module tb;
reg clk=0, rst_n=0, start_port=0;
always #5 clk=~clk;
reg [7:0] p0,p1,p2,p3,p4,p5,p6;
wire [7:0] return_port;
wire done_port, idle_port;
reg [63:0] vectors[0:{count-1}];
integer i, cycles, min_cycles=1000, max_cycles=0;
{top} dut(.clk(clk),.rst_n(rst_n),.start_port(start_port),
 .p0(p0),.p1(p1),.p2(p2),.p3(p3),.p4(p4),.p5(p5),.p6(p6),
 .return_port(return_port),.done_port(done_port),.idle_port(idle_port));
initial begin
 $readmemh("vectors.hex", vectors);
 repeat(3) @(negedge clk);
 rst_n=1;
 for(i=0;i<{count};i=i+1) begin
  // Exercise idle gaps and a synchronous reset between transactions.
  if(i=={count//2}) begin
   rst_n=0; repeat(2) @(negedge clk); rst_n=1;
  end
  repeat(i%3+1) @(negedge clk);
  {{p6,p5,p4,p3,p2,p1,p0}}=vectors[i][55:0];
  start_port=1; cycles=0;
  #1;
  // A single-state combinational implementation may assert done immediately.
  if(done_port!==1'b1) begin
   @(posedge clk); #1; start_port=0;
   while(done_port!==1'b1 && cycles<100) begin
    @(posedge clk); #1; cycles=cycles+1;
   end
  end
  if(done_port!==1'b1) $fatal(1,"timeout at vector %0d",i);
  if(return_port!==vectors[i][63:56])
   $fatal(1,"vector %0d expected %0d got %0d",i,vectors[i][63:56],return_port);
  if(cycles<min_cycles) min_cycles=cycles;
  if(cycles>max_cycles) max_cycles=cycles;
  @(negedge clk); start_port=0;
  @(negedge clk);
 end
 $display("PASS vectors={count} min_wait_cycles=%0d max_wait_cycles=%0d",min_cycles,max_cycles);
 $finish;
end
initial begin #100000000; $fatal(1,"global simulation timeout"); end
endmodule
"""


def simulate(directory, top, sources, values, expected, iverilog, vvp):
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "vectors.hex").write_text("".join(
        f"{(result << 56) | sum(x << (8*i) for i, x in enumerate(row)):016x}\n"
        for row, result in zip(values, expected)))
    tb = directory / "tb.sv"
    tb.write_text(testbench(top, len(values)))
    compile_command = [iverilog, "-g2012", "-s", "tb", "-o", str(directory / "sim.vvp"),
                       *map(str, sources), str(tb)]
    execute(compile_command, directory, directory / "compile.log")
    sim_command = [vvp, str(directory / "sim.vvp")]
    text = execute(sim_command, directory, directory / "simulation.log")
    match = re.search(rf"PASS vectors={len(values)} min_wait_cycles=(\d+) max_wait_cycles=(\d+)", text)
    if not match:
        raise ValueError(f"Missing simulation completion marker: {directory}")
    return {"passed": True, "vectors": len(values), "idle_gaps": True,
            "reset_between_transactions": True, "min_wait_cycles": int(match[1]),
            "max_wait_cycles": int(match[2]),
            "commands": [compile_command, sim_command]}


def hls_structure(log, top):
    """Bambu's pre-DC structure, not mapped cell counts or measured timing."""
    patterns = {
        "states": r"Number of states:\s*(\d+)",
        "cycles_min": r"Minimum number of cycles:\s*(\d+)",
        "cycles_max": r"Maximum number of cycles\s*:?\s*(\d+)",
        "data_register_bits": rf"Total number of flip-flops in function {re.escape(top)}:\s*(\d+)",
    }
    result = {"source": "Bambu HLS log, before DC optimization"}
    for name, pattern in patterns.items():
        match = re.search(pattern, log)
        result[name] = int(match[1]) if match else None
    return result


def run(args):
    bambu = tool(args.bambu or os.environ.get("BAMBU_BIN", "bambu"))
    iverilog, vvp = tool("iverilog"), tool("vvp")
    out = args.output or ROOT / "results/bambu_fir7" / datetime.now().strftime("run_%Y%m%d_%H%M%S_%f")
    out = out.resolve()
    # Never mix old and new generated RTL, even after a failed run.
    out.mkdir(parents=True, exist_ok=False)
    values = make_vectors(args.vectors, args.seed)
    outputs, native = native_check(out / "native", values, args.cc, args.ip_range)
    version = execute([bambu, "--version"], out, out / "bambu_version.log")
    manifest = {"schema": SCHEMA, "status": "unverified", "scope": SCOPE,
                "bambu_version": version.strip(), "clock_period_ns": args.clock_period,
                "seed": args.seed, "native_check": native,
                "ip_range_mode": args.ip_range,
                "sources": {str(p.relative_to(ROOT)): sha256(p) for p in source_paths()},
                "variants": {}}
    write_json(out / "manifest.json", manifest)
    for variant in VARIANTS:
        directory = out / variant
        directory.mkdir()
        hls = directory / "hls"
        command = [bambu, str(HERE / "fir7.c"), f"--top-fname=fir7_{variant}",
                   f"--output-directory={hls}",
                   f"--output-temporary-directory={directory / 'tmp'}",
                   f"--clock-period={args.clock_period}", "--reset-type=sync",
                   "--reset-level=low", "--clock-name=clk", "--reset-name=rst_n",
                   "--disable-reg-init-value"]
        extra = []
        if variant == "5te":
            xml, extra = make_ip(directory / "ip")
            # A positional technology XML adds the library. --target-file would
            # replace the target device definition and is not equivalent.
            command.extend([str(xml), "-DAHTI_APPROX_5TE=1",
                            f"-DAHTI_FIR7_PIXEL_RANGE={int(args.ip_range == 'verified')}"])
        print(f"HLS {variant}: {directory}", flush=True)
        log = execute(command, directory, directory / "hls.log")
        structure = hls_structure(log, f"fir7_{variant}")
        top_file = hls / f"fir7_{variant}.v"
        if not top_file.is_file():
            raise ValueError(f"Bambu returned without RTL: {top_file}")
        if variant == "5te":
            emitted = top_file.read_text()
            for i in range(3):
                if not re.search(rf"\bahti_add5te_{i}\s+\w+\s*\(", emitted):
                    raise ValueError(f"Missing external 5TE instance for node {i}")
        # Export only synthesizable RTL, independent of Bambu's install/work dirs.
        export = directory / "rtl"
        export.mkdir()
        for source in [*sorted(hls.glob("*.v")), *extra]:
            dest = export / source.name
            if dest.exists():
                raise ValueError(f"Duplicate RTL filename: {dest.name}")
            shutil.copy2(source, dest)
        sources = sorted(export.glob("*.v"))
        result = simulate(directory / "sim", f"fir7_{variant}", sources, values,
                          outputs[variant], iverilog, vvp)
        manifest["variants"][variant] = {
            "top": f"fir7_{variant}", "hls_command": command, "simulation": result,
            "hls_structure": structure,
            "rtl": {str(p.relative_to(out)): sha256(p) for p in sources}}
        write_json(out / "manifest.json", manifest)
        print(f"PASS {variant}: {len(values)} RTL vectors", flush=True)
        print(f"  HLS states={structure['states']}, data register bits={structure['data_register_bits']}, "
              f"cycles={structure['cycles_min']}..{structure['cycles_max']}", flush=True)
    with (out / "hls_structure.csv").open("w", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(["variant", "ip_range_mode", "states", "data_register_bits", "cycles_min", "cycles_max"])
        for variant in VARIANTS:
            structure = manifest["variants"][variant]["hls_structure"]
            writer.writerow([variant, args.ip_range if variant == "5te" else "not_applicable",
                             *[structure[key] for key in ("states", "data_register_bits", "cycles_min", "cycles_max")]])
    manifest["status"] = "verified"
    write_json(out / "manifest.json", manifest)
    print(f"Results: {out}")
    return 0


def checked_rtl(out, manifest, variant):
    if manifest.get("schema") != SCHEMA or manifest.get("status") != "verified":
        raise ValueError("DC requires a completed, verified Bambu run")
    target = manifest["variants"][variant]
    if not target["simulation"]["passed"] or not target["rtl"]:
        raise ValueError(f"Unverified RTL: {variant}")
    sources = []
    for relative, expected in target["rtl"].items():
        path = (out / relative).resolve()
        if not path.is_relative_to(out) or not path.is_file() or sha256(path) != expected:
            raise ValueError(f"Missing or modified RTL: {relative}")
        sources.append(path)
    return sources


def dc(args):
    out = args.output.resolve()
    manifest = json.loads((out / "manifest.json").read_text())
    # Validate every target before starting an expensive licensed tool.
    sources = {v: checked_rtl(out, manifest, v) for v in VARIANTS}
    # Keep the invoked dc_shell name, as the existing Bash loader does with
    # realpath -s. Legacy Synopsys launchers can dispatch on $0 through a symlink.
    dc_bin = Path(os.path.abspath(Path(args.dc_bin).expanduser()))
    library = Path(args.dc_lib).expanduser().resolve()
    if not dc_bin.is_file() or not library.is_file():
        raise ValueError("Set --dc-bin/--dc-lib or DC_BIN/DC_LIB to your DC installation and .db library")
    target = out / "dc"
    target.mkdir(exist_ok=False)
    environment = os.environ.copy()
    compat = Path.home() / "synopsys-compat/lib"
    if compat.is_dir():
        environment["LD_LIBRARY_PATH"] = str(compat) + os.pathsep + environment.get("LD_LIBRARY_PATH", "")
    areas = {}
    for variant in VARIANTS:
        dest = target / variant
        dest.mkdir()
        environment.update(DC_APP="fir7", DC_VARIANT=variant, DC_OUT=str(dest),
                           DC_LIB=str(library), DC_PERIOD=str(manifest["clock_period_ns"]),
                           DC_SOURCES="\n".join(map(str, sources[variant])))
        # The user's legacy dc_shell launcher expects bash (not Ubuntu's dash).
        command = [tool("bash"), str(dc_bin), "-f", str(ROOT / "hardware/scripts/synth_core_area.tcl")]
        execute(command, dest, dest / "dc.log", env=environment)
        report = (dest / "area.rpt").read_text()
        match = re.search(r"Total cell area:\s*([0-9.eE+-]+)", report)
        if not match:
            raise ValueError(f"Missing mapped cell area: {dest}")
        areas[variant] = float(match[1])
    with (target / "area_summary.csv").open("w", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(["application", "exact_area", "approx_5te_area", "approx_minus_exact",
                         "delta_percent", "scope", "ip_range_mode"])
        delta = areas["5te"] - areas["exact"]
        writer.writerow(["fir7", areas["exact"], areas["5te"], delta,
                         100 * delta / areas["exact"] if areas["exact"] else "", SCOPE,
                         manifest.get("ip_range_mode", "legacy")])
    write_json(target / "manifest.json", {
        "dc_launcher": str(dc_bin),
        "ip_range_mode": manifest.get("ip_range_mode", "legacy"),
        "library": str(library), "library_sha256": sha256(library),
        "clock_period_ns": manifest["clock_period_ns"], "areas": areas,
        "rtl": {v: manifest["variants"][v]["rtl"] for v in VARIANTS},
        "tcl_sha256": sha256(ROOT / "hardware/scripts/synth_core_area.tcl"), "scope": SCOPE})
    print(f"Area summary: {target / 'area_summary.csv'}")
    print("Read timing.rpt and constraints.rpt alongside area; this is not attack overhead.")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("check", "run"):
        cmd = sub.add_parser(action)
        cmd.add_argument("--vectors", type=int, default=4096, help="random windows, plus directed cases")
        cmd.add_argument("--seed", type=int, default=20261209)
        cmd.add_argument("--cc", default=os.environ.get("CC", "cc"))
        cmd.add_argument("--ip-range", choices=IP_RANGE_MODES, default="verified",
                         help="verified: audited byte-input range; legacy: reproduce the old opaque 32-bit caller")
    cmd = sub.choices["run"]
    cmd.add_argument("--bambu", help="Bambu executable or rootless installer wrapper")
    cmd.add_argument("--output", type=Path, help="new results directory; existing paths are refused")
    cmd.add_argument("--clock-period", type=float, default=10.0)
    cmd = sub.add_parser("dc")
    cmd.add_argument("--output", type=Path, required=True, help="verified run directory")
    cmd.add_argument("--dc-bin", default=os.environ.get("DC_BIN", "~/Synopsys/dc2016/bin/dc_shell"))
    cmd.add_argument("--dc-lib", default=os.environ.get("DC_LIB", "~/techlib/nangate45/stdcells.db"))
    args = parser.parse_args(argv)
    try:
        if args.action == "check":
            with tempfile.TemporaryDirectory(prefix="ahti_fir7_") as tmp:
                _, report = native_check(Path(tmp), make_vectors(args.vectors, args.seed), args.cc, args.ip_range)
            print(f"PASS C: {report['vectors_per_variant']} windows per variant; "
                  f"{report['exact_vs_5te_different_outputs']} exact/5TE differences")
            audit = report["ip_range_audit"]
            print(f"PASS IP range: {audit['pairs_per_site']} pairs per site; "
                  f"output={audit['output_min']}..{audit['output_max']}; mode={args.ip_range}")
            return 0
        if args.action == "run":
            if not 0 < args.clock_period < float("inf"):
                raise ValueError("--clock-period must be positive and finite")
            return run(args)
        return dc(args)
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
