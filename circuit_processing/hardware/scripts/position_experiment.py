#!/usr/bin/env python3
"""Original/binary-event/LFSR-event position comparison for the supplied apps."""
import argparse
import csv
from datetime import datetime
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
from generate_rtl import generate_bundle, PROFILES
from fir_roi_experiment import digest, update_json
from rtl_area import emit_area_stencil, emit_area_square_tile
from rtl_fft import emit_fft8
from rtl_shared_dct import emit_shared_dct
from rtl_shared_dwt import emit_shared_dwt, DWT_LATENCY
from rtl_roi_events import (effective_box, emit_event_position, event_control,
                            lfsr_states, LFSR_TAPS)

KIND = 'applications_position_comparison_v1'
METHODS = dict(original='processed', binary_events='roi_binary_events', lfsr_events='roi_lfsr_events')
DEFAULT_APPS = [app for app in PROFILES if app != 'fir7']


def select_apps(applications=None):
    if applications is None:
        return DEFAULT_APPS.copy()
    if applications == ['all']:
        return list(PROFILES)
    reverse = {name: app for app, name in PROFILES.items()}
    result = []
    for name in applications:
        app = reverse.get(name, name)
        if app not in PROFILES:
            raise ValueError(f'Unknown application: {name}')
        if app not in result:
            result.append(app)
    if not result:
        raise ValueError('Select at least one application')
    return result


def geometry(app, profile, plan, box):
    sequential = app in ('dct_shared', 'dwt97_shared')
    sx, sy = ((8,8) if sequential else (8,1) if app == 'fft8'
              else (2,2) if app == 'matmul2' else (1,1))
    if (sx,sy) == (1,1):
        bounds = effective_box(profile,box)
    else:
        bounds = [(box[0]+sx-1)//sx, (box[1]+sy-1)//sy, box[2]//sx, box[3]//sy]
        if bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
            bounds = [0,0,0,0]
    side_x, side_y = 320//sx, 320//sy
    wx, wy = (side_x-1).bit_length(), (side_y-1).bit_length()
    base_bits = wx+wy+1+int(sequential)
    g = dict(step=[sx,sy], side=[side_x,side_y], widths=[wx,wy], bounds=bounds,
             accepted_samples=side_x*side_y, sequential=sequential,
             input_bits=8*len(profile['ir']['inputs']),
             output_bits=2048 if app == 'dct_shared' else 512 if app in ('fft8','dwt97_shared')
                         else 32 if app == 'matmul2' else 8,
             output_port='coefficients' if app in ('dct_shared','fft8') else
                         'pixels' if app in ('dwt97_shared','matmul2') else 'pixel',
             latency=16 if app == 'dct_shared' else DWT_LATENCY if app == 'dwt97_shared' else 0,
             declared_state_bits=dict(original=base_bits,binary_events=base_bits+2,lfsr_events=base_bits+2))
    if app == 'dct_shared':
        marked = [op for op in profile['ir']['operations'] if 'unit_node' in op]
        g['flip_phase'] = next(i for i,op in enumerate(marked) if op['id'] == plan['node'])//32
    if app == 'dwt97_shared':
        sites = [op['id'] for op in profile['ir']['operations'] if op.get('unit_node') == plan['unit_node']]
        g.update(flip_line=sites.index(plan['node']), flip_lane=(plan['unit_node']-64)//2)
    return g


def emit_variant(app,profile,plan,box,module,*,lfsr):
    if app in ('dct_shared','dwt97_shared'):
        # accept is already declared by the original scheduler. Capture the
        # current region flag BEFORE its position advances to the next block.
        position = f'''wire active,roi_inside;
{module} position(.clk(clk),.rst_n(rst_n),.frame_start(frame_start),
 .advance(accept),.active(active),.roi_inside(roi_inside));
'''
        emitter = emit_shared_dct if app == 'dct_shared' else emit_shared_dwt
        return emitter(ROOT,profile,plan,'processed',box,
                       position_logic=position,roi_condition='roi_inside')
    control = event_control(lfsr=lfsr,module=module)
    if app == 'fft8':
        return emit_fft8(ROOT,profile,plan,'processed',box,control_logic=control)
    emitter = emit_area_square_tile if app == 'matmul2' else emit_area_stencil
    return emitter(profile,plan,app,'processed',box,control_logic=control)


def generate(output,*,roi_run=None,frozen=None,threshold=90,applications=None):
    apps = select_apps(applications)
    output = Path(output).resolve()
    if output.exists():
        raise ValueError(f'Use a new experiment output: {output}')
    if frozen is None and roi_run is None:
        raise ValueError('Supply --roi-run or --frozen')
    output.mkdir(parents=True)
    if frozen is not None:
        config = read_json(frozen)
        write_json(output/'frozen.json',config)
    else:
        freeze(SimpleNamespace(roi_run=Path(roi_run),threshold=threshold,baseline='original',reference=None,
            circuit=[ROOT/f'configs/circuits/{PROFILES[a]}.json' for a in apps],min_bit=4,
            max_evaluations=512,max_candidates=128,output=output/'frozen.json'))
        config = read_json(output/'frozen.json')
    bundle = output/'rtl_320'
    generate_bundle(bundle,config,include_exact=True,applications=apps)
    manifest = read_json(bundle/'manifest.json')
    geometries = {}
    for app in apps:
        profile, plan = config['input_circuits'][PROFILES[app]],config['circuits'][PROFILES[app]]
        g = geometries[app] = geometry(app,profile,plan,config['bbox_half_open'])
        for method, version in list(METHODS.items())[1:]:
            module = f'pos_{app}_{version}'
            controller = f'rtl/common/{module}.sv'
            (bundle/controller).write_text(emit_event_position(g['bounds'],lfsr=method=='lfsr_events',
                side_x=g['side'][0],side_y=g['side'][1],module=module),encoding='utf-8')
            source = f'rtl/{app}/{version}.sv'
            text = emit_variant(app,profile,plan,config['bbox_half_open'],module,lfsr=method=='lfsr_events')
            text = re.sub(rf'\b{app}_processed(_core)?\b',
                lambda match: f'{app}_{version}'+(match[1] or ''),text)
            (bundle/source).write_text(text,encoding='utf-8')
            for path in (controller,source):
                manifest['sha256'][path] = digest(bundle/path)
            manifest['targets'].append(dict(application=app,version=version,top=f'{app}_{version}',
                sources=['rtl/common/evoapprox_units.sv',controller,source]))
        print(f'{app}: grid={g["side"]}, effective bounds={g["bounds"]}, '
              f'declared position/control bits={g["declared_state_bits"]}',flush=True)
    manifest['position_comparison'] = dict(kind=KIND,methods=METHODS,applications=geometries,
        bbox_half_open=config['bbox_half_open'],frozen_file_sha256=digest(output/'frozen.json'),
        lfsr_taps=LFSR_TAPS,scope='unchanged arithmetic, sample protocol, scheduler and captured block ROI; '
        'all new state/detector logic included; state codes computed offline, without ROM/coordinate decoder')
    update_json(bundle/'manifest.json',manifest)
    print(f'Position comparison targets: {len(manifest["targets"])}',flush=True)
    print(f'Experiment: {output}',flush=True)
    return output


def load_experiment(output):
    output = Path(output).resolve()
    bundle = output/'rtl_320'
    manifest = read_json(bundle/'manifest.json')
    meta = manifest.get('position_comparison',{})
    if meta.get('kind') != KIND:
        raise ValueError('Not an applications position experiment')
    for source,expected in manifest['sha256'].items():
        if digest(bundle/source) != expected:
            raise ValueError(f'Generated RTL changed: {source}')
    if digest(output/'frozen.json') != meta['frozen_file_sha256']:
        raise ValueError('Frozen configuration changed')
    return bundle,manifest


def bench(app,g):
    nx,ny = g['side']
    wx,wy = g['widths']
    left,top,right,bottom = g['bounds']
    seq = g['sequential']
    instances,checks = [],[]
    ready_condition = ('!dut_original.busy' if app == 'dct_shared' else
                       'dut_original.state==0' if app == 'dwt97_shared' else "1'b1")
    if app == 'dct_shared':
        enable = f"captured_roi && dut_original.busy && dut_original.phase==4'd{g['flip_phase']}"
    elif app == 'dwt97_shared':
        enable = (f"captured_roi && dut_original.final_predict && dut_original.line==3'd{g['flip_line']} "
                  f"&& dut_original.lane==2'd{g['flip_lane']}")
    else:
        enable = 'accept_now && expected_roi'
    for method,version in METHODS.items():
        instances.append(f'''wire ready_{method}; wire [{g['output_bits']-1}:0] result_{method};
'''+(f'wire valid_{method};\n' if seq else '')+f'''{app}_{version} dut_{method}(
 .clk(clk),.rst_n(rst_n),.frame_start(frame_start),.in_valid(in_valid),.in_ready(ready_{method}),
'''+(f' .out_valid(valid_{method}),\n' if seq else '')+f''' .samples(samples),.{g['output_port']}(result_{method}));
''')
        if method == 'original':
            coords = 'dut_original.x !== ex || dut_original.y !== ey'
        elif method == 'binary_events':
            coords = f'dut_{method}.position.x !== ex || dut_{method}.position.y !== ey'
        else:
            coords = (f'dut_{method}.position.x_state !== codes_x[ex] || '
                      f'dut_{method}.position.y_state !== codes_y[ey]')
        checks.append(f'''if(ready_{method} !== expected_ready || dut_{method}.active !== running || {coords})
 $fatal(1,"{app}/{method}: position or ready at %0d,%0d cycle %0d",ex,ey,cycles);
if(dut_{method}.{'flip_site' if app=='dwt97_shared' else 'flip_enable'} !== expected_enable)
 $fatal(1,"{app}/{method}: enable at %0d,%0d cycle %0d",ex,ey,cycles);
''')
        if seq:
            flag = 'block_inside' if app == 'dct_shared' else 'flip_tile'
            checks.append(f'''if(dut_{method}.{flag} !== captured_roi || valid_{method} !== valid_original)
 $fatal(1,"{app}/{method}: block capture or out_valid at cycle %0d",cycles);
if(valid_original && result_{method} !== result_original)
 $fatal(1,"{app}/{method}: block output at cycle %0d",cycles);
''')
        else:
            checks.append(f'''if(result_{method} !== result_original)
 $fatal(1,"{app}/{method}: output at %0d,%0d",ex,ey);
''')
    edges = sorted({0,nx-1,*[v for edge in (left,right) for v in (edge-1,edge) if 0<=v<nx]})
    pause_condition = ' || '.join(f'ex=={v}' for v in edges)
    completed_update = ('''if(valid_original && rst_n && !frame_start) begin
 if(^result_original===1'bx) $fatal(1,"Unknown valid block output");
 completed=completed+1;
end
''' if seq else '''if(accept_now && ^result_original===1'bx) $fatal(1,"Unknown accepted output");
''')
    cases = g.get('block_cases')
    seek_task = ''
    if cases:
        assignments = []
        for method in METHODS:
            base = f'dut_{method}.position'
            if method == 'lfsr_events':
                assignments.append(f'{base}.x_state=codes_x[xx]; {base}.y_state=codes_y[yy];')
            else:
                assignments.append(f'{base}.x=xx; {base}.y=yy;')
            if method != 'original':
                assignments.append(f'{base}.inside_x=(xx>={left} && xx<{right}); '
                                   f'{base}.inside_y=(yy>={top} && yy<{bottom});')
        # Warm-start only at valid position states; full-frame reachability and
        # flag transitions are checked independently with the complete schedule.
        seek_task = f'''task seek(input integer xx,input integer yy);
begin
 @(negedge clk); frame_start=0; in_valid=0;
 {''.join(assignments)}
 ex=xx; ey=yy; accepted=0; completed=0; roi_count=0;
 #1;
end
endtask
'''
        scenario = ''.join(f'''tick(1,1,1); seek({cx},{cy});
 tick(1,0,0); tick(1,0,0); tick(1,0,1);
 while(completed<1) tick(1,0,0);
 if(accepted!=1 || roi_count!={int(left<=cx<right and top<=cy<bottom)})
  $fatal(1,"Real block ROI capture mismatch");
''' for cx,cy in cases)
        result_message = f'PASS {app}: {len(cases)} real-IP boundary block cases; 3 identical enables/outputs'
    else:
        scenario = f'''while(accepted<{g['accepted_samples']}) begin
  if(({pause_condition}) && paused_at!=ey*{nx}+ex) begin
   paused_at=ey*{nx}+ex; tick(1,0,0); tick(1,0,0);
  end
  tick(1,0,cycles%11!=0);
 end
 while(completed<{g['accepted_samples']}) tick(1,0,0);
 if(roi_count!={(right-left)*(bottom-top)}) $fatal(1,"{app}: ROI count %0d",roi_count);
 repeat(4) tick(1,0,1);
 if(running || accepted!={g['accepted_samples']}) $fatal(1,"{app}: frame did not stop");
 tick(1,1,1); tick(1,0,1); repeat(2) tick(1,0,0);
'''
        result_message = (f'PASS {app}: {g["accepted_samples"]} accepted samples; full frame; '
                          '3 identical enables/outputs; protocol and block capture')
    initial_samples = (f"{g['input_bits']}'h"+'80'*(g['input_bits']//8)
                       if g.get('constant_samples') else '0')
    return f'''module tb;
reg clk=0; always #5 clk=~clk;
reg rst_n=0,frame_start=0,in_valid=0,running=0,captured_roi=0;
reg [{g['input_bits']-1}:0] samples={initial_samples};
reg [31:0] prng=32'h37a1c8d5;
reg expected_ready,expected_roi,expected_enable,accept_now;
reg [{wx-1}:0] codes_x[0:{nx-1}]; reg [{wy-1}:0] codes_y[0:{ny-1}];
integer ex=0,ey=0,accepted=0,completed=0,roi_count=0,cycles=0,j,paused_at=-1;
{''.join(instances)}
task tick(input reset_value,input start_value,input valid_value);
begin
 @(negedge clk); rst_n=reset_value; frame_start=start_value; in_valid=valid_value;
 if(!rst_n) begin running=0; captured_roi=0; ex=0; ey=0; end
 if({"1'b0" if g.get('constant_samples') else 'cycles%32==0'}) for(j=0;j<{g['input_bits']//8};j=j+1) begin
  prng={{prng[30:0],prng[31]^prng[21]^prng[1]^prng[0]}};
  samples[8*j +: 8]=prng[7:0];
 end
 #1;
 expected_ready=running && rst_n && !frame_start && ({ready_condition});
 accept_now=expected_ready && in_valid;
 expected_roi=(ex>={left} && ex<{right} && ey>={top} && ey<{bottom});
 expected_enable=({enable});
 {''.join(checks)}
 {completed_update}
 @(posedge clk);
 if(!rst_n) begin running=0; captured_roi=0; ex=0; ey=0; accepted=0; completed=0; roi_count=0; end
 else if(frame_start) begin running=1; captured_roi=0; ex=0; ey=0; accepted=0; completed=0; roi_count=0; end
 else if(accept_now) begin
  captured_roi=expected_roi; accepted=accepted+1;
  if(expected_roi) roi_count=roi_count+1;
  {'completed=accepted;' if not seq else ''}
  if(ex<{nx-1}) ex=ex+1;
  else begin ex=0; if(ey<{ny-1}) ey=ey+1; else running=0; end
 end
 #1; cycles=cycles+1;
 if(cycles>{g['accepted_samples']*(g['latency']+6)+20000}) $fatal(1,"{app}: timeout");
end
endtask
{seek_task}
initial begin
 $readmemh("codes_x.hex",codes_x); $readmemh("codes_y.hex",codes_y);
 tick(0,0,0); tick(1,0,1); tick(1,1,1);
 tick(1,0,1); repeat(3) tick(1,0,0); tick(1,1,1);
 tick(1,0,1); repeat(2) tick(1,0,0); tick(0,0,1);
 tick(1,0,1); tick(1,1,1);
 {scenario}
 $display("{result_message}");
 $finish;
end
endmodule
'''


def dwt_identity(bundle):
    """Exact source identity outside position/capture logic, not a numeric test."""
    original = (bundle/'rtl/dwt97_shared/processed.sv').read_text()
    strip = lambda text: re.sub(r'wire active[\s\S]*?wire flip_site','wire flip_site',text,count=1)
    for version in ('roi_binary_events','roi_lfsr_events'):
        text = (bundle/f'rtl/dwt97_shared/{version}.sv').read_text()
        text = re.sub(rf'\bdwt97_shared_{version}\b','dwt97_shared_processed',text)
        if strip(text) != strip(original):
            raise ValueError('DWT arithmetic or scheduler differs; compositional verification is invalid')


def dwt_control_shell(text):
    """Simulation-only shell retaining the exact real scheduler and ROI logic.

    The removed datapath/cache cannot affect this fixed schedule. Any new
    dependency from the retained control to removed data fails RTL elaboration.
    Real datapath identity is checked separately, before using this shell.
    """
    prefix = text[:text.index('wire [5:0] tile_address')]
    schedule = text[text.rindex('always @(posedge clk or negedge rst_n) begin'):]
    return prefix+'// Verification shell only: data outputs are abstracted.\nassign pixels=512\'d0;\n'+schedule


def verify(output,*,full_dwt=False):
    output = Path(output).resolve()
    checker_sha = digest(Path(__file__))
    bundle,manifest = load_experiment(output)
    executables = {name:shutil.which(name) for name in ('iverilog','vvp')}
    if not all(executables.values()):
        raise ValueError('Install Icarus Verilog (iverilog and vvp) before verification')
    work = output/'verification'
    work.mkdir(exist_ok=True)
    (work/'verification.json').unlink(missing_ok=True)
    records = {}
    for app,g in manifest['position_comparison']['applications'].items():
        print(f'Verifying {app}: full {g["side"]} accepted-sample grid, latency={g["latency"]}',flush=True)
        directory = work/app
        directory.mkdir(exist_ok=True)
        for axis,width,side in zip(('x','y'),g['widths'],g['side']):
            (directory/f'codes_{axis}.hex').write_text(''.join(f'{v:x}\n' for v in lfsr_states(width)[:side]))
        sources = list(dict.fromkeys(source for target in manifest['targets']
            if target['application']==app and target['version'] in METHODS.values() for source in target['sources']))
        logs = []
        phases = [('full_frame',g,None)]
        if app == 'dwt97_shared' and not full_dwt:
            dwt_identity(bundle)
            abstract = {}
            for version in METHODS.values():
                relative = f'rtl/{app}/{version}.sv'
                shell = directory/(version+'_control_shell.sv')
                shell.write_text(dwt_control_shell((bundle/relative).read_text()))
                abstract[relative] = str(shell)
            l,t,r,b = g['bounds']
            nx,ny = g['side']
            cases = sorted({(max(0,min(nx-1,x)),max(0,min(ny-1,y))) for x,y in
                ((0,0),(nx-1,ny-1),(l-1,t),(l,t),(r-1,t),(r,t),(l,t-1),(l,b-1),(l,b))})
            phases = [('abstract_full_frame_control',g|dict(constant_samples=True),abstract),
                      ('real_ip_blocks',g|dict(block_cases=cases),None)]
        for label,phase_geometry,abstract in phases:
            print(f'  {app}: {label}',flush=True)
            bench_name, binary_name = label+'.sv',label+'.out'
            (directory/bench_name).write_text(bench(app,phase_geometry))
            paths = [abstract.get(source,str(bundle/source)) if abstract is not None
                     else str(bundle/source) for source in sources]
            commands = [([executables['iverilog'],'-g2012','-s','tb','-o',binary_name,*paths,bench_name],180),
                        ([executables['vvp'],binary_name],7200 if app=='dwt97_shared' and full_dwt else 1800)]
            for command,timeout in commands:
                process = subprocess.run(command,cwd=directory,capture_output=True,text=True,timeout=timeout)
                logs.append(label+'\n$ '+' '.join(command)+'\n'+process.stdout+process.stderr)
                (directory/'verification.log').write_text('\n'.join(logs))
                if process.returncode:
                    raise ValueError(f'{app}: verification failed; see {directory/"verification.log"}')
            print(process.stdout,end='',flush=True)
        records[app] = dict(status='passed',accepted_samples=g['accepted_samples'],
            roi_samples=(g['bounds'][2]-g['bounds'][0])*(g['bounds'][3]-g['bounds'][1]),
            checks='all accepted positions, ready/active, actual outputs, enable, frame stop, '
                   'stalls, reset/restart, captured ROI and output-valid timing for scheduled blocks')
        if app == 'dwt97_shared' and not full_dwt:
            records[app].update(verification_mode='compositional',data_and_schedule_identity=True,
                full_frame_control_with_data_abstracted=True,real_ip_block_cases=cases,
                checks='unchanged real arithmetic/schedule source; full-frame position, captured ROI, '
                'enable and schedule trace with data abstracted; real-IP boundary block outputs')
        update_json(directory/'verification.json',records[app])
    report = dict(status='passed',manifest_sha256=digest(bundle/'manifest.json'),
                  checker_sha256=checker_sha,applications=records)
    update_json(work/'verification.json',report)
    return report


def summarize(directory):
    directory = Path(directory)
    manifest = read_json(directory/'rtl_manifest.json')
    meta = manifest.get('position_comparison',{})
    if meta.get('kind') != KIND:
        raise ValueError('Not an applications position experiment')
    rows = []
    for app,g in meta['applications'].items():
        def area(version,label='Total cell area',required=True):
            path = directory/f'{app}_{version}/area.rpt'
            match = re.search(rf'^\s*{re.escape(label)}:\s+([\d.eE+-]+)',path.read_text(),re.MULTILINE)
            if match is None and not required:
                return ''
            if not match or not math.isfinite(value:=float(match[1])) or value<0 or (required and value==0):
                raise ValueError(f'Invalid {label}: {path}')
            return value
        exact,base,original = area('exact'),area('baseline'),area('processed')
        bc,bs = area('baseline','Combinational area',False),area('baseline','Noncombinational area',False)
        for method,version in METHODS.items():
            total = area(version)
            comb,seq = area(version,'Combinational area',False),area(version,'Noncombinational area',False)
            rows.append(dict(application=app,method=method,exact_area=exact,baseline_area=base,total_area=total,
                added_area=total-base,added_percent=100*(total-base)/base,saved_added_area=original-total,
                saved_added_percent=100*(original-total)/(original-base) if original>base else '',
                total_reduction_percent=100*(original-total)/original,
                combinational_area=comb,sequential_area=seq,baseline_combinational_area=bc,
                baseline_sequential_area=bs,added_combinational_area=comb-bc if comb!='' and bc!='' else '',
                added_sequential_area=seq-bs if seq!='' and bs!='' else '',
                declared_position_control_bits=g['declared_state_bits'][method]))
    if not rows:
        raise ValueError('No applications to summarize')
    path = directory/'area_summary.csv'
    with path.open('w',encoding='utf-8',newline='') as stream:
        writer = csv.DictWriter(stream,fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)
    print(path.read_text(),end='')
    print(f'Area summary: {path}')
    return rows


def synthesize(output,*,full_dwt=False):
    output = Path(output).resolve()
    verify(output,full_dwt=full_dwt)
    run = output/'dc'/datetime.now().strftime('run_%Y%m%d_%H%M%S_%f')
    env = dict(os.environ,DC_AREA_BUNDLE=str(output/'rtl_320'),DC_AREA_OUTPUT=str(run))
    subprocess.run(['bash',str(SCRIPTS/'run_dc_core_area.sh'),'all'],env=env,check=True)
    shutil.copy2(output/'verification/verification.json',run/'verification.json')
    update_json(output/'latest_dc.json',dict(directory=str(run),area_summary=str(run/'area_summary.csv')))
    return run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('generate','check','dc','all'))
    parser.add_argument('--output',type=Path,required=True)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--roi-run',type=Path)
    source.add_argument('--frozen',type=Path)
    parser.add_argument('--threshold',type=int,choices=range(1,101),default=90,metavar='1..100')
    parser.add_argument('--application',action='append',choices=sorted({'all',*PROFILES,*PROFILES.values()}),
                        help='Repeat to select apps; default is the remaining eight, without FIR7')
    parser.add_argument('--full-dwt',action='store_true',
                        help='Slow full-frame real-IP DWT simulation instead of compositional verification')
    args = parser.parse_args()
    try:
        if args.action in ('generate','all'):
            generate(args.output,roi_run=args.roi_run,frozen=args.frozen,threshold=args.threshold,
                     applications=args.application)
        if args.action == 'check':
            verify(args.output,full_dwt=args.full_dwt)
        if args.action in ('dc','all'):
            synthesize(args.output,full_dwt=args.full_dwt)
    except (ValueError,OSError,subprocess.SubprocessError) as error:
        parser.exit(1,f'ERROR: {error}\n')


if __name__ == '__main__':
    main()
