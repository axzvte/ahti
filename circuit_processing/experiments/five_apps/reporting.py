"""Tables and portable XLSX export for the five-application experiment."""
import csv
import json
import math
import os
from pathlib import Path
import re
import tempfile
import xml.etree.ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED

from excel_report import MAIN, REL, STYLES, cell, xml_bytes, sheet_name


def write_csv(path, rows):
    if not rows:
        raise ValueError('Cannot export an empty table')
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with Path(path).open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def read_csv(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def psnr_stats(rows, key):
    values = [float(row[key]) for row in rows]
    if not values or any(math.isnan(v) or v == -math.inf for v in values):
        raise ValueError(f'Invalid or empty PSNR column: {key}')
    def encode(value):
        return 'inf' if value == math.inf else value
    minimum = min(values)
    finite = [v for v in values if math.isfinite(v)]
    return dict(mean=encode(math.fsum(values)/len(values)), minimum=encode(minimum),
                finite_mean=math.fsum(finite)/len(finite) if finite else None,
                infinite_count=len(values)-len(finite),
                worst_image=rows[values.index(minimum)]['image'])


def numeric_image_rows(rows):
    """Keep spreadsheet metric cells numeric while preserving +infinity."""
    result = []
    for record in rows:
        row = dict(record)
        for key, value in row.items():
            if value in ('True', 'False'):
                row[key] = value == 'True'
            elif value != '' and ('psnr' in key or key.endswith('_mse')):
                number = float(value)
                if math.isnan(number) or number == -math.inf:
                    raise ValueError(f'Undefined image metric: {key}')
                row[key] = 'inf' if number == math.inf else number
            elif key in ('left','top','right','bottom') and value != '':
                row[key] = int(value)
        result.append(row)
    return result


def unit_usage(profile, plan, baseline_rtl, processed_rtl):
    assignments = {entry['node']: entry['unit'] for entry in profile['baseline']}
    final = assignments | {entry['node']: entry['unit'] for entry in plan['unit_replacements']}
    final.update(dict.fromkeys(plan['exact_nodes'], 'exact'))
    rows, instances = [], []
    for stage, choices, source in (('baseline', assignments, baseline_rtl), ('processed', final, processed_rtl)):
        physical = re.findall(r'\bapprox_(\w+)\s+(\w+)\s*\(', source.read_text())
        for unit, name in physical:
            instances.append(dict(application=profile['name'], stage=stage, unit=unit,
                                  instance=name, rtl_source=str(source)))
        for unit in sorted(set(choices.values())):
            groups = sorted(g for g,u in choices.items() if u == unit)
            operations = [op for op in profile['ir']['operations'] if op.get('unit_node') in groups]
            rows.append(dict(application=profile['name'], stage=stage, unit=unit,
                marked_groups=len(groups), groups=json.dumps(groups),
                expanded_marked_operations=len(operations),
                rtl_approximate_ip_instances='' if unit == 'exact' else sum(u == unit for u,_ in physical),
                counting_scope='marked exact groups; native operators, not an IP-instance count' if unit=='exact'
                               else 'approximate instances in generated area-scope RTL, before DC optimization'))
    return rows, instances


def column(index):
    result = ''
    while index:
        index, remainder = divmod(index-1, 26)
        result = chr(65+remainder)+result
    return result


def table_sheet(rows, columns):
    root = ET.Element('worksheet', xmlns=MAIN)
    end = column(len(columns))
    ET.SubElement(root, 'dimension', ref=f'A1:{end}{len(rows)+1}')
    view = ET.SubElement(ET.SubElement(root, 'sheetViews'), 'sheetView', workbookViewId='0', showGridLines='0')
    ET.SubElement(view, 'pane', ySplit='1', topLeftCell='A2', activePane='bottomLeft', state='frozen')
    cols = ET.SubElement(root, 'cols')
    ET.SubElement(cols, 'col', min='1', max=str(len(columns)), width='25', customWidth='1')
    data = ET.SubElement(root, 'sheetData')
    header = ET.SubElement(data, 'row', r='1', ht='40', customHeight='1')
    for i,(label,_) in enumerate(columns, 1):
        cell(header, column(i)+'1', label, 2)
    for number, record in enumerate(rows, 2):
        row = ET.SubElement(data, 'row', r=str(number))
        for i,(_,key) in enumerate(columns, 1):
            value = record.get(key)
            if isinstance(value, (dict,list)):
                value = json.dumps(value, ensure_ascii=False)
            if isinstance(value, bool):
                value = '是' if value else '否'
            if value == 'inf':
                value = '∞'
            cell(row, column(i)+str(number), value, 3 if isinstance(value,float) else 0)
    ET.SubElement(root, 'autoFilter', ref=f'A1:{end}{len(rows)+1}')
    return xml_bytes(root)


def write_workbook(path, tables):
    """tables = [(sheet title, records, [(human heading, record key), ...]), ...]."""
    content = ET.Element('Types', xmlns='http://schemas.openxmlformats.org/package/2006/content-types')
    ET.SubElement(content, 'Default', Extension='rels', ContentType='application/vnd.openxmlformats-package.relationships+xml')
    ET.SubElement(content, 'Default', Extension='xml', ContentType='application/xml')
    for name,kind in (('/xl/workbook.xml','sheet.main'),('/xl/styles.xml','styles')):
        ET.SubElement(content, 'Override', PartName=name,
                      ContentType=f'application/vnd.openxmlformats-officedocument.spreadsheetml.{kind}+xml')
    workbook = ET.Element('workbook', xmlns=MAIN, attrib={'xmlns:r': REL})
    sheets = ET.SubElement(workbook, 'sheets')
    rels = ET.Element('Relationships', xmlns='http://schemas.openxmlformats.org/package/2006/relationships')
    parts = {'xl/styles.xml': STYLES}
    used = set()
    for i,(title,rows,columns) in enumerate(tables, 1):
        ET.SubElement(sheets, 'sheet', name=sheet_name(title,used), sheetId=str(i), attrib={'r:id':f'rId{i}'})
        ET.SubElement(rels, 'Relationship', Id=f'rId{i}', Type=REL+'/worksheet', Target=f'worksheets/sheet{i}.xml')
        ET.SubElement(content, 'Override', PartName=f'/xl/worksheets/sheet{i}.xml',
                      ContentType='application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml')
        parts[f'xl/worksheets/sheet{i}.xml'] = table_sheet(rows,columns)
    ET.SubElement(rels, 'Relationship', Id='styles', Type=REL+'/styles', Target='styles.xml')
    parts.update({'[Content_Types].xml':xml_bytes(content), 'xl/workbook.xml':xml_bytes(workbook),
                  'xl/_rels/workbook.xml.rels':xml_bytes(rels)})
    parts['_rels/.rels'] = ('<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="officeDocument" Type="{REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
    path = Path(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix='.xlsx.tmp', delete=False) as stream:
        temporary = Path(stream.name)
    try:
        with ZipFile(temporary,'w',compression=ZIP_DEFLATED) as archive:
            for name,value in parts.items():
                archive.writestr(name,value)
        os.replace(temporary,path)
    finally:
        temporary.unlink(missing_ok=True)
    return path
