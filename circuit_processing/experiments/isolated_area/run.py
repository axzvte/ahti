#!/usr/bin/env python3
"""Measure mapped added blocks separately from integrated net area changes."""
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
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT/'hardware/scripts'), str(ROOT/'scripts')]
import fixed_roi_pipeline as pipeline
import position_experiment as position
from generate_rtl import generate_bundle
from rtl_roi_events import emit_event_position, event_control, lfsr_states

APPS = ('dct_shared', 'fir16', 'fft8', 'matmul2', 'conv3')
BOX = [129, 140, 188, 199]
KIND = 'mapped_added_blocks_v1'


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    path = Path(path)
    temporary = path.with_suffix(path.suffix+'.tmp')
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False)+'\n', encoding='utf-8')
    temporary.replace(path)


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f'RTL partition contract changed; expected one occurrence: {old[:100]}')
    return text.replace(old, new, 1)


def control_rtl(app, geometry, position_module):
    """Only new state/gates; DCT's existing scheduler supplies busy and phase."""
    position_module += '_inside'
    scheduled = app == 'dct_shared'
    ports = ', input wire busy, input wire [3:0] phase' if scheduled else ''
    ready = 'active && rst_n && !frame_start'+(' && !busy' if scheduled else '')
    capture = f'''reg block_inside;
always @(posedge clk or negedge rst_n) begin
 if(!rst_n) block_inside<=0;
 else if(frame_start) block_inside<=0;
 else if(accept) block_inside<=roi_inside;
end
assign flip_enable=busy && block_inside && phase==4'd{geometry.get('flip_phase', 0)};
''' if scheduled else 'assign flip_enable=accept && roi_inside;\n'
    return emit_event_position(geometry['bounds'], lfsr=True,
        side_x=geometry['side'][0], side_y=geometry['side'][1], module=position_module)+f'''
module added_control_{app}(
 input wire clk,rst_n,frame_start,in_valid{ports},
 output wire in_ready,flip_enable
);
wire accept=in_valid && in_ready;
wire active,roi_inside;
{position_module} position(.clk(clk),.rst_n(rst_n),.frame_start(frame_start),
 .advance(accept),.active(active),.roi_inside(roi_inside));
assign in_ready={ready};
{capture}endmodule
'''


FLIP_RTL = '''// One real output-bit XOR; other word bits stay in the original core.
module added_bit_flip(input wire raw_bit,enable,output wire changed_bit);
assign changed_bit=raw_bit ^ enable;
endmodule
'''


def partition(app, text, geometry, position_module):
    """Strict extraction of existing logic, without changing arithmetic/widths."""
    if app == 'dct_shared':
        text = replace_once(text, 'reg busy,block_inside;', 'reg busy;')
        # The reset and frame-start clauses each reset the captured ROI flag.
        if text.count('block_inside<=0;') != 2:
            raise ValueError('DCT reset/capture contract changed')
        text = text.replace('block_inside<=0;', '')
        text = replace_once(text, '   block_inside<=roi_inside;\n', '')
        old = f'''wire active,roi_inside;
{position_module} position(.clk(clk),.rst_n(rst_n),.frame_start(frame_start),
 .advance(accept),.active(active),.roi_inside(roi_inside));
assign in_ready=active && !busy && !frame_start && rst_n;
wire flip_enable=busy && block_inside && phase==4'd{geometry['flip_phase']};
'''
    else:
        old = event_control(lfsr=True, module=position_module)
    ports = ',.busy(busy),.phase(phase)' if app == 'dct_shared' else ''
    new = f'''wire flip_enable;
added_control_{app} added_control(.clk(clk),.rst_n(rst_n),.frame_start(frame_start),
 .in_valid(in_valid),.in_ready(in_ready),.flip_enable(flip_enable){ports});
'''
    text = replace_once(text, old, new)
    pattern = (r"wire signed \[(\d+):0\] (\w+) = (\w+)_raw \^ "
               r"\(flip_enable \? (\d+)'sd(\d+) : (\d+)'sd0\);")
    matches = list(re.finditer(pattern, text))
    if len(matches) != 1:
        raise ValueError('Expected exactly one selected bit-flip expression')
    match = matches[0]
    high, name, raw, width, mask, zero_width = match.groups()
    high, width, mask = int(high), int(width), int(mask)
    if width != high+1 or int(zero_width) != width or mask <= 0 or mask & (mask-1) or raw != name:
        raise ValueError('Invalid selected XOR width/mask')
    bit = mask.bit_length()-1
    result = f'wire signed [{high}:0] {name};\n'
    result += f'added_bit_flip added_flip(.raw_bit({name}_raw[{bit}]),.enable(flip_enable),.changed_bit({name}[{bit}]));\n'
    if bit < high:
        result += f'assign {name}[{high}:{bit+1}]={name}_raw[{high}:{bit+1}];\n'
    if bit:
        result += f'assign {name}[{bit-1}:0]={name}_raw[{bit-1}:0];\n'
    return text[:match.start()]+result+text[match.end():]


def rename(text, app, version):
    return re.sub(rf'\b{app}_processed(_core)?\b',
                  lambda m:f'{app}_{version}'+(m[1] or ''), text)


def generate(output, frozen, applications=APPS):
    output, frozen = Path(output).resolve(), Path(frozen).resolve()
    config = pipeline.read_json(frozen)
    pipeline.check_frozen(config)
    if config['bbox_half_open'] != BOX:
        raise ValueError(f'This experiment requires the existing 90% rectangle {BOX}')
    if not applications or not set(applications) <= set(APPS):
        raise ValueError('Select supplied five-app applications')
    output.mkdir(parents=True, exist_ok=False)
    save(output/'frozen.json', config)
    bundle = output/'rtl_320'
    generate_bundle(bundle, config, applications=applications)
    original = pipeline.read_json(bundle/'manifest.json')
    # Keep the ordinary generator outputs as provenance; select only required targets.
    jobs, geometries = [], {}
    sha = dict(original['sha256'])

    def write(relative, text):
        path = bundle/relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        sha[relative] = digest(path)
        return relative

    def job(key, top, sources, deps=(), protected=()):
        jobs.append(dict(key=key, top=top, sources=sources, deps=list(deps), protected=list(protected)))

    flip = write('rtl/added/bit_flip.sv', FLIP_RTL)
    job('added_bit_flip', 'added_bit_flip', [flip])
    for app in applications:
        profile, plan = config['input_circuits'][app], config['circuits'][app]
        g = geometries[app] = position.geometry(app, profile, plan, BOX)
        module = f'pos_{app}_isolated'
        ctrl = write(f'rtl/added/{app}.sv', control_rtl(app, g, module))
        ctrl_name = f'added_control_{app}'
        job(ctrl_name, ctrl_name, [ctrl])
        ordinary_pos = write(f'rtl/normal/{app}_position.sv', emit_event_position(g['bounds'],
            lfsr=True, side_x=g['side'][0], side_y=g['side'][1], module=module))
        base = next(t for t in original['targets'] if (t['application'], t['version']) == (app, 'baseline'))
        job(f'{app}_baseline', base['top'], base['sources'])
        for mode in ('flip', 'final'):
            selected = plan if mode == 'final' else plan | dict(exact_nodes=[], unit_replacements=[])
            text = position.emit_variant(app, profile, selected, BOX, module, lfsr=True)
            normal = write(f'rtl/normal/{app}_{mode}.sv', rename(text, app, f'normal_{mode}'))
            job(f'{app}_normal_{mode}', f'{app}_normal_{mode}',
                ['rtl/common/evoapprox_units.sv', ordinary_pos, normal])
            part = write(f'rtl/partition/{app}_{mode}.sv',
                         rename(partition(app, text, g, module), app, f'partition_{mode}'))
            job(f'{app}_locked_{mode}', f'{app}_partition_{mode}',
                ['rtl/common/evoapprox_units.sv', part],
                deps=('added_bit_flip', ctrl_name), protected=('added_bit_flip', ctrl_name))
    manifest = dict(schema=1, kind=KIND, jobs=jobs, sha256=sha, applications=geometries,
        frozen_sha256=digest(output/'frozen.json'), original_manifest=original,
        scope='mapped additional control + one output-bit XOR; excludes pre-existing scheduler/data/window buffers; '
              'arithmetic replacements are in the original core and reported as a separate integrated net change',
        implementation_sha256={str(p.relative_to(ROOT)):digest(p) for p in
            [Path(__file__), HERE/'synth.tcl', *sorted((ROOT/'hardware/scripts').glob('*.py'))]})
    save(output/'manifest.json', manifest)
    print(f'Prepared {len(jobs)} DC jobs: {output}', flush=True)


def load(output):
    output = Path(output).resolve()
    manifest = pipeline.read_json(output/'manifest.json')
    if manifest.get('kind') != KIND or digest(output/'frozen.json') != manifest['frozen_sha256']:
        raise ValueError('Not an intact isolated-area experiment')
    for relative, expected in manifest['sha256'].items():
        if digest(output/'rtl_320'/relative) != expected:
            raise ValueError(f'Generated RTL changed: {relative}')
    for relative, expected in manifest['implementation_sha256'].items():
        if digest(ROOT/relative) != expected:
            raise ValueError(f'Experiment implementation changed: {relative}; prepare a new output')
    pipeline.check_frozen(pipeline.read_json(output/'frozen.json'))
    return output, manifest


def bench(app, g, mode):
    text = position.bench(app, g)
    for method, version in position.METHODS.items():
        top = f'{app}_normal_{mode}' if method == 'original' else f'{app}_partition_{mode}'
        text = replace_once(text, f'{app}_{version} dut_{method}', f'{top} dut_{method}')
        base = f'dut_{method}'
        path = base+'.position' if method == 'original' else base+'.added_control.position'
        old = (f'{base}.x !== ex || {base}.y !== ey' if method == 'original' else
               f'{base}.position.x !== ex || {base}.position.y !== ey' if method == 'binary_events' else
               f'{base}.position.x_state !== codes_x[ex] || {base}.position.y_state !== codes_y[ey]')
        text = replace_once(text, old, f'{path}.x_state !== codes_x[ex] || {path}.y_state !== codes_y[ey]')
        text = replace_once(text, base+'.active !== running', path+'.active !== running')
        if app == 'dct_shared' and method != 'original':
            text = replace_once(text, base+'.block_inside !== captured_roi',
                                base+'.added_control.block_inside !== captured_roi')
    return text


def verify(output):
    output, m = load(output)
    receipt = output/'verification/verification.json'
    identity = digest(output/'manifest.json')
    if receipt.exists() and (old := pipeline.read_json(receipt)).get('manifest_sha256') == identity and old.get('status') == 'passed':
        return old
    tools = {name:shutil.which(name) for name in ('iverilog', 'vvp')}
    if not all(tools.values()):
        raise ValueError('Install Icarus Verilog (iverilog/vvp) before synthesis')
    records = {}
    by_key = {j['key']:j for j in m['jobs']}
    for app, g in m['applications'].items():
        for mode in ('flip', 'final'):
            work = output/'verification'/app/mode
            work.mkdir(parents=True, exist_ok=True)
            for axis, width, side in zip(('x','y'), g['widths'], g['side']):
                (work/f'codes_{axis}.hex').write_text(''.join(f'{v:x}\n' for v in lfsr_states(width)[:side]))
            (work/'tb.sv').write_text(bench(app, g, mode))
            keys = [f'{app}_normal_{mode}', f'{app}_locked_{mode}', 'added_bit_flip', f'added_control_{app}']
            sources = list(dict.fromkeys(s for key in keys for s in by_key[key]['sources']))
            commands = [[tools['iverilog'], '-g2012', '-s', 'tb', '-o', 'tb.out',
                         *[str(output/'rtl_320'/s) for s in sources], 'tb.sv'], [tools['vvp'], 'tb.out']]
            print(f'Verifying actual {app}/{mode} arithmetic and protocol over full frame', flush=True)
            with (work/'verification.log').open('w') as log:
                for command in commands:
                    result = subprocess.run(command, cwd=work, stdout=log, stderr=subprocess.STDOUT, timeout=1800)
                    if result.returncode:
                        raise ValueError(f'RTL verification failed: {work/"verification.log"}')
            records[f'{app}_{mode}'] = dict(status='passed', accepted_samples=g['accepted_samples'],
                checks='actual outputs, selected flip enable, all position states, ROI capture, stalls, restart/reset and frame end')
    result = dict(status='passed', manifest_sha256=identity, applications=records)
    save(receipt, result)
    return result


def number(name, default, positive=False):
    value = float(os.environ.get(name, default))
    if not math.isfinite(value) or (value <= 0 if positive else value < 0):
        raise ValueError(f'Invalid {name}')
    return value


def dc(output):
    output, m = load(output)
    verify(output)
    library = Path(os.environ.get('DC_LIB', str(Path.home()/'techlib/nangate45/stdcells.db'))).resolve()
    launcher = Path(os.path.abspath(os.environ.get('DC_SHELL', str(Path.home()/'Synopsys/dc2016/bin/dc_shell'))))
    if not library.is_file() or not launcher.is_file():
        raise ValueError('Set DC_LIB and DC_SHELL to readable library/launcher files')
    settings = dict(period=number('DC_PERIOD', '10', True), drive=number('DC_DRIVE', '0'),
                    load=number('DC_LOAD', '0'), delay_fraction=0.1)
    run = output/'dc'/('run_'+datetime.now(ZoneInfo('Asia/Shanghai')).strftime('%Y%m%d_%H%M%S_%f'))
    run.mkdir(parents=True)
    shutil.copy2(output/'manifest.json', run/'manifest.json')
    shutil.copy2(output/'verification/verification.json', run/'verification.json')
    metadata = dict(library=str(library), library_sha256=digest(library), launcher=str(launcher),
        constraints=settings, units='library time/capacitance/resistance units: see each units.rpt',
        metric='mapped Total cell area, not layout or die area', scope=m['scope'],
        strategy='optimize/map added blocks internally first; load DDC and protect mapped instances before top compile')
    save(run/'dc_metadata.json', metadata)
    by_key = {j['key']:j for j in m['jobs']}
    for j in m['jobs']:
        work = run/j['key']
        work.mkdir()
        sources = [str(output/'rtl_320'/s) for s in j['sources']]
        dependencies = [str(run/key/'mapped.ddc') for key in j['deps']]
        if any('\n' in p or '\r' in p for p in [*sources, *dependencies]):
            raise ValueError('DC source paths cannot contain newlines')
        env = dict(os.environ, DC_LIB=str(library), DC_TOP=j['top'], DC_SOURCES='\n'.join(sources),
            DC_DEPS='\n'.join(dependencies), DC_PROTECT='\n'.join(j['protected']),
            DC_OUT=str(work), DC_PERIOD=str(settings['period']), DC_DRIVE=str(settings['drive']),
            DC_LOAD=str(settings['load']), DC_FLATTEN_ADDED=str(int(j['key'].startswith('added_'))))
        compat = os.environ.get('DC_COMPAT_LIB', str(Path.home()/'synopsys-compat/lib'))
        env['LD_LIBRARY_PATH'] = compat+(':'+env['LD_LIBRARY_PATH'] if env.get('LD_LIBRARY_PATH') else '')
        print(f'Synthesizing {j["key"]}', flush=True)
        with (work/'dc.log').open('w') as log:
            result = subprocess.run(['bash', str(launcher), '-f', str(HERE/'synth.tcl')],
                                    cwd=work, env=env, stdout=log, stderr=subprocess.STDOUT)
        if result.returncode:
            raise ValueError(f'DC failed; inspect {work/"dc.log"}. Previous outputs are retained.')
        for name in ('area.rpt', 'timing.rpt', 'constraints.rpt', 'units.rpt', 'mapped.ddc',
                     'mapped.v', 'cells.tsv', 'protected_before.tsv', 'protected_after.tsv', 'timing_status.txt'):
            if not (work/name).is_file() or not (work/name).stat().st_size:
                raise ValueError(f'DC did not produce {work/name}; inspect dc.log')
        # Both reference identity and leaf cells/area must survive integration.
        for dep in j['deps']:
            if by_key[dep]['top'] not in j['protected']:
                raise ValueError('Mapped dependency lacks preservation request')
    summarize(output, run)
    hashes = {str(p.relative_to(run)):digest(p) for p in sorted(run.rglob('*')) if p.is_file()}
    save(run/'checksums.json', hashes)
    save(output/'dc_latest.json', dict(directory=str(run), manifest_sha256=digest(output/'manifest.json'),
        checksums_sha256=digest(run/'checksums.json')))
    print(f'Results: {run}', flush=True)


def cell_table(path):
    with Path(path).open() as stream:
        rows = list(csv.DictReader(stream, delimiter='\t'))
    if not rows or any(not math.isfinite(float(r['area'])) or float(r['area']) <= 0 for r in rows):
        raise ValueError(f'Empty/invalid mapped leaf-cell table: {path}')
    return sorted((r['name'], r['reference'], float(r['area'])) for r in rows)


def area(path):
    match = re.search(r'^\s*Total cell area:\s+([\d.eE+-]+)', Path(path).read_text(), re.MULTILINE)
    if not match or not math.isfinite(value := float(match[1])) or value <= 0:
        raise ValueError(f'Invalid mapped area: {path}')
    return value


def csv_save(path, rows):
    with Path(path).open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def summarize(output, run):
    output, m = load(output)
    run = Path(run)
    if pipeline.read_json(run/'manifest.json') != m or pipeline.read_json(run/'verification.json').get('status') != 'passed':
        raise ValueError('DC/verified RTL manifests do not match')
    rows, block_rows = [], []
    areas, timing = {}, {}
    for j in m['jobs']:
        key = j['key']
        areas[key] = area(run/key/'area.rpt')
        cells = cell_table(run/key/'cells.tsv')
        if not math.isclose(sum(c[2] for c in cells), areas[key], rel_tol=1e-5, abs_tol=.002):
            raise ValueError(f'Cell inventory does not sum to report_area: {key}')
        timing[key] = (run/key/'timing_status.txt').read_text().strip()
        if not (timing[key].startswith('slack=') or timing[key] == 'no_constrained_path'):
            raise ValueError(f'Invalid timing status: {key}')
        before, after = run/key/'protected_before.tsv', run/key/'protected_after.tsv'
        if before.read_bytes() != after.read_bytes():
            raise ValueError(f'Mapped protected block changed during top compile: {key}')
        if j['protected']:
            with after.open() as stream:
                protected = list(csv.DictReader(stream, delimiter='\t'))
            for reference in j['protected']:
                instances = {r['instance'] for r in protected if r['block'] == reference}
                if len(instances) != 1:
                    raise ValueError(f'Expected exactly one used {reference} instance in {key}')
                observed = sorted((r['name'], r['reference'], float(r['area'])) for r in protected if r['block'] == reference)
                expected = cell_table(run/reference/'cells.tsv')
                if observed != expected:
                    raise ValueError(f'Integrated block differs from standalone mapped block: {key}/{reference}')
        if key.startswith('added_'):
            block_rows.append(dict(block=key, mapped_area=areas[key], leaf_cells=len(cells), timing=timing[key]))
    for app in m['applications']:
        base, nf, np, lf, lp = (areas[f'{app}_{version}'] for version in
                               ('baseline','normal_flip','normal_final','locked_flip','locked_final'))
        ctrl, xor = areas[f'added_control_{app}'], areas['added_bit_flip']
        added = ctrl+xor
        row = dict(application=app, baseline_area=base, added_control_area=ctrl, added_xor_area=xor,
            added_blocks_area=added, added_blocks_percent=100*added/base,
            normal_flip_area=nf, normal_final_area=np, normal_net_change=np-base,
            normal_net_percent=100*(np-base)/base,
            locked_flip_area=lf, locked_final_area=lp,
            locked_net_change=lp-base, locked_net_percent=100*(lp-base)/base,
            flip_context_change=lf-base-added, replacement_net_change=lp-lf,
            preservation_effect=lp-np,
            timing_status='; '.join(f'{v}:{timing[f"{app}_{v}"]}' for v in
                                   ('baseline','normal_flip','normal_final','locked_flip','locked_final')))
        rows.append(row)
    csv_save(run/'area_summary.csv', rows)
    csv_save(run/'added_blocks.csv', block_rows)
    result = dict(schema=1, metric='mapped standard-cell area in library area units',
        interpretation='added_blocks_area measures preserved module cost; net changes can be negative; '
          'locked_net_change = added_blocks_area + flip_context_change + replacement_net_change; '
          'replacement_net_change is a whole-core integration difference, not a sum of isolated IP costs; '
          'separate-boundary synthesis can add cost and is not a lower bound or physical layout area',
        timing='slack is recorded, not assumed to pass; inspect timing.rpt/constraints.rpt before comparing at a common constraint',
        metadata=pipeline.read_json(run/'dc_metadata.json'), applications=rows, added_blocks=block_rows)
    save(run/'report.json', result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('all','prepare','verify','dc','report'))
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--frozen', type=Path)
    parser.add_argument('--application', action='append', choices=APPS)
    args = parser.parse_args()
    if args.action in ('all','prepare'):
        if args.frozen is None:
            parser.error('--frozen is required for prepare/all; use the existing 200-image run/frozen.json')
        generate(args.output, args.frozen, tuple(args.application or APPS))
    if args.action == 'verify':
        verify(args.output)
    if args.action in ('all','dc'):
        dc(args.output)
    if args.action == 'report':
        output, _ = load(args.output)
        pointer = pipeline.read_json(output/'dc_latest.json')
        run = Path(pointer['directory'])
        if digest(run/'checksums.json') != pointer['checksums_sha256']:
            raise ValueError('DC checksums changed')
        for name, expected in pipeline.read_json(run/'checksums.json').items():
            if digest(run/name) != expected:
                raise ValueError(f'DC output changed: {name}')
        summarize(output, run)
        print(run/'area_summary.csv')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        sys.exit(1)
