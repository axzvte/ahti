#!/usr/bin/env python3
"""Report the measured ROI PSNR drop without using images to select the baseline."""
import csv
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys


def summarize(run):
    frozen_path = run/'frozen.json'
    config = json.loads(frozen_path.read_text())
    versions = sorted(p.parent for p in run.glob('verify_*/summary.json'))
    if not versions:
        raise ValueError('No completed verification summary exists yet')
    directory = versions[-1]
    summary = json.loads((directory/'summary.json').read_text())
    if summary['config_sha256'] != hashlib.sha256(frozen_path.read_bytes()).hexdigest():
        raise ValueError('The verification summary belongs to another frozen configuration')
    with (directory/'images.csv').open() as stream:
        rows = list(csv.DictReader(stream))
    complete = [row for row in rows if row['status'] == 'completed']
    if not complete:
        raise ValueError('No completed image result')
    before = [float(row['baseline_roi_psnr']) for row in complete]
    after = [float(row['processed_roi_psnr']) for row in complete]
    if not all(math.isfinite(value) for value in before+after):
        raise ValueError('Cannot average a non-finite ROI PSNR drop')
    final_global = [float(row['processed_global_psnr']) for row in complete]
    baseline_global = [float(row['baseline_global_psnr']) for row in complete]
    plan = config['circuits']['dct_shared']
    groups = config['input_circuits']['dct_shared']['baseline']
    report = dict(
        requested_images=len(rows), completed_images=len(complete),
        baseline_global_mean_db=statistics.mean(baseline_global),
        baseline_global_minimum_db=min(baseline_global),
        baseline_global_pass=sum(value >= 30 for value in baseline_global),
        processed_global_mean_db=statistics.mean(final_global),
        processed_global_minimum_db=min(final_global),
        processed_global_pass=sum(value >= 30 for value in final_global),
        baseline_roi_mean_db=statistics.mean(before),
        processed_roi_mean_db=statistics.mean(after),
        mean_roi_psnr_drop_db=statistics.mean(a-b for a,b in zip(before,after)),
        roi_decreased=sum(a>b for a,b in zip(before,after)),
        approximate_groups=sum(group['unit'] != 'exact' for group in groups),
        total_groups=len(groups),
        flip_node=plan['node'], flip_bit=plan['bit'],
        exact_nodes=plan['exact_nodes'], unit_replacements=plan['unit_replacements'],
        baseline_quality_certified=config['study']['applications']['dct_shared']['baseline_quality_certified'],
        processed_psnr_lower_bound_db=10*math.log10(255**2/plan['global_mse_bound']),
        verification_directory=str(directory),
        failed_images=len(rows)-len(complete),
    )
    (directory/'roi_drop_summary.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    with (directory/'roi_drop_summary.csv').open('w',newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['metric','value'])
        for key,value in report.items():
            writer.writerow([key,json.dumps(value) if isinstance(value,list) else value])
    print(json.dumps(report,indent=2,allow_nan=False))


if __name__ == '__main__':
    summarize(Path(sys.argv[1]))
