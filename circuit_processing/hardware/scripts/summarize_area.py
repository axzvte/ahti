#!/usr/bin/env python3
"""Summarize mapped areas using each application's own baseline."""
import csv
import json
import math
from pathlib import Path
import re
import sys


def summarize(directory):
    manifest = json.loads((directory/'rtl_manifest.json').read_text())
    if manifest.get('position_comparison', {}).get('kind') == 'applications_position_comparison_v1':
        from position_experiment import summarize as summarize_positions
        return summarize_positions(directory)
    if manifest.get('roi_comparison', {}).get('kind') in (
            'fir7_roi_comparison_v1', 'fir7_position_comparison_v1'):
        from fir_roi_experiment import summarize_roi
        return summarize_roi(directory, manifest)
    applications = list(dict.fromkeys(target['application'] for target in manifest['targets']))
    rows = []
    include_exact = any(target['version'] == 'exact' for target in manifest['targets'])
    for app in applications:
        if not (directory/f'{app}_baseline/area.rpt').is_file():
            continue
        def area(variant):
            path = directory/f'{app}_{variant}/area.rpt'
            if not path.is_file():
                raise ValueError(f'Missing completed area report: {path}')
            match = re.search(r'Total cell area:\s+([\d.eE+-]+)', path.read_text())
            if not match or not math.isfinite(value := float(match[1])) or value <= 0:
                raise ValueError(f'Invalid total cell area: {path}')
            return value
        baseline, processed = area('baseline'), area('processed')
        versions = {target['version'] for target in manifest['targets'] if target['application'] == app}
        flip = area('flip_only') if 'flip_only' in versions else processed
        row = dict(application=app)
        if include_exact:
            exact = area('exact')
            row['exact_area'] = exact
        row.update(baseline_area=baseline, flip_only_area=flip, processed_area=processed,
                         flip_overhead=flip-baseline, compensation_overhead=processed-flip,
                         total_overhead=processed-baseline, total_overhead_percent=100*(processed-baseline)/baseline)
        if include_exact:
            row.update(baseline_saving=exact-baseline, baseline_saving_percent=100*(exact-baseline)/exact,
                       processed_minus_exact=processed-exact,
                       processed_minus_exact_percent=100*(processed-exact)/exact)
        rows.append(row)
    if not rows:
        raise ValueError('No completed area reports found')
    path = directory/'area_summary.csv'
    with path.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(path.read_text(), end='')
    print(f'Area summary: {path}')


if __name__ == '__main__':
    summarize(Path(sys.argv[1]))
