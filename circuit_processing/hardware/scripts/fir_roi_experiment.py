#!/usr/bin/env python3
"""Isolated FIR7 range or position comparisons in the original RTL/DC flow."""
import argparse
import csv
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from types import SimpleNamespace

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
from fixed_roi_pipeline import freeze, read_json, write_json
from generate_rtl import generate_bundle
from rtl_area import FRAME_SIDE, area_roi_test, emit_area_stencil
from rtl_roi_events import effective_box, emit_event_position, event_control, lfsr_states

METHODS = dict(original='processed', narrow='roi_narrow',
               offset='roi_offset', combined='roi_combined')
EXPERIMENT = 'fir7_roi_comparison_v1'
POSITION_METHODS = dict(original='processed', binary_events='roi_binary_events',
                        lfsr_events='roi_lfsr_events')
POSITION_EXPERIMENT = 'fir7_position_comparison_v1'


def experiment_methods(manifest):
    kind = manifest.get('roi_comparison', {}).get('kind')
    if kind == EXPERIMENT:
        return METHODS
    if kind == POSITION_EXPERIMENT:
        return POSITION_METHODS
    raise ValueError('Not a FIR7 ROI experiment')


def comparison_width(lower, upper):
    """Smallest safe low-bit projection, proved over all reachable coordinates.

    Bound constants must also fit the selected width. A narrow interval alone
    does not justify discarding coordinate bits: residues may alias the ROI.
    """
    if not 0 <= lower < upper <= FRAME_SIDE:
        raise ValueError('Expected a nonempty half-open interval within 0..320')
    for width in range(1, 10):
        mask = (1 << width)-1
        if upper <= mask and all((lower <= value < upper) ==
                                (lower <= (value & mask) < upper)
                                for value in range(FRAME_SIDE)):
            return width
    raise ValueError('No safe coordinate projection')


def roi_logic(box, method):
    """Return explicit-width unsigned RTL declarations and a range predicate."""
    if method not in METHODS:
        raise ValueError(f'Unknown ROI method: {method}')
    if method == 'original':
        return '', area_roi_test(box, 1)
    declarations, conditions = [], []
    for axis, lower, upper in (('x', box[0], box[2]), ('y', box[1], box[3])):
        reduced = method in ('narrow', 'combined')
        width = comparison_width(lower, upper) if reduced else 9
        coordinate = f'{axis}[{width-1}:0]' if reduced else axis
        if method == 'narrow':
            conditions.append(f"{coordinate}>={width}'d{lower} && {coordinate}<{width}'d{upper}")
        else:
            # Assignment to this unsigned wire implements modulo 2**width.
            # Keep ALL width bits, even when the interval length is smaller.
            declarations.append(f"wire [{width-1}:0] roi_d{axis}={coordinate}-{width}'d{lower};\n")
            conditions.append(f"roi_d{axis}<{width}'d{upper-lower}")
    return ''.join(declarations), ' && '.join(conditions)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def update_json(path, value):
    """Replace experiment metadata that can legitimately change on a retry."""
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False)+'\n',
                          encoding='utf-8')


def load_experiment(output):
    bundle = Path(output)/'rtl_320'
    manifest = read_json(bundle/'manifest.json')
    experiment_methods(manifest)
    for relative, expected in manifest['sha256'].items():
        if digest(bundle/relative) != expected:
            raise ValueError(f'Generated RTL changed: {relative}')
    if digest(Path(output)/'frozen.json') != manifest['roi_comparison']['frozen_file_sha256']:
        raise ValueError('Frozen configuration changed')
    return bundle, manifest


def generate(output, *, frozen=None, roi_run=None, threshold=90, suite='range'):
    if suite not in ('range', 'position'):
        raise ValueError('Unknown FIR7 comparison suite')
    output = Path(output).resolve()
    if output.exists():
        raise ValueError(f'Use a new experiment output: {output}')
    if frozen is None and roi_run is None:
        raise ValueError('Supply --roi-run or --frozen')
    output.mkdir(parents=True)
    if frozen is not None:
        config = read_json(frozen)
        write_json(output/'frozen.json', config)
    else:
        freeze(SimpleNamespace(roi_run=Path(roi_run), threshold=threshold, baseline='original',
                               reference=None, circuit=[ROOT/'configs/circuits/fir7.json'],
                               min_bit=4, max_evaluations=512, max_candidates=128,
                               output=output/'frozen.json'))
        config = read_json(output/'frozen.json')
    bundle = output/'rtl_320'
    # This checks source provenance, topology and the frozen decisions before
    # using the exact same FIR arithmetic and position module as the main flow.
    generate_bundle(bundle, config, include_exact=True, applications=['fir7'])
    manifest = read_json(bundle/'manifest.json')
    original = next(t for t in manifest['targets'] if t['version'] == 'processed')
    profile, plan = config['input_circuits']['fir7'], config['circuits']['fir7']
    methods = METHODS if suite == 'range' else POSITION_METHODS
    for method, version in methods.items():
        if method == 'original':
            continue
        source = f'rtl/fir7/{version}.sv'
        dependencies = original['sources'][:-1]
        if suite == 'range':
            text = emit_area_stencil(profile, plan, 'fir7', 'processed', config['bbox_half_open'],
                                     roi_logic=roi_logic(config['bbox_half_open'], method))
        else:
            is_lfsr = method == 'lfsr_events'
            controller = f'rtl/common/{version}.sv'
            (bundle/controller).write_text(emit_event_position(
                effective_box(profile, config['bbox_half_open']), lfsr=is_lfsr), encoding='utf-8')
            manifest['sha256'][controller] = digest(bundle/controller)
            dependencies = ['rtl/common/evoapprox_units.sv', controller]
            text = emit_area_stencil(profile, plan, 'fir7', 'processed', config['bbox_half_open'],
                                     control_logic=event_control(lfsr=is_lfsr))
        text = re.sub(r'\bfir7_processed(_core)?\b',
                      lambda match: f'fir7_{version}' + (match[1] or ''), text)
        (bundle/source).write_text(text, encoding='utf-8', newline='\n')
        manifest['sha256'][source] = digest(bundle/source)
        manifest['targets'].append(dict(application='fir7', version=version, top=f'fir7_{version}',
                                       sources=dependencies+[source]))
    box = config['bbox_half_open']
    manifest['roi_comparison'] = dict(
        kind=EXPERIMENT, methods=METHODS, bbox_half_open=box,
        original_comparison_bits=[9, 9],
        reduced_comparison_bits=[comparison_width(box[0], box[2]), comparison_width(box[1], box[3])],
        position_register_bits=dict(x=9, y=9, active=1), boundary_register_bits=0,
        frozen_file_sha256=digest(output/'frozen.json'),
        invariants='identical FIR datapath, constants, counter, handshake, ROI and frozen configuration',
        validity_domain='coordinates 0..319; reset/frame_start/accepted-input protocol retained')
    if suite == 'position':
        manifest['roi_comparison'] = dict(
            kind=POSITION_EXPERIMENT, methods=methods, bbox_half_open=box,
            effective_bbox_half_open=effective_box(profile, box),
            declared_state_bits=dict(original=19, binary_events=21, lfsr_events=21),
            boundary_register_bits=0, frozen_file_sha256=digest(output/'frozen.json'),
            lfsr=dict(bits=9, seed=1, period=511, used_positions=320,
                      recurrence='next={state[0]^state[4],state[8:1]}',
                      row_last_state=lfsr_states()[319],
                      encoding='offline constants only; no coordinate decoder or state ROM'),
            invariants='identical arithmetic, frozen configuration, ROI enables and handshake',
            scope='two complete position/event controllers; all new flags and detectors included')
    update_json(bundle/'manifest.json', manifest)
    if suite == 'range':
        print(f'FIR7 ROI comparison: {box}; reduced comparisons '
              f"{manifest['roi_comparison']['reduced_comparison_bits']}; position remains 9+9+1 bits")
    else:
        print(f'FIR7 position comparison: {box}; original=19 declared state bits; '
              'binary/LFSR events=21; mapped area is determined by DC')
    print(f'Experiment: {output}')
    return output


def verification_bench(config, *, methods=None, position=False):
    """A mathematical raster scoreboard, plus equality of all FIR outputs."""
    box = config['bbox_half_open']
    inputs = config['input_circuits']['fir7']['ir']['inputs']
    left, right = -min(p['dx'] for p in inputs), FRAME_SIDE-max(p['dx'] for p in inputs)
    top, bottom = -min(p['dy'] for p in inputs), FRAME_SIDE-max(p['dy'] for p in inputs)
    instances, checks = [], []
    methods = methods or METHODS
    for method, version in methods.items():
        instances.append(f'''wire ready_{method}; wire [7:0] pixel_{method};
fir7_{version} dut_{method}(.clk(clk),.rst_n(rst_n),.frame_start(frame_start),
 .in_valid(in_valid),.in_ready(ready_{method}),.samples(samples),.pixel(pixel_{method}));
''')
        if method == 'lfsr_events':
            coordinates = (f'dut_{method}.position.x_state !== lfsr_codes[ex] || '
                           f'dut_{method}.position.y_state !== lfsr_codes[ey]')
        elif method == 'binary_events':
            coordinates = f'dut_{method}.position.x !== ex || dut_{method}.position.y !== ey'
        else:
            coordinates = f'dut_{method}.x !== ex || dut_{method}.y !== ey'
        checks.append(f'''
 if(ready_{method} !== expected_ready || dut_{method}.active !== running ||
    {coordinates})
   $fatal(1,"{method}: position/handshake mismatch at %0d,%0d",ex,ey);
 if(dut_{method}.flip_enable !== expected_enable)
   $fatal(1,"{method}: ROI enable mismatch at %0d,%0d",ex,ey);
 if(pixel_{method} !== pixel_original)
   $fatal(1,"{method}: FIR output mismatch at %0d,%0d",ex,ey);
''')
    lfsr_declaration = ('''reg [8:0] lfsr_codes[0:319];
initial $readmemh("lfsr_codes.hex",lfsr_codes);
''' if position else '')
    # Exercise resets and restarts while the region flags are actually set.
    effective = effective_box(config['input_circuits']['fir7'], box)
    warmup = effective[1]*320+effective[0] if effective[2] > effective[0] else 700
    prefix = (f'''while(accepted<{warmup}) tick(1,0,1);
 tick(1,0,0); tick(1,0,0);
 tick(1,1,1); // restart while active, with ROI flags set when nonempty
 while(accepted<{warmup}) tick(1,0,1);
 tick(0,0,1); // asynchronous reset while active
''' if position else '''repeat(700) tick(1,0,(cycles%7)!=0);
 tick(1,1,1); // restart while active
 repeat(400) tick(1,0,(cycles%5)!=0);
 tick(0,0,1); // reset while active
''')
    edge_x = sorted({0,319,*[v for edge in (box[0],box[2],left,right)
                             for v in (edge-1,edge) if 0 <= v < 320]})
    edge_stalls = ' || '.join(f'ex=={v}' for v in edge_x)
    full_frame = (f'''while(accepted<102400) begin
  if(({edge_stalls}) && paused_at!=ey*320+ex) begin
   paused_at=ey*320+ex; tick(1,0,0); tick(1,0,0);
  end
  tick(1,0,(cycles%11)!=0);
 end
''' if position else 'while(accepted<102400) tick(1,0,(cycles%11)!=0);\n')
    return f'''module tb;
reg clk=0; always #5 clk=~clk;
reg rst_n=0,frame_start=0,in_valid=0;
reg [55:0] samples=0;
reg [31:0] prng=32'h1a2b3c4d;
reg running=0,expected_ready,expected_enable;
integer ex=0,ey=0,accepted=0,hits=0,cycles=0,j,paused_at=-1;
{lfsr_declaration}
{''.join(instances)}
task tick(input reset_value,input start_value,input valid_value);
begin
 @(negedge clk);
 rst_n=reset_value; frame_start=start_value; in_valid=valid_value;
 if(!rst_n) begin running=0; ex=0; ey=0; end
 // Refresh the window periodically; still check every accepted pixel and
 // every stalled cycle. This avoids needlessly resimulating the full
 // gate-level approximate arithmetic on every counter-only transition.
 if(cycles%32==0) for(j=0;j<7;j=j+1) begin
   prng={{prng[30:0],prng[31]^prng[21]^prng[1]^prng[0]}};
   samples[8*j +: 8]=prng[7:0];
 end
 #1;
 expected_ready=running && rst_n && !frame_start;
 expected_enable=expected_ready && in_valid &&
  ex>={left} && ex<{right} && ey>={top} && ey<{bottom} &&
  ex>={box[0]} && ex<{box[2]} && ey>={box[1]} && ey<{box[3]};
 {''.join(checks)}
 @(posedge clk);
 if(!rst_n) begin running=0; ex=0; ey=0; accepted=0; hits=0; end
 else if(frame_start) begin running=1; ex=0; ey=0; accepted=0; hits=0; end
 else if(expected_ready && in_valid) begin
  accepted=accepted+1; if(expected_enable) hits=hits+1;
  if(ex<319) ex=ex+1;
  else begin ex=0; if(ey<319) ey=ey+1; else running=0; end
 end
 #1; cycles=cycles+1;
 if(cycles>{360000 if position else 150000}) $fatal(1,"Raster timeout");
end
endtask
initial begin
 tick(0,0,0); tick(1,0,1); tick(1,1,1);
 {prefix}
 repeat(3) tick(1,0,1); // idle must not accept data
 tick(1,1,1);
 {full_frame}
 if(hits!={max(0,min(box[2],right)-max(box[0],left))*max(0,min(box[3],bottom)-max(box[1],top))})
  $fatal(1,"Incorrect complete-frame ROI count: %0d",hits);
 repeat(17) tick(1,0,1); // full frame must stop
 if(running || accepted!=102400) $fatal(1,"Frame did not stop");
 tick(1,1,1); repeat(350) tick(1,0,1);
 $display("PASS FIR7: 102400 pixels; {len(methods)} identical enables/outputs; stalls, restart, reset, frame end");
 $finish;
end
endmodule
'''


def predicate_bench(box):
    # Probe the actual emitted predicates at every legal coordinate pair,
    # independently of both the raster counters and the FIR computation.
    probes, checks = [], []
    for method in METHODS:
        declarations, condition = roi_logic(box, method)
        # Give each probe its own module scope for the temporary delta wires.
        probes.append(f'module probe_{method}(input wire [8:0] x,y, output wire hit);\n'
                      f'{declarations}assign hit=({condition});\nendmodule\n')
        checks.append(f'if(hit_{method} !== expected) $fatal(1,"{method}: predicate at %0d,%0d",i,j);')
    return ''.join(probes)+'''module probe_tb;
reg [8:0] x,y; integer i,j,hits=0; reg expected;
'''+''.join(f'wire hit_{m}; probe_{m} p_{m}(x,y,hit_{m});\n' for m in METHODS)+f'''
initial begin
 for(i=0;i<320;i=i+1) for(j=0;j<320;j=j+1) begin
  x=i; y=j; #1; expected=i>={box[0]} && i<{box[2]} && j>={box[1]} && j<{box[3]};
  {''.join(checks)}
  if(expected) hits=hits+1;
 end
 if(hits!={(box[2]-box[0])*(box[3]-box[1])}) $fatal(1,"ROI size changed");
 $display("PASS predicates: 102400 coordinates; identical half-open ROI"); $finish;
end
endmodule
'''


def verify(output):
    output = Path(output)
    bundle, manifest = load_experiment(output)
    methods = experiment_methods(manifest)
    position = manifest['roi_comparison']['kind'] == POSITION_EXPERIMENT
    config = read_json(output/'frozen.json')
    tools = {name: shutil.which(name) for name in ('iverilog', 'vvp')}
    if not all(tools.values()):
        raise ValueError('Install Icarus Verilog (iverilog and vvp) to verify before DC synthesis')
    work = output/'verification'
    work.mkdir(exist_ok=True)
    (work/'verification.json').unlink(missing_ok=True)
    box = config['bbox_half_open']
    if position:
        # Simulation scoreboard only; this file is NOT in DC_SOURCES.
        (work/'lfsr_codes.hex').write_text(''.join(f'{v:03x}\n' for v in lfsr_states()[:320]))
    else:
        (work/'predicates.sv').write_text(predicate_bench(box))
    (work/'fir_frame.sv').write_text(verification_bench(config, methods=methods, position=position))
    logs = []
    def run(command):
        process = subprocess.run(command, cwd=work, capture_output=True, text=True, timeout=180)
        logs.append('$ '+' '.join(map(str, command))+'\n'+process.stdout+process.stderr)
        (work/'verification.log').write_text('\n'.join(logs))
        if process.returncode:
            raise ValueError(f'Verification failed: {work/"verification.log"}')
        return process.stdout
    if not position:
        run([tools['iverilog'], '-g2012', '-s', 'probe_tb', '-o', 'predicates.out', 'predicates.sv'])
        print(run([tools['vvp'], 'predicates.out']), end='', flush=True)
    sources = list(dict.fromkeys(source for target in manifest['targets']
                   if target['version'] in methods.values() for source in target['sources']))
    run([tools['iverilog'], '-g2012', '-s', 'tb', '-o', 'fir_frame.out',
         *[str((bundle/source).resolve()) for source in sources], 'fir_frame.sv'])
    print(run([tools['vvp'], 'fir_frame.out']), end='', flush=True)
    report = dict(status='passed', coordinate_pairs=102400, complete_frame_pixels=102400,
                  methods=list(methods), manifest_sha256=digest(bundle/'manifest.json'),
                  checker_sha256=digest(Path(__file__)), bbox_half_open=box,
                  checks=['all FIR outputs and enables',
                          'independent accepted-input coordinate scoreboard', 'stalls',
                          'frame_start while active', 'reset while active', 'frame end and restart'])
    report['checks'].append('LFSR encoded position vs independent raster; boundary stalls; ROI-flag reset/restart'
                            if position else 'RTL predicate vs mathematical rectangle')
    update_json(work/'verification.json', report)
    return report


def summarize_roi(directory, manifest=None):
    directory = Path(directory)
    manifest = manifest or read_json(directory/'rtl_manifest.json')
    methods = experiment_methods(manifest)
    position = manifest['roi_comparison']['kind'] == POSITION_EXPERIMENT
    def metric(version, label='Total cell area', required=True):
        path = directory/f'fir7_{version}/area.rpt'
        match = re.search(rf'^\s*{re.escape(label)}:\s+([\d.eE+-]+)',
                          path.read_text(), re.MULTILINE)
        if match is None and not required:
            return ''
        if not match or not math.isfinite(value := float(match[1])) or value < 0 or (required and value == 0):
            raise ValueError(f'Invalid {label}: {path}')
        return value
    exact, baseline, original = metric('exact'), metric('baseline'), metric('processed')
    overhead = original-baseline
    rows = []
    for method, version in methods.items():
        total = metric(version)
        saved = original-total
        row = dict(method=method, exact_area=exact, baseline_area=baseline,
                         total_area=total, added_area=total-baseline,
                         added_percent=100*(total-baseline)/baseline,
                         saved_added_area=saved,
                         saved_added_percent=100*saved/overhead if overhead > 0 else '',
                         total_reduction_percent=100*saved/original,
                         combinational_area=metric(version, 'Combinational area', False),
                         sequential_area=metric(version, 'Noncombinational area', False))
        if position:
            base_comb = metric('baseline', 'Combinational area', False)
            base_seq = metric('baseline', 'Noncombinational area', False)
            row.update(
                baseline_combinational_area=base_comb, baseline_sequential_area=base_seq,
                added_combinational_area=(row['combinational_area']-base_comb
                    if row['combinational_area'] != '' and base_comb != '' else ''),
                added_sequential_area=(row['sequential_area']-base_seq
                    if row['sequential_area'] != '' and base_seq != '' else ''),
                declared_state_bits=manifest['roi_comparison']['declared_state_bits'][method])
        rows.append(row)
    path = directory/'area_summary.csv'
    with path.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(path.read_text(), end='')
    print(f'Area summary: {path}')
    return rows


def synthesize(output):
    output = Path(output).resolve()
    verify(output)  # Always recheck current RTL before launching DC.
    run = output/'dc'/datetime.now().strftime('run_%Y%m%d_%H%M%S_%f')
    env = dict(os.environ, DC_AREA_BUNDLE=str(output/'rtl_320'), DC_AREA_OUTPUT=str(run))
    subprocess.run(['bash', str(SCRIPTS/'run_dc_core_area.sh'), 'fir7'], env=env, check=True)
    shutil.copy2(output/'verification/verification.json', run/'verification.json')
    update_json(output/'latest_dc.json', dict(directory=str(run), area_summary=str(run/'area_summary.csv')))
    return run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('generate', 'check', 'dc', 'all'))
    parser.add_argument('--output', type=Path, required=True, help='New experiment directory, or existing for check/dc')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--roi-run', type=Path, help='Completed RC statistics; no image rerun needed')
    source.add_argument('--frozen', type=Path, help='Reuse an existing certified freeze containing FIR7')
    parser.add_argument('--threshold', type=int, choices=range(1, 101), default=90, metavar='1..100')
    parser.add_argument('--suite', choices=('range', 'position'), default='range',
                        help='Generation suite; check/dc detect it from the manifest')
    args = parser.parse_args()
    try:
        if args.action in ('generate', 'all'):
            generate(args.output, frozen=args.frozen, roi_run=args.roi_run, threshold=args.threshold,
                     suite=args.suite)
        if args.action == 'check':
            verify(args.output)
        if args.action in ('dc', 'all'):
            synthesize(args.output)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f'ERROR: {error}\n')


if __name__ == '__main__':
    main()
