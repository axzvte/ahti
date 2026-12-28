#!/usr/bin/env python3
"""Independent BSDS500 test verification of a newly selected higher-error DCT."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
APP = 'dct_shared'
APPROXIMATE_GROUPS = {10, 13, 16, 19, 22, 25, 28, 31}


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write_json(path, value, *, exclusive=True):
    with Path(path).open('x' if exclusive else 'w', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')


def seal_selection(run):
    run = Path(run).resolve()
    frozen = run / 'frozen.json'
    config = read_json(frozen)
    if set(config['input_circuits']) != {APP} or set(config['circuits']) != {APP}:
        raise ValueError('This experiment accepts only the newly selected DCT configuration')
    baseline = config['input_circuits'][APP]['baseline']
    expected = [{'node': n, 'unit': '5RP' if n in APPROXIMATE_GROUPS else 'exact'}
                for n in range(32)]
    if sorted(baseline, key=lambda item: item['node']) != expected or config['grid'] != 320:
        raise ValueError('Expected the higher-approximation DCT: eight 5RP groups out of 32')
    write_json(run / 'selection.json', {
        'config_sha256': sha256(frozen), 'application': APP,
        'baseline': 'dct_higher_approx', 'approximate_groups': sorted(APPROXIMATE_GROUPS),
        'total_groups': 32, 'bbox_half_open': config['bbox_half_open'],
        'selection_uses_test_images': False,
        'selected_at_utc': datetime.now(timezone.utc).isoformat(),
    })


def load_selection(run):
    run = Path(run).resolve()
    selection = read_json(run / 'selection.json')
    if selection['config_sha256'] != sha256(run / 'frozen.json'):
        raise ValueError('Frozen hardware changed after selection; use a new experiment directory')
    return selection


def resolve_test_images(source, expected_count=200):
    source = Path(source).expanduser().resolve()
    candidates = [source / suffix for suffix in (
        'images/test', 'data/images/test', 'BSDS500/data/images/test',
        'BSR/BSDS500/data/images/test')]
    if source.name == 'test' and source.parent.name == 'images':
        candidates.append(source)
    candidates = sorted({p.resolve() for p in candidates if p.is_dir()})
    if len(candidates) != 1:
        raise ValueError('Specify one unpacked BSDS500 root or its data/images/test directory')
    images = sorted((p for p in candidates[0].iterdir()
                     if p.is_file() and p.suffix.lower() in ('.jpg', '.jpeg')), key=lambda p: p.name)
    if len(images) != expected_count:
        raise ValueError(f'Expected all {expected_count} BSDS500 test images, found {len(images)}')
    if any(p.resolve().parent != candidates[0] for p in images):
        raise ValueError('Test images must be regular files inside the test directory')
    return images


def prepare_images(run, source, expected_count=200):
    from PIL import Image, __version__ as pillow_version

    run = Path(run).resolve()
    selection = load_selection(run)
    inputs = resolve_test_images(source, expected_count)
    source = Path(source).expanduser().resolve()
    output = run / 'input_320'
    if run.is_relative_to(source) or source.is_relative_to(run):
        raise ValueError('The experiment directory and dataset directory must be separate')
    if output.exists():
        raise ValueError(f'Prepared images already exist; reuse them for verify: {output}')
    # Publish the prepared directory only after every image has decoded successfully.
    with tempfile.TemporaryDirectory(prefix='.bsds_prepare_', dir=run) as temporary:
        staging = Path(temporary) / 'input_320'
        staging.mkdir()
        records = []
        for index, path in enumerate(inputs, 1):
            destination = staging / f'{index}.jpg'
            with Image.open(path) as image:
                size = image.size
                image.convert('RGB').resize((320, 320), Image.Resampling.BILINEAR).save(destination)
            records.append(dict(image=destination.name, source_name=path.name,
                                source_path=str(path), original_size=list(size),
                                source_sha256=sha256(path), prepared_sha256=sha256(destination)))
        write_json(staging / 'images.json', dict(
            dataset='BSDS500', split='test', source_directory=str(inputs[0].parent),
            count=len(inputs), start=1, grid=320, config_sha256=selection['config_sha256'],
            resize='RGB bilinear stretch, JPEG defaults; grayscale in existing native verifier',
            pillow_version=pillow_version, images=records))
        staging.rename(output)
    print(f'Prepared {len(inputs)} BSDS500 test images: {output}', flush=True)
    return output


def check_inputs(run):
    run = Path(run).resolve()
    selection = load_selection(run)
    folder = run / 'input_320'
    manifest = read_json(folder / 'images.json')
    if (manifest.get('dataset'), manifest.get('split'), manifest.get('grid'),
        manifest.get('config_sha256')) != ('BSDS500', 'test', 320, selection['config_sha256']):
        raise ValueError('Prepared images do not belong to this independent test experiment')
    expected = [f'{index}.jpg' for index in range(1, manifest['count'] + 1)]
    if ([item['image'] for item in manifest['images']] != expected
            or {p.name for p in folder.glob('*.jpg')} != set(expected)):
        raise ValueError('Incomplete or unexpected prepared image set')
    for item in manifest['images']:
        if sha256(folder / item['image']) != item['prepared_sha256']:
            raise ValueError(f"Prepared image changed: {item['image']}")
    return manifest


def json_number(value):
    if value is None or math.isfinite(value):
        return value
    return 'inf' if value > 0 else '-inf'


def summarize(run, directory=None):
    run = Path(run).resolve()
    selection = load_selection(run)
    manifest = check_inputs(run)
    if directory is None:
        completed = sorted(path.parent for path in run.glob('verify_*/summary.json')
                           if (path.parent / 'images.csv').is_file())
        if not completed:
            raise ValueError('No completed verification report; run verify first')
        directory = completed[-1]
    directory = Path(directory).resolve()
    native_summary = read_json(directory / 'summary.json')
    request = read_json(run / 'verification_requests' / f'{directory.name}.json')
    if (native_summary['config_sha256'] != selection['config_sha256']
            or request['config_sha256'] != selection['config_sha256']
            or request['images'] != manifest['count']
            or request['dataset_manifest_sha256'] != sha256(run / 'input_320/images.json')
            or Path(request['output']).resolve() != directory):
        raise ValueError('Verification report has a different configuration or test dataset')
    with (directory / 'images.csv').open(encoding='utf-8', newline='') as stream:
        rows = list(csv.DictReader(stream))
    if (len(rows) != manifest['count'] or any(row['application'] != APP for row in rows)
            or sorted(row['image'] for row in rows) != sorted(item['image'] for item in manifest['images'])):
        raise ValueError('Verification rows do not cover the declared DCT test images exactly once')
    complete = [row for row in rows if row['status'] == 'completed']
    metrics = {}
    for version in ('baseline', 'processed'):
        for region in ('global', 'roi'):
            values = [float(row[f'{version}_{region}_psnr']) for row in complete]
            if any(math.isnan(value) for value in values):
                raise ValueError('Unexpected NaN PSNR in completed results')
            metrics[f'{version}_{region}_mean_db'] = json_number(statistics.mean(values) if values else None)
            metrics[f'{version}_{region}_minimum_db'] = json_number(min(values) if values else None)
    before = [float(row['baseline_roi_psnr']) for row in complete]
    after = [float(row['processed_roi_psnr']) for row in complete]
    drops = [a - b for a, b in zip(before, after)]
    undefined = sum(math.isnan(value) for value in drops)
    plan = read_json(run / 'frozen.json')['circuits'][APP]
    report = dict(
        dataset='BSDS500', split='test', requested_images=manifest['count'],
        completed_images=len(complete), failed_images=manifest['count'] - len(complete),
        **metrics,
        mean_roi_psnr_drop_db=json_number(statistics.mean(drops) if drops and not undefined else None),
        undefined_roi_drop_images=undefined,
        baseline_global_pass=sum(float(row['baseline_global_psnr']) >= 30 for row in complete),
        processed_global_pass=sum(float(row['processed_global_psnr']) >= 30 for row in complete),
        roi_decreased=sum(a > b for a, b in zip(before, after)),
        joint_pass=sum(float(row['processed_global_psnr']) >= 30 and a > b
                       for row, a, b in zip(complete, before, after)),
        approximate_groups=8, total_groups=32,
        bbox_half_open=selection['bbox_half_open'], flip_node=plan['node'], flip_bit=plan['bit'],
        exact_nodes=plan['exact_nodes'], unit_replacements=plan['unit_replacements'],
        processed_psnr_lower_bound_db=10 * math.log10(255**2 / plan['global_mse_bound'])
        if plan['global_mse_bound'] else 'inf',
        config_sha256=selection['config_sha256'],
        dataset_manifest_sha256=request['dataset_manifest_sha256'],
        verification_directory=str(directory),
        failures=native_summary.get('failures', []),
        mean_definition='Arithmetic mean of per-image dB; paired ROI drop = baseline ROI minus processed ROI',
    )
    write_json(directory / 'bsds500_summary.json', report, exclusive=False)
    with (directory / 'bsds500_summary.csv').open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['metric', 'value'])
        writer.writerows((key, json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value)
                         for key, value in report.items())
    mapping = {item['image']: item['source_name'] for item in manifest['images']}
    with (directory / 'bsds500_per_image.csv').open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=['source_name', 'roi_psnr_drop_db', *rows[0]])
        writer.writeheader()
        for row in rows:
            drop = (float(row['baseline_roi_psnr']) - float(row['processed_roi_psnr'])
                    if row['status'] == 'completed' else None)
            writer.writerow(dict(row, source_name=mapping[row['image']],
                                 roi_psnr_drop_db='' if drop is None or math.isnan(drop) else json_number(drop)))
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), flush=True)
    return report


def verify(run):
    run = Path(run).resolve()
    selection = load_selection(run)
    manifest = check_inputs(run)
    if manifest['count'] != 200:
        raise ValueError('Independent verification requires all 200 BSDS500 test images')
    binary = ROOT / 'circuit_processing/build/fixed_roi_verify'
    if not binary.is_file():
        raise ValueError('Build the existing verifier first with: bash run.sh setup')
    output = run / ('verify_' + datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f'))
    requests = run / 'verification_requests'
    requests.mkdir(exist_ok=True)
    write_json(requests / (output.name + '.json'), dict(
        config_sha256=selection['config_sha256'],
        dataset_manifest_sha256=sha256(run / 'input_320/images.json'),
        images=manifest['count'], output=str(output)))
    result = subprocess.run([
        sys.executable, str(ROOT / 'circuit_processing/scripts/fixed_roi_pipeline.py'),
        'verify', '--config', str(run / 'frozen.json'), '--images', str(run / 'input_320'),
        '--binary', str(binary), '--apps', APP, '--start', '1', '--count', '200',
        '--output', str(output),
    ], check=False)
    # Preserve reports even when a measured PSNR is below the requirement.
    if (output / 'summary.json').is_file() and (output / 'images.csv').is_file():
        report = summarize(run, output)
        if report['failed_images'] or report['joint_pass'] != 200:
            return result.returncode or 1
    elif result.returncode == 0:
        raise ValueError('Verifier exited successfully but produced no complete report')
    return result.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('seal', 'images', 'check', 'verify', 'summary'))
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--source', type=Path, default=Path.home() / 'datasets/BSDS500')
    args = parser.parse_args()
    if args.command == 'seal':
        seal_selection(args.run)
    elif args.command == 'images':
        prepare_images(args.run, args.source)
    elif args.command == 'check':
        load_selection(args.run)
    elif args.command == 'verify':
        return verify(args.run)
    else:
        summarize(args.run)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
