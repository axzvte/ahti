#!/usr/bin/env python3
"""FIR7-only external add8u comparison; keep wider/signed applications unchanged."""
import argparse
import csv
import ctypes
from datetime import datetime
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import sys
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SPEC = importlib.util.spec_from_file_location("ahti_bambu_common", HERE / "run.py")
common = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(common)
LIBRARY = ROOT / "third_party/evoapproxlib/add8u"
REFERENCE = "add8u_1HG"
UNITS = (REFERENCE, "add8u_6PT", "add8u_6P8", "add8u_6SM", "add8u_6S4", "add8u_6R6")
SCOPE = "FIR7, three identical external byte-input adders + HLS interface/controller; excludes ROI/bit-flip/window buffers"


def library():
    data = json.loads((LIBRARY / "provenance.json").read_text())
    if set(data["units"]) != set(UNITS) or (data["input_bits"], data["output_bits"], data["signed"]) != (8, 9, False):
        raise ValueError("Unexpected add8u library contract")
    required = {u + suffix for u in UNITS for suffix in (".c", ".v")} | {"LICENSE.md"}
    if set(data["files"]) != required:
        raise ValueError("Incomplete upstream add8u source manifest")
    for relative, info in data["files"].items():
        path = (LIBRARY / relative).resolve()
        if not path.is_relative_to(LIBRARY) or common.sha256(path) != info["sha256"]:
            raise ValueError(f"Changed upstream add8u source: {relative}")
    return data


def checked_operands(a, b):
    if type(a) is not int or type(b) is not int or not (0 <= a <= 255 and 0 <= b <= 255):
        raise ValueError("add8u requires two unsigned operands in [0,255]; no truncation is allowed")
    return a, b


def definitions(unit):
    return ["-DAHTI_EXTERNAL_PAIR_ADDERS=1", "-DAHTI_FIR7_PIXEL_RANGE=1", f"-DFIR7_TOP=fir7_{unit}",
            *[f"-DAHTI_PAIR_ADDER_{i}=ahti_add8u_{i}" for i in range(3)]]


def native(out, unit, values, meta, cc):
    out.mkdir(parents=True)
    # This model is compiled for C checks only; HLS still binds external RTL.
    model = out / "reference.c"
    text = [f'#include "{LIBRARY / (unit + ".c")}"',
            f'#include "{ROOT / "kernels/fir7.c"}"']
    for i in range(3):
        text.append(f'int ahti_add8u_{i}(unsigned int a, unsigned int b) {{ '
                    f'if(a>255 || b>255) abort(); return (int){unit}(a,b); }}')
    text += ["#define AHTI_EXTERNAL_PAIR_ADDERS 1", "#define AHTI_FIR7_PIXEL_RANGE 1",
             f"#define FIR7_TOP fir7_{unit}",
             *[f"#define AHTI_PAIR_ADDER_{i} ahti_add8u_{i}" for i in range(3)],
             f'#include "{HERE / "fir7.c"}"',
             f"#define circuit_add(id,a,b) ((int){unit}((a),(b)))",
             "#define fir7_kernel fir7_canonical",
             f'#include "{ROOT / "kernels/fir7.c"}"']
    model.write_text("\n".join(text) + "\n")
    shared = out / "reference.so"
    common.execute([common.tool(cc), "-std=c99", "-O2", "-shared", "-fPIC", str(model),
                    "-lm", "-o", str(shared)], out, out / "compile.log")
    lib = ctypes.CDLL(str(shared))
    types = {"uint8_t": ctypes.c_uint8, "uint16_t": ctypes.c_uint16, "uint64_t": ctypes.c_uint64}
    raw = getattr(lib, unit)
    raw.argtypes = [types[t] for t in meta["c_args"]]
    raw.restype = types[meta["c_return"]]
    errors, pair_results = [], []
    minimum, maximum = 511, 0
    for a in range(256):
        for b in range(256):
            checked_operands(a, b)
            result = raw(a, b)
            if not 0 <= result <= 511:
                raise ValueError(f"{unit}: output outside unsigned9 at ({a},{b}): {result}")
            minimum, maximum = min(minimum, result), max(maximum, result)
            errors.append(result-a-b)
            pair_results.append(result)
    wce = max(map(abs, errors))
    if wce != meta["wce"] or (meta["exact"] and wce != 0):
        raise ValueError(f"{unit}: exhaustive WCE differs from pinned source metadata")
    audit = {"unit": unit, "input_domain": [0, 255], "output_bits": 9,
             "pairs": 65536, "output_min": minimum, "output_max": maximum,
             "min_error": min(errors), "max_error": max(errors), "wce": wce,
             "mae": sum(map(abs, errors))/65536, "mse": sum(e*e for e in errors)/65536,
             "error_probability": sum(e != 0 for e in errors)/65536,
             "published_pdk45_area_um2": meta["published_pdk45_area_um2"]}
    actual = getattr(lib, f"fir7_{unit}")
    actual.argtypes = [ctypes.c_ubyte] * 7
    actual.restype = ctypes.c_ubyte
    for name in ("fir7_kernel", "fir7_canonical"):
        function = getattr(lib, name)
        function.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_double)]
        function.restype = None
    expected, exact = [], []
    for row in values:
        source = (ctypes.c_int * 7)(*row)
        truth, precise = (ctypes.c_double * 1)(), (ctypes.c_double * 1)()
        lib.fir7_canonical(source, truth)
        lib.fir7_kernel(source, precise)
        if actual(*row) != truth[0]:
            raise ValueError(f"{unit}: typed FIR7 differs from canonical C at {row}")
        expected.append(actual(*row))
        exact.append(int(precise[0]))
    audit.update(c_checked=True, windows=len(values),
                 fir7_mean_absolute_error=sum(abs(a-b) for a, b in zip(expected, exact))/len(values),
                 fir7_max_absolute_error=max(abs(a-b) for a, b in zip(expected, exact)))
    common.write_json(out / "audit.json", audit)
    return audit, pair_results, expected


def simulate_unit(out, unit, results, rtl):
    out.mkdir()
    (out / "pairs.hex").write_text("".join(f"{(value << 16) | i:07x}\n" for i, value in enumerate(results)))
    tb = out / "tb.sv"
    tb.write_text(f'''module tb;
reg [24:0] pairs[0:65535];
reg [7:0] a,b;
wire [8:0] y;
integer i;
{unit} dut(.A(a),.B(b),.O(y));
initial begin
 $readmemh("pairs.hex",pairs);
 for(i=0;i<65536;i=i+1) begin
  a=pairs[i][15:8]; b=pairs[i][7:0]; #1;
  if(y!==pairs[i][24:16]) $fatal(1,"IP mismatch %0d",i);
 end
 $display("PASS 65536 pairs"); $finish;
end
endmodule
''')
    common.execute([common.tool("iverilog"), "-g2012", "-s", "tb", "-o", str(out / "tb.vvp"),
                    str(rtl), str(tb)], out, out / "compile.log")
    text = common.execute([common.tool("vvp"), str(out / "tb.vvp")], out, out / "simulation.log")
    if "PASS 65536 pairs" not in text:
        raise ValueError(f"Missing exhaustive RTL completion for {unit}")


def make_ip(out, unit, delay):
    out.mkdir()
    rtl = out / f"{unit}.v"
    shutil.copy2(LIBRARY / rtl.name, rtl)
    sources = [rtl]
    technology = ET.Element("technology")
    lib = ET.SubElement(technology, "library")
    ET.SubElement(lib, "name").text = "ahti_add8u"
    for i in range(3):
        name = f"ahti_add8u_{i}"
        wrapper = out / f"{name}.v"
        wrapper.write_text(f'''// Stable C ABI; the actual library cell is unsigned8 -> unsigned9.
module {name}(input clock,reset,start_port,
 output signed [31:0] return_port, input [31:0] a,b);
 wire [8:0] result;
 {unit} core(.A(a[7:0]),.B(b[7:0]),.O(result));
 assign return_port={{23'b0,result}};
endmodule
''')
        sources.append(wrapper)
        cell = ET.SubElement(lib, "cell")
        ET.SubElement(cell, "name").text = name
        ET.SubElement(cell, "operation", operation_name=name, bounded="1", cycles="1", execution_time=str(delay))
        module = ET.SubElement(ET.SubElement(cell, "circuit"), "module_o", id=name)
        ET.SubElement(module, "structural_type_descriptor", id_type=name)
        for port, direction, kind, size in (("clock", "IN", "BOOL", 1), ("reset", "IN", "BOOL", 1),
                ("start_port", "IN", "BOOL", 1), ("return_port", "OUT", "INT", 32),
                ("a", "IN", "UINT", 32), ("b", "IN", "UINT", 32)):
            item = ET.SubElement(module, "port_o", id=port, dir=direction,
                                 **({"is_clock": "1"} if port == "clock" else {}))
            ET.SubElement(item, "structural_type_descriptor", type=kind, size=str(size))
        ET.SubElement(module, "NP_functionality", LIBRARY=name, VERILOG_FILE_PROVIDED=str(wrapper))
    ET.indent(technology)
    xml = out / "ip.xml"
    ET.ElementTree(technology).write(xml, encoding="utf-8", xml_declaration=True)
    return xml, sources


def run(args):
    meta = library()
    units = [REFERENCE, *[u for u in args.units if u != REFERENCE]]
    if len(units) != len(set(units)):
        raise ValueError("Duplicate unit selections")
    if not set(units) <= set(UNITS):
        raise ValueError("Unknown add8u unit selection")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    values = common.make_vectors(args.vectors, args.seed)
    manifest = {"schema": 1, "experiment": "fir7_add8u", "status": "unverified", "scope": SCOPE,
                "units": units, "reference": REFERENCE, "clock_period_ns": args.clock_period,
                "ip_delay_estimate_ns": args.ip_delay, "seed": args.seed, "variants": {}}
    sources = [Path(__file__), HERE / "run.py", HERE / "fir7.c", ROOT / "kernels/fir7.c",
               ROOT / "kernels/circuit_intrinsics.h", ROOT / "hardware/scripts/synth_core_area.tcl",
               *[p for p in LIBRARY.iterdir() if p.is_file()]]
    manifest["source_sha256"] = {str(p.relative_to(ROOT)): common.sha256(p) for p in sources}
    if args.action == "run":
        bambu = common.tool(args.bambu or os.environ.get("BAMBU_BIN", "bambu"))
        manifest["bambu_version"] = common.execute([bambu, "--version"], out, out / "bambu_version.log")
    common.write_json(out / "manifest.json", manifest)
    for unit in units:
        target = out / unit
        target.mkdir()
        audit, pairs, expected = native(target / "native", unit, values, meta["units"][unit], args.cc)
        record = {"native_audit": audit}
        if args.action == "run":
            xml, external = make_ip(target / "ip", unit, args.ip_delay)
            simulate_unit(target / "unit_sim", unit, pairs, external[0])
            record["exhaustive_ip_rtl_passed"] = True
            command = [bambu, str(HERE / "fir7.c"), str(xml), *definitions(unit),
                       f"--top-fname=fir7_{unit}", f"--output-directory={target / 'hls'}",
                       f"--output-temporary-directory={target / 'tmp'}", f"--clock-period={args.clock_period}",
                       "--reset-type=sync", "--reset-level=low", "--clock-name=clk", "--reset-name=rst_n",
                       "--disable-reg-init-value"]
            print(f"HLS {unit}", flush=True)
            text = common.execute(command, target, target / "hls.log")
            top = target / "hls" / f"fir7_{unit}.v"
            emitted = top.read_text()
            for i in range(3):
                if not re.search(rf"\bahti_add8u_{i}\s+\w+\s*\(", emitted):
                    raise ValueError(f"Missing external instance {unit} site {i}")
            export = target / "rtl"
            export.mkdir()
            for source in [*sorted((target / "hls").glob("*.v")), *external]:
                shutil.copy2(source, export / source.name)
            rtl = sorted(export.glob("*.v"))
            record.update(top=f"fir7_{unit}", hls_command=command,
                          hls_structure=common.hls_structure(text, f"fir7_{unit}"),
                          simulation=common.simulate(target / "sim", f"fir7_{unit}", rtl, values, expected,
                                                     common.tool("iverilog"), common.tool("vvp")),
                          rtl={str(p.relative_to(out)): common.sha256(p) for p in rtl})
        manifest["variants"][unit] = record
        common.write_json(out / "manifest.json", manifest)
        print(f"PASS {unit}: WCE={audit['wce']}, MAE={audit['mae']:.6f}, {len(values)} C windows"
              + ("; 65536 IP RTL pairs and FIR7 RTL passed" if args.action == "run" else ""), flush=True)
    if args.action == "run":
        with (out / "hls_structure.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=["unit", "states", "data_register_bits",
                                    "cycles_min", "cycles_max", "source"])
            writer.writeheader()
            for unit in units:
                writer.writerow({"unit": unit, **manifest["variants"][unit]["hls_structure"]})
    keys = ["unit", "wce", "mae", "mse", "error_probability", "output_min", "output_max",
            "fir7_mean_absolute_error", "fir7_max_absolute_error", "published_pdk45_area_um2"]
    with (out / "unit_audit.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=keys, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(manifest["variants"][u]["native_audit"] for u in units)
    manifest["status"] = "verified" if args.action == "run" else "c_checked"
    common.write_json(out / "manifest.json", manifest)
    print(f"Results: {out}")


def dc(args):
    out = args.output.resolve()
    manifest = json.loads((out / "manifest.json").read_text())
    if manifest.get("experiment") != "fir7_add8u" or manifest.get("reference") != REFERENCE:
        raise ValueError("Expected a verified FIR7 add8u comparison")
    units = manifest["units"]
    if not units or len(units) != len(set(units)) or not set(units) <= set(UNITS):
        raise ValueError("Unexpected add8u comparison unit list")
    sources = {u: common.checked_rtl(out, manifest, u) for u in units}
    if REFERENCE not in units or any(not manifest["variants"][u]["exhaustive_ip_rtl_passed"] for u in units):
        raise ValueError("Missing exact reference or exhaustive IP checks")
    launcher = Path(os.path.abspath(Path(args.dc_bin).expanduser()))
    lib = Path(args.dc_lib).expanduser().resolve()
    if not launcher.is_file() or not lib.is_file():
        raise ValueError("Set DC_BIN and DC_LIB to your DC launcher and technology library")
    target = out / "dc"
    target.mkdir(exist_ok=False)
    env = os.environ.copy()
    compat = Path.home() / "synopsys-compat/lib"
    if compat.is_dir():
        env["LD_LIBRARY_PATH"] = str(compat) + os.pathsep + env.get("LD_LIBRARY_PATH", "")
    areas = {}
    for unit in units:
        dest = target / unit
        dest.mkdir()
        env.update(DC_APP="fir7", DC_VARIANT=unit, DC_OUT=str(dest), DC_LIB=str(lib),
                   DC_PERIOD=str(manifest["clock_period_ns"]), DC_SOURCES="\n".join(map(str, sources[unit])))
        print(f"Synthesizing fir7_{unit}", flush=True)
        common.execute([common.tool("bash"), str(launcher), "-f", str(ROOT / "hardware/scripts/synth_core_area.tcl")],
                       dest, dest / "dc.log", env=env)
        match = re.search(r"Total cell area:\s*([0-9.eE+-]+)", (dest / "area.rpt").read_text())
        if not match:
            raise ValueError(f"Missing area for {unit}")
        areas[unit] = float(match[1])
    with (target / "area_summary.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["unit", "area", "external_exact_area", "delta", "delta_percent", "wce", "mae", "scope"])
        for unit in units:
            delta = areas[unit] - areas[REFERENCE]
            audit = manifest["variants"][unit]["native_audit"]
            writer.writerow([unit, areas[unit], areas[REFERENCE], delta,
                             100*delta/areas[REFERENCE] if areas[REFERENCE] else "", audit["wce"], audit["mae"], SCOPE])
    common.write_json(target / "manifest.json", {"library": str(lib), "library_sha256": common.sha256(lib),
                      "clock_period_ns": manifest["clock_period_ns"], "areas": areas, "scope": SCOPE,
                      "dc_launcher": str(launcher), "rtl": {u: manifest["variants"][u]["rtl"] for u in units}})
    print(f"Area summary: {target / 'area_summary.csv'}")
    print("Read timing.rpt and constraints.rpt alongside area; this is not attack overhead.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("check", "run"):
        cmd = sub.add_parser(action)
        cmd.add_argument("--units", choices=UNITS, nargs="+", default=list(UNITS))
        cmd.add_argument("--vectors", type=int, default=4096)
        cmd.add_argument("--seed", type=int, default=20261209)
        cmd.add_argument("--cc", default=os.environ.get("CC", "cc"))
        cmd.add_argument("--output", type=Path)
        cmd.add_argument("--clock-period", type=float, default=10.0)
        cmd.add_argument("--ip-delay", type=float, default=2.0, help="common HLS scheduling estimate, not measured timing")
        cmd.add_argument("--bambu")
    cmd = sub.add_parser("dc")
    cmd.add_argument("--output", type=Path, required=True)
    cmd.add_argument("--dc-bin", default=os.environ.get("DC_BIN", "~/Synopsys/dc2016/bin/dc_shell"))
    cmd.add_argument("--dc-lib", default=os.environ.get("DC_LIB", "~/techlib/nangate45/stdcells.db"))
    args = parser.parse_args(argv)
    try:
        if args.action == "dc":
            dc(args)
        else:
            if not 0 < args.clock_period < float("inf") or not 0 < args.ip_delay < float("inf"):
                raise ValueError("Clock period and IP delay must be positive finite values")
            if args.output is None:
                args.output = ROOT / "results/bambu_add8u" / datetime.now().strftime("run_%Y%m%d_%H%M%S_%f")
            run(args)
        return 0
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
