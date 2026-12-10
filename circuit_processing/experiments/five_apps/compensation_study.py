"""Higher-WCE baseline study with measured controls and matched LFSR area."""
from copy import deepcopy
import math
from pathlib import Path
import re
import shutil
import subprocess

import fixed_roi_pipeline as pipeline
import position_experiment as position
import unit_policy

FLIP_VERSION = 'roi_lfsr_flip_only'


def configure(config, reference, reference_sha):
    """Reuse the existing deterministic selector; do not force dummy changes."""
    config = deepcopy(config)
    selected = config['input_circuits']
    if selected.keys() != reference['input_circuits'].keys() or config['roi_source'] != reference['roi_source']:
        raise ValueError('Study and reference must use the same applications and ROI')
    bounds = pipeline.unit_bounds()
    changes = {}
    for app, profile in selected.items():
        old = {x['node']:x['unit'] for x in reference['input_circuits'][app]['baseline']}
        new = {x['node']:x['unit'] for x in profile['baseline']}
        if old.keys() != new.keys():
            raise ValueError('Study changed the marked topology')
        wce = lambda unit: 0 if unit == 'exact' else bounds[unit]['wce']
        moves = [dict(node=g, previous_unit=old[g], unit=new[g], previous_wce=wce(old[g]),
                      wce=wce(new[g])) for g in old if old[g] != new[g]]
        if not moves or any(m['wce'] < m['previous_wce'] for m in moves) or not any(
                m['wce'] > m['previous_wce'] for m in moves):
            raise ValueError(f'{app}: require a strictly higher-WCE baseline without lower-WCE moves')
        base_mse = config['study']['applications'][app]['baseline_mse_bound']
        if not math.isfinite(base_mse) or base_mse > unit_policy.FRAME_MSE_LIMIT:
            raise ValueError(f'{app}: baseline must have its own 30 dB certificate')
        changes[app] = moves
    policy = config['unit_policy']
    policy.update(changed_baselines=True,
        minimum_roi_flip_mse_by_app={a:reference['circuits'][a]['estimated_roi_flip_mse'] for a in selected})
    box = config['bbox_half_open']
    plans = pipeline.plan_profiles(selected, (box[2]-box[0])*(box[3]-box[1]), 320**2,
        config['min_bit'], config['max_evaluations'], config['max_candidates'],
        policy=policy, grid=320, box=box)
    records = {}
    for app, plan in plans.items():
        # study_control requires a finite, range-safe flip-only certificate
        # above the budget for exactly the selected node and bit.
        control = unit_policy.study_control(plan)
        if plan['global_mse_bound'] > unit_policy.FRAME_MSE_LIMIT:
            raise ValueError(f'{app}: replacement did not restore the certificate')
        records[app] = dict(status='compensated', baseline_changes=changes[app],
            baseline_mse_bound=config['study']['applications'][app]['baseline_mse_bound'],
            node=plan['node'], bit=plan['bit'], exact_nodes=plan['exact_nodes'],
            unit_replacements=plan['unit_replacements'], flip_only_mse_bound=control['mse_bound'],
            processed_mse_bound=plan['global_mse_bound'],
            reference_flip=dict(node=reference['circuits'][app]['node'],bit=reference['circuits'][app]['bit']),
            reference_roi_flip_mse=reference['circuits'][app]['estimated_roi_flip_mse'])
        print(f"{app}: {len(changes[app])} higher-WCE baseline groups; "
              f"flip-only bound {control['mse_bound']:.4f} > {unit_policy.FRAME_MSE_LIMIT:.3f}; "
              f"replacements={plan['unit_replacements']}, exact={plan['exact_nodes']}; "
              f"final bound={plan['global_mse_bound']:.4f}", flush=True)
    config.update(circuits=plans, baseline_family='stronger_certified',
                  study=dict(applications=records, reference_sha256=reference_sha,
                    selection='same selector, ROI structural-disturbance floor from the prior preset; no image fitting',
                    interpretation='Certificate rejection is not a measured PSNR failure; report both separately'))
    pipeline.check_frozen(config)
    return config


def add_flip_targets(output, config, save):
    """Match flip-only and final area using exactly the same LFSR controller."""
    bundle, manifest = position.load_experiment(output)
    geometries = manifest['position_comparison']['applications']
    for app in geometries:
        plan = config['circuits'][app] | dict(exact_nodes=[], unit_replacements=[])
        source = f'rtl/{app}/{FLIP_VERSION}.sv'
        module = f'pos_{app}_roi_lfsr_events'
        text = position.emit_variant(app, config['input_circuits'][app], plan, config['bbox_half_open'],
                                     module, lfsr=True)
        text = re.sub(rf'\b{app}_processed(_core)?\b',
                      lambda m:f'{app}_{FLIP_VERSION}'+(m[1] or ''), text)
        (bundle/source).write_text(text, encoding='utf-8')
        manifest['sha256'][source] = pipeline.sha256(bundle/source)
        manifest['targets'].append(dict(application=app, version=FLIP_VERSION, top=f'{app}_{FLIP_VERSION}',
            sources=['rtl/common/evoapprox_units.sv', f'rtl/common/{module}.sv', source]))
    manifest['compensation_study'] = dict(flip_only_version=FLIP_VERSION,
        final_version='roi_lfsr_events', area_comparison='identical LFSR position controller and disturbance; only arithmetic replacements differ')
    save(bundle/'manifest.json', manifest)


def flip_bench(app, geometry):
    text = position.bench(app, geometry)
    for old, new in ((f'{app}_processed dut_original', f'{app}_flip_only dut_original'),
                     (f'{app}_roi_binary_events dut_binary_events', f'{app}_{FLIP_VERSION} dut_binary_events'),
                     (f'{app}_roi_lfsr_events dut_lfsr_events', f'{app}_{FLIP_VERSION} dut_lfsr_events')):
        if old not in text:
            raise ValueError('Position bench interface changed; review the flip-only adapter')
        text = text.replace(old, new)
    old = 'dut_binary_events.position.x !== ex || dut_binary_events.position.y !== ey'
    if old not in text:
        raise ValueError('Position coordinate assertion changed')
    return text.replace(old, 'dut_binary_events.position.x_state !== codes_x[ex] || '
                             'dut_binary_events.position.y_state !== codes_y[ey]')


def verify_flip_targets(output, save):
    bundle, manifest = position.load_experiment(output)
    receipt = output/'flip_verification/verification.json'
    identity = dict(manifest_sha256=pipeline.sha256(bundle/'manifest.json'),
                    checker_sha256=pipeline.sha256(Path(__file__)),
                    base_checker_sha256=pipeline.sha256(Path(position.__file__)))
    if receipt.exists():
        old = pipeline.read_json(receipt)
        if old.get('status') == 'passed' and all(old.get(k) == v for k,v in identity.items()):
            return old
    tools = {name:shutil.which(name) for name in ('iverilog','vvp')}
    if not all(tools.values()):
        raise ValueError('Install Icarus Verilog before flip-only verification')
    receipt.parent.mkdir(exist_ok=True)
    receipt.unlink(missing_ok=True)
    records = {}
    for app,g in manifest['position_comparison']['applications'].items():
        work = receipt.parent/app
        work.mkdir(exist_ok=True)
        for axis,width,side in zip(('x','y'),g['widths'],g['side']):
            (work/f'codes_{axis}.hex').write_text(''.join(f'{v:x}\n' for v in position.lfsr_states(width)[:side]))
        (work/'tb.sv').write_text(flip_bench(app,g))
        sources = list(dict.fromkeys(s for t in manifest['targets']
            if t['application'] == app and t['version'] in ('flip_only',FLIP_VERSION) for s in t['sources']))
        commands = [[tools['iverilog'],'-g2012','-s','tb','-o','tb.out',
                     *[str(bundle/s) for s in sources],'tb.sv'],[tools['vvp'],'tb.out']]
        print(f'Verifying flip-only LFSR control: {app}',flush=True)
        with (work/'verification.log').open('w') as log:
            for command in commands:
                result = subprocess.run(command,cwd=work,stdout=log,stderr=subprocess.STDOUT)
                if result.returncode:
                    raise ValueError(f'{app}: flip-only RTL verification failed; see {work/"verification.log"}')
        records[app] = dict(status='passed',accepted_samples=g['accepted_samples'],
            checks='real arithmetic outputs, enable, full frame, stalls/reset/restart and captured block ROI; binary flip-only vs LFSR flip-only')
    result = dict(status='passed',**identity,applications=records)
    save(receipt,result)
    return result


def measured_counts(rows):
    """Use observed metrics, independent of the selector's certificate decision."""
    passed = lambda r,k: float(r[k]) >= 30
    return dict(baseline_global_pass=sum(passed(r,'baseline_global_psnr') for r in rows),
        flip_only_global_pass=sum(passed(r,'flip_only_global_psnr') for r in rows),
        flip_only_global_fail=sum(not passed(r,'flip_only_global_psnr') for r in rows),
        measured_restored_global_pass=sum(not passed(r,'flip_only_global_psnr') and
                                         passed(r,'processed_global_psnr') for r in rows),
        measured_global_improved=sum(float(r['processed_global_psnr']) > float(r['flip_only_global_psnr']) for r in rows))


def read_area(path):
    match = re.search(r'^\s*Total cell area:\s+([\d.eE+-]+)',path.read_text(),re.MULTILINE)
    if not match or not math.isfinite(value:=float(match[1])) or value <= 0:
        raise ValueError(f'Invalid area report: {path}')
    return value
