#!/usr/bin/env python3
"""Frozen five-app, 200-image study using the existing C/IR, RTL and DC path."""
import argparse
from datetime import datetime
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace as Args
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT/'scripts'), str(ROOT/'hardware/scripts')]
import circuit_ir
import circuit_sources
import fixed_roi_pipeline as pipeline
import position_experiment as position
import compensation_study as study
from roi_input import load_roi_rectangle
from reporting import read_csv, write_csv, write_workbook, psnr_stats, unit_usage, numeric_image_rows

APPS = ['dct_shared', 'fir16', 'fft8', 'matmul2', 'conv3']
BOX = [129, 140, 188, 199]
read = pipeline.read_json
sha = pipeline.sha256


def stamp():
    return datetime.now(ZoneInfo('Asia/Shanghai')).strftime('run_%Y%m%d_%H%M%S_%f')


def save(path, value):
    path = Path(path)
    temporary = path.with_name(path.name+'.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    os.replace(temporary, path)


def implementation():
    paths = list(HERE.glob('*.py')) + [ROOT/'CMakeLists.txt']
    for pattern in ('*.py', '*.sh', '*.tcl'):
        paths += list((ROOT/'hardware/scripts').glob(pattern))
    return {str(p.relative_to(ROOT)): sha(p) for p in sorted(paths)}


def preset_profiles(preset):
    if preset.get('schema') != 1 or set(preset.get('applications', {})) != set(APPS):
        raise ValueError('Preset must contain exactly the five selected applications')
    profiles = {}
    for app in APPS:
        profile = circuit_sources.load_profile(ROOT/f'configs/circuits/{app}.json')
        spec = preset['applications'][app]
        size = spec['marked_groups']
        groups = {op['unit_node'] for op in profile['ir']['operations'] if 'unit_node' in op}
        if type(size) is not int or groups != set(range(size)):
            raise ValueError(f'{app}: preset marked groups differ from the current C topology')
        assignments, seen = dict.fromkeys(groups, 'exact'), set()
        for unit, selected in spec['approximate_groups'].items():
            if unit not in circuit_ir.UNITS-{'exact'} or not isinstance(selected, list):
                raise ValueError(f'{app}: invalid approximate unit assignment')
            for group in selected:
                if type(group) is not int or group not in groups or group in seen:
                    raise ValueError(f'{app}: repeated or invalid marked group: {group}')
                assignments[group] = unit
                seen.add(group)
        profile['baseline'] = [dict(node=g, unit=assignments[g]) for g in sorted(groups)]
        profiles[app] = circuit_ir.validate_profile(profile)
    return profiles


def prepare(args):
    output = args.output
    if output.exists():
        raise ValueError('Use a new --output directory; use a stage command to resume an existing run')
    if args.roi_run is None or args.data is None:
        raise ValueError('prepare/all require --roi-run and --data')
    roi = load_roi_rectangle(args.roi_run, 90)
    if roi['bbox_half_open'] != BOX or roi['images'] != 850 or roi['method'] != 'dual_rc':
        raise ValueError(f'This study reuses the 850-image dual-RC 90% rectangle {BOX}; check --roi-run')
    if args.start < 1 or args.count < 1:
        raise ValueError('Image start and count must be positive')
    data = args.data.expanduser().resolve()
    missing = [n for n in range(args.start, args.start+args.count) if not (data/f'{n}.jpg').is_file()]
    if missing:
        raise ValueError(f'Missing source JPGs, first IDs: {missing[:10]}')
    is_study = getattr(args, 'compensation_study', False)
    preset_path = args.preset or HERE/('strong_baselines.json' if is_study else 'baselines.json')
    preset = read(preset_path)
    profiles = preset_profiles(preset)
    output.mkdir(parents=True)
    save(output/'baseline_preset.json', preset)
    (output/'baseline_profiles').mkdir()
    for app, profile in profiles.items():
        save(output/f'baseline_profiles/{app}.json', profile)
    pipeline.freeze(Args(roi_run=args.roi_run, threshold=90, baseline='original', reference=None,
        circuit=[output/f'baseline_profiles/{a}.json' for a in APPS], min_bit=4,
        max_evaluations=512, max_candidates=128, output=output/'frozen.json'))
    if is_study:
        reference_preset = read(HERE/'baselines.json')
        save(output/'reference_preset.json', reference_preset)
        (output/'reference_profiles').mkdir()
        for app, profile in preset_profiles(reference_preset).items():
            save(output/f'reference_profiles/{app}.json', profile)
        pipeline.freeze(Args(roi_run=args.roi_run, threshold=90, baseline='original', reference=None,
            circuit=[output/f'reference_profiles/{a}.json' for a in APPS], min_bit=4,
            max_evaluations=512, max_candidates=128, output=output/'reference_frozen.json'))
        config = study.configure(read(output/'frozen.json'), read(output/'reference_frozen.json'),
                                 sha(output/'reference_frozen.json'))
        save(output/'frozen.json', config)
    position.generate(output/'hardware', frozen=output/'frozen.json', applications=APPS)
    if is_study:
        study.add_flip_targets(output/'hardware', config, save)
    pipeline.prepare_images(Args(source=data, output=output/'input_320', start=args.start, count=args.count))
    protected = ['baseline_preset.json', 'frozen.json', 'input_320/images.json']
    protected += [f'baseline_profiles/{app}.json' for app in APPS]
    if is_study:
        protected += ['reference_preset.json','reference_frozen.json']
        protected += [f'reference_profiles/{app}.json' for app in APPS]
    save(output/'experiment.json', dict(schema=1, applications=APPS, start=args.start, count=args.count,
        created=stamp(), timezone='Asia/Shanghai', source_images=str(data),
        baseline_policy='Independent preset, freshly encoded/certified/frozen; no fitting on these images',
        compensation_study=is_study, final_position_method='lfsr_events', files={p:sha(output/p) for p in protected},
        implementation=implementation()))
    return output


def load(output):
    meta = read(output/'experiment.json')
    if meta.get('schema') != 1 or meta.get('applications') != APPS:
        raise ValueError('Not a five-application experiment')
    if meta['implementation'] != implementation():
        raise ValueError('Experiment implementation changed. Start a new run instead of mixing results.')
    for path, expected in meta['files'].items():
        if sha(output/path) != expected:
            raise ValueError(f'Frozen experiment input changed: {path}')
    config = pipeline.check_frozen(read(output/'frozen.json'))
    position.load_experiment(output/'hardware')
    if sha(output/'hardware/frozen.json') != sha(output/'frozen.json'):
        raise ValueError('Image and RTL freezes differ')
    prepared = read(output/'input_320/images.json')
    if (prepared['start'], prepared['count']) != (meta['start'], meta['count']):
        raise ValueError('Prepared image range differs')
    for record in prepared['images']:
        if sha(output/'input_320'/record['image']) != record['prepared_sha256']:
            raise ValueError(f'Prepared image changed: {record["image"]}')
    return meta, config


def command(args, log, *, env=None):
    log.parent.mkdir(parents=True, exist_ok=True)
    print(f'Running: {args[0]}; log: {log}', flush=True)
    with log.open('w', encoding='utf-8') as stream:
        result = subprocess.run([str(x) for x in args], stdout=stream, stderr=subprocess.STDOUT, env=env)
    if result.returncode:
        raise ValueError(f'Command failed ({result.returncode}); see {log}')


def build(output, binary=None, jobs=4):
    load(output)
    receipt = output/'binary.json'
    destination = output/'bin/fixed_roi_verify'
    if receipt.exists():
        if sha(destination) != read(receipt)['sha256']:
            raise ValueError('Native verifier changed')
        return destination
    if binary is None:
        command(['cmake', '-S', ROOT, '-B', output/'build', '-DCMAKE_BUILD_TYPE=Release'], output/'logs/cmake_configure.log')
        command(['cmake', '--build', output/'build', '--target', 'fixed_roi_verify', '-j', str(jobs)], output/'logs/cmake_build.log')
        binary = output/'build/fixed_roi_verify'
        origin = 'fresh isolated CMake build of this checkout'
    else:
        binary = binary.expanduser().resolve()
        origin = 'caller-supplied prebuilt binary; source correspondence not independently certified'
    if not binary.is_file():
        raise ValueError(f'Native verifier not found: {binary}')
    destination.parent.mkdir(exist_ok=True)
    shutil.copy2(binary, destination)
    result = subprocess.run([str(destination), '--capabilities'], capture_output=True, text=True, check=True)
    caps = json.loads(result.stdout)
    if not all(caps.get(k) == 1 for k in ('circuit_ir', 'approximate_replacements', 'integer_multiply')):
        raise ValueError('Native verifier lacks required IR/multiply capabilities')
    save(receipt, dict(path=str(destination), sha256=sha(destination), origin=origin, capabilities=caps))
    return destination


def image_rows(output, directory):
    meta = read(output/'experiment.json')
    rows = read_csv(directory/'images.csv')
    expected = {(a, f'{n}.jpg') for a in APPS for n in range(meta['start'], meta['start']+meta['count'])}
    keys = [(r['application'], r['image']) for r in rows]
    if len(keys) != len(set(keys)) or set(keys) != expected or any(r['status'] != 'completed' for r in rows):
        raise ValueError(f'Incomplete or duplicate image results: inspect {directory/"summary.json"}')
    return rows


def images(output, *, binary=None, jobs=4):
    meta, _ = load(output)
    binary = build(output, binary=binary, jobs=jobs)
    directory = output/'images'/stamp()
    code = pipeline.evaluate(Args(config=output/'frozen.json', apps=APPS, images=output/'input_320',
        output=directory, binary=binary, start=meta['start'], count=meta['count']))
    image_rows(output, directory)
    save(output/'images_latest.json', dict(directory=str(directory), exit_code=code,
        files={p:sha(directory/p) for p in ('images.csv', 'summary.json')}, binary_sha256=sha(binary)))
    return code


def verification(output):
    meta, _ = load(output)
    hardware = output/'hardware'
    receipt = hardware/'verification/verification.json'
    record = None
    if receipt.exists():
        record = read(receipt)
        if not (record.get('status') == 'passed' and record.get('manifest_sha256') == sha(hardware/'rtl_320/manifest.json')
                and record.get('checker_sha256') == sha(Path(position.__file__))
                and set(record.get('applications', {})) == set(APPS)):
            record = None
    if record is None:
        record = position.verify(hardware)
    if meta.get('compensation_study'):
        study.verify_flip_targets(hardware, save)
    return record


def dc(output):
    verification(output)
    hardware = output/'hardware'
    directory = hardware/'dc'/stamp()
    env = dict(os.environ, DC_AREA_BUNDLE=str(hardware/'rtl_320'), DC_AREA_OUTPUT=str(directory))
    command(['bash', ROOT/'hardware/scripts/run_dc_core_area.sh', 'all'],
            output/'logs'/f'{directory.name}_dc.log', env=env)
    shutil.copy2(hardware/'verification/verification.json', directory/'verification.json')
    if (hardware/'flip_verification/verification.json').is_file():
        shutil.copy2(hardware/'flip_verification/verification.json', directory/'flip_verification.json')
    if sha(directory/'rtl_manifest.json') != sha(hardware/'rtl_320/manifest.json'):
        raise ValueError('DC synthesized a different manifest')
    files = {p.relative_to(directory).as_posix():sha(p) for p in directory.rglob('*')
             if p.is_file() and (p.suffix == '.rpt' or p.name in
                ('area_summary.csv', 'rtl_manifest.json', 'dc_metadata.json', 'verification.json','flip_verification.json'))}
    save(output/'dc_latest.json', dict(directory=str(directory), files=files))
    return directory


def latest(output, name):
    receipt = read(output/f'{name}_latest.json')
    directory = Path(receipt['directory'])
    if not directory.is_relative_to(output):
        raise ValueError(f'Unexpected {name} result path')
    for path, expected in receipt['files'].items():
        if sha(directory/path) != expected:
            raise ValueError(f'{name} result changed: {path}')
    return directory, receipt


def event_codes(geometry):
    result = {}
    for axis, width, side, low, high in zip(('x','y'), geometry['widths'], geometry['side'],
                                          geometry['bounds'][:2], geometry['bounds'][2:]):
        states = position.lfsr_states(width)
        result[axis] = dict(seed=1, terminal=states[side-1],
                           enter_predecessor=states[low-1] if low > 0 else None,
                           leave_predecessor=states[high-1] if high < side else None)
    return result


def report(output):
    meta, config = load(output)
    image_dir, receipt = latest(output, 'images')
    if receipt['binary_sha256'] != sha(output/'bin/fixed_roi_verify'):
        raise ValueError('Image results and current verifier differ')
    rows = image_rows(output, image_dir)
    areas, dc_dir = {}, None
    if (output/'dc_latest.json').exists():
        dc_dir, _ = latest(output, 'dc')
        verification(output)
        if sha(dc_dir/'rtl_manifest.json') != sha(output/'hardware/rtl_320/manifest.json'):
            raise ValueError('DC results and image configuration differ')
        area_rows = read_csv(dc_dir/'area_summary.csv')
        selected = [r for r in area_rows if r['method'] == 'lfsr_events']
        if len(selected) != 5 or {r['application'] for r in selected} != set(APPS):
            raise ValueError('DC summary does not cover the five final LFSR circuits')
        areas = {r['application']: r for r in selected}
    geometry = read(output/'hardware/rtl_320/manifest.json')['position_comparison']['applications']
    summaries, usage, instances, fixed = [], [], [], []
    for app in APPS:
        data = [r for r in rows if r['application'] == app]
        plan, profile, g = config['circuits'][app], config['input_circuits'][app], geometry[app]
        summary = dict(application=app, images=len(data), final_position_method='lfsr_events')
        for key in ('baseline_global_psnr', 'processed_global_psnr', 'baseline_roi_psnr', 'processed_roi_psnr'):
            stats = psnr_stats(data, key)
            summary.update({f'{key}_{k}':v for k,v in stats.items()})
        summary.update(global_pass=sum(r['global_pass'] == 'True' for r in data),
                       roi_decreased=sum(r['roi_decreased'] == 'True' for r in data))
        if meta.get('compensation_study'):
            for key in ('flip_only_global_psnr','flip_only_roi_psnr'):
                summary.update({f'{key}_{k}':v for k,v in psnr_stats(data,key).items()})
            summary.update(study.measured_counts(data),
                replacement_count=len(plan['unit_replacements'])+len(plan['exact_nodes']),
                certificate_requires_replacement=True,
                flip_only_mse_bound=config['study']['applications'][app]['flip_only_mse_bound'],
                processed_mse_bound=plan['global_mse_bound'])
        area = areas.get(app)
        for key, source in dict(exact_area='exact_area', baseline_area='baseline_area', processed_area='total_area',
            added_area='added_area', added_percent='added_percent', saved_position_area='saved_added_area',
            combinational_area='combinational_area', sequential_area='sequential_area').items():
            summary[key] = float(area[source]) if area and area[source] != '' else None
        if area:
            summary['baseline_saving_percent'] = 100*(summary['exact_area']-summary['baseline_area'])/summary['exact_area']
            summary['processed_saving_percent'] = 100*(summary['exact_area']-summary['processed_area'])/summary['exact_area']
        if meta.get('compensation_study'):
            flip_area = study.read_area(dc_dir/f'{app}_{study.FLIP_VERSION}/area.rpt') if dc_dir else None
            summary.update(flip_only_area=flip_area,
                flip_overhead=flip_area-summary['baseline_area'] if area else None,
                compensation_overhead=summary['processed_area']-flip_area if area else None,
                control_area_scope='flip-only and final both use the same LFSR controller')
        summary['area_status'] = 'DC_complete_read_timing_and_constraints' if area else 'pending'
        summaries.append(summary)
        bundle = output/'hardware/rtl_320/rtl'/app
        u, i = unit_usage(profile, plan, bundle/'baseline.sv', bundle/'roi_lfsr_events.sv')
        usage += u
        instances += i
        wx, wy = g['widths']
        fixed.append(dict(application=app, roi=BOX, roi_frequency_percent=90, roi_source_images=850,
            roi_rectangle_area_percent=100*59*59/320**2, node=plan['node'], unit_node=plan['unit_node'],
            flip_bit=plan['bit'], exact_nodes=plan['exact_nodes'], unit_replacements=plan['unit_replacements'],
            baseline_mse_bound=config['study']['applications'][app]['baseline_mse_bound'],
            processed_mse_bound=plan['global_mse_bound'],
            processed_psnr_lower_bound=10*math.log10(255**2/plan['global_mse_bound']),
            position_method='lfsr_events', sample_step=g['step'], position_grid=g['side'],
            effective_sample_bounds=g['bounds'], lfsr_widths=g['widths'],
            lfsr_taps=[position.LFSR_TAPS[wx], position.LFSR_TAPS[wy]], lfsr_initial_state=1,
            lfsr_event_codes=event_codes(g),
            declared_position_control_bits=g['declared_state_bits']['lfsr_events'],
            sample_protocol='advance only on accepted samples; preserve reset/restart/stall/frame-end semantics',
            trigger='fixed position + valid/phase; no data interval detector',
            flip_phase=g.get('flip_phase'), latency=g['latency']))
        if meta.get('compensation_study'):
            fixed[-1].update(config['study']['applications'][app])
    tables = {'summary':summaries, 'per_image':rows, 'unit_usage':usage,
              'rtl_ip_instances':instances, 'fixed_config':fixed}
    for name, records in tables.items():
        write_csv(output/f'{name}.csv', records)
    save(output/'configurations.json', dict(baseline_preset=read(output/'baseline_preset.json'),
        fixed=fixed, frozen_sha256=sha(output/'frozen.json'), binary=read(output/'binary.json'),
        compensation_study=config['study'] if meta.get('compensation_study') else None))
    labels = dict(application='应用', images='图片数', exact_area='精确电路面积', baseline_area='基准电路面积',
        processed_area='处理后面积（LFSR）', added_area='额外面积', added_percent='额外面积占比（%）',
        saved_position_area='相对原定位节省面积',
        baseline_global_psnr_mean='处理前全图PSNR均值', baseline_global_psnr_minimum='处理前全图PSNR最低',
        processed_global_psnr_mean='处理后全图PSNR均值', processed_global_psnr_minimum='处理后全图PSNR最低',
        processed_roi_psnr_mean='处理后ROI PSNR均值', processed_roi_psnr_minimum='处理后ROI PSNR最低')
    labels.update(flip_only_global_psnr_mean='仅扰动全图PSNR均值', flip_only_global_psnr_minimum='仅扰动全图PSNR最低',
        flip_only_roi_psnr_mean='仅扰动ROI PSNR均值', flip_only_roi_psnr_minimum='仅扰动ROI PSNR最低',
        replacement_count='静态替换组数', measured_restored_global_pass='实测从不通过恢复到通过张数',
        flip_only_area='仅扰动面积（LFSR）', flip_overhead='仅扰动额外面积', compensation_overhead='单元替换净面积差')
    numeric_rows = numeric_image_rows(rows)
    workbook_tables = [(title, numeric_rows if title == 'per_image' else records,
                        [(labels.get(k,k), k) for k in records[0]]) for title, records in tables.items()]
    for app in APPS:
        workbook_tables.append((app, [r for r in numeric_rows if r['application'] == app],
                                [(labels.get(k,k),k) for k in rows[0]]))
    write_workbook(output/'report.xlsx', workbook_tables)
    save(output/'report.json', dict(status='complete' if areas else 'images_complete_area_pending',
        applications=APPS, count=meta['count'], roi=BOX, roi_source=config['roi_source'],
        images_directory=str(image_dir), comparisons=str(image_dir/'comparisons'),
        flip_only_comparisons=str(image_dir/'flip_only_comparisons') if meta.get('compensation_study') else None,
        compensation_study=meta.get('compensation_study',False),
        dc_directory=str(dc_dir) if dc_dir else None,
        quality_pass=all(r['global_pass'] == 'True' for r in rows),
        psnr_scope='C++ typed-IR outputs vs exact output of the same application; arithmetic mean of per-image dB; +inf retained, finite_mean also supplied',
        rtl_scope='Existing same-arithmetic position equivalence checked separately; image metrics are not full-image RTL cosimulation',
        area_scope='DC mapped cell area in library units (Nangate45: um^2); includes controller, position/event flags, bit flip and selected replacements; excludes external image/window buffering',
        transform_scope='DCT/FFT: forward hardware only; exact inverse reconstruction is software-only in every image version',
        unit_scope='Original signed-12 approximate adders; unsigned-8 pixels do not imply all intermediate operands are unsigned-8',
        fixed_configuration='One frozen configuration per application for all images; no per-image fitting',
        compensation_interpretation='Certificate over budget does not establish measured PSNR below 30 dB; measured_restored_global_pass counts only actual threshold crossings',
        summaries=summaries))
    print(f'Report: {output/"report.xlsx"}\nSummary: {output/"summary.csv"}\nComparisons: {image_dir/"comparisons"}', flush=True)
    return summaries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['all', 'prepare', 'images', 'rtl-check', 'dc', 'report'])
    parser.add_argument('--output', type=lambda s:Path(s).expanduser().resolve(), required=True)
    parser.add_argument('--roi-run', type=Path)
    parser.add_argument('--data', type=Path)
    parser.add_argument('--start', type=int, default=1)
    parser.add_argument('--count', type=int, default=200)
    parser.add_argument('--preset', type=Path, help='Default baselines.json, or strong_baselines.json in compensation-study mode')
    parser.add_argument('--compensation-study', action='store_true',
                        help='Higher-WCE baseline study, with nonempty replacements and matched flip-only controls')
    parser.add_argument('--binary', type=Path, help='Optional prebuilt verifier; default builds fresh via CMake')
    parser.add_argument('--jobs', type=int, default=4)
    args = parser.parse_args()
    try:
        if args.action in ('all', 'prepare'):
            prepare(args)
        if args.action in ('all', 'images'):
            if images(args.output, binary=args.binary, jobs=args.jobs):
                report(args.output)
                raise ValueError('Image quality checks failed; inspect report before proceeding to area')
        if args.action == 'rtl-check':
            verification(args.output)
        if args.action in ('all', 'dc'):
            try:
                dc(args.output)
            except (OSError, ValueError, subprocess.CalledProcessError):
                if (args.output/'images_latest.json').exists():
                    report(args.output)
                raise
        if args.action in ('all', 'dc', 'report'):
            report(args.output)
        return 0
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
