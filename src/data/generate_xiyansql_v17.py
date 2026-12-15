#!/usr/bin/env python3
"""Generate reproducible date variants from TRAIN ONLY of Los Betos XiYanSQL v1.6.3.
Candidates are NOT independently verified Gold nor new semantic families.
Run in WSL: python src/data/generate_xiyansql_v17.py [--build]
"""
import argparse
import copy
import hashlib
import json
import re
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'data/raw/xiyansql_v1.6.3/splits/train_100.jsonl'
OUT = ROOT / 'data/gold/v1.7_temporal_candidates'
DATE_RE = re.compile(r'(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)')
# 22 complete months; no claim that production data exists for all months.
MONTHS = [(year, month) for year in (2025, 2026) for month in range(1, 13) if (year, month) <= (2026, 10)]


def month_window(year, month):
    start = date(year, month, 1)
    end = date(year + (month == 12), (month % 12) + 1, 1)
    return start.isoformat(), end.isoformat()


def candidate(row, start, end):
    time_obj = row.get('request', {}).get('time')
    if not isinstance(time_obj, dict):
        return None, 'not_temporal'
    old_start, old_end = time_obj.get('start'), time_obj.get('end_exclusive')
    sql = row['sql']
    if not isinstance(old_start, str) or not isinstance(old_end, str):
        return None, 'bad_time_fields'
    # Only date literals matching the request may occur in SQL.
    literals = DATE_RE.findall(sql)
    if not literals or set(literals) != {old_start, old_end}:
        return None, 'sql_date_literals_ambiguous'
    if (start, end) == (old_start, old_end):
        return None, 'original_window'
    if not sql.lstrip().upper().startswith(('SELECT ', 'WITH ')):
        return None, 'non_read_sql'
    if sql.count(';') > 1 or (';' in sql[:-1]):
        return None, 'multiple_statements'
    clone = copy.deepcopy(row)
    clone['request']['time']['start'] = start
    clone['request']['time']['end_exclusive'] = end
    clone['sql'] = DATE_RE.sub(lambda m: {old_start: start, old_end: end}[m.group()], sql)
    suffix = start[:7].replace('-', '')
    clone['id'] = f"{row['id']}-TMP-{suffix}"
    meta = clone['metadata']
    # Don't preserve claims that pertain to original SQL only.
    for key in ('postgres_validation','previous_postgres_validation', 'semantic_revalidation', 'semantic_review_status', 'semantic_review_version', 'validation_status'):
        meta.pop(key, None)
    meta.update({
        'dataset_version':'v1.7-temporal-candidates',
        'origin_id':row['id'],
        'source_case_id':f"{row['metadata'].get('source_case_id', row['id'])}:TMP:{suffix}",
        'template_id':f"{row['metadata'].get('template_id', row['id'])}:TMP:{suffix}",
        'split':'train',
        'synthetic_method':'bounded_month_parameter_substitution',
        'verification_status':'candidate_unverified',
        'semantic_family_id':row['metadata'].get('leakage_group', row['id']),
    })
    return clone, None


def build_rows():
    raw = SOURCE.read_bytes()
    original = [json.loads(line) for line in raw.decode('utf-8').splitlines() if line.strip()]
    assert len(original) == 100, 'Unexpected source train size'
    result, counts = [], Counter()
    seen = set()
    for row in original:
        for year, month in MONTHS:
            obj, error = candidate(row, *month_window(year,month))
            if error:
                counts[error] += 1
                continue
            key = (json.dumps(obj['request'], sort_keys=True), obj['sql'])
            if key in seen:
                counts['duplicate_request_and_sql'] += 1
                continue
            seen.add(key)
            result.append(obj)
            counts['candidates'] += 1
    ids = [r['id'] for r in result]
    assert len(ids) == len(set(ids)), 'Duplicate identifiers'
    manifest = {
        'source':'v1.6.3 train_100 only',
        'source_sha256':hashlib.sha256(raw).hexdigest(),
        'target_version':'v1.7-temporal-candidates',
        'source_train_examples':len(original),
        'distinct_source_temporal_cases':len(set(r['metadata']['origin_id'] for r in result)),
        'candidate_examples':len(result),
        'distinct_semantic_families':len(set(r['metadata']['semantic_family_id'] for r in result)),
        'months':[f'{y}-{m:02}' for y,m in MONTHS],
        'counts':dict(counts),
        'status':'UNVERIFIED; not suitable as independent evaluation data',
        'notes':'Do not split temporal variants across train/validation/test. Months may have no records and can produce degenerate training signal. No production data was exported.'
    }
    return result, manifest


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--build', action='store_true', help='Write only if destination does not exist')
    args=p.parse_args()
    rows, manifest=build_rows()
    print('=== XiYanSQL v1.7: expansión temporal controlada ===')
    print('Originales:',manifest['source_train_examples'])
    print('Fuentes temporales:',manifest['distinct_source_temporal_cases'])
    print('Candidatos generados:',manifest['candidate_examples'])
    print('Familias de fuga de datos:',manifest['distinct_semantic_families'])
    print('Rechazos:', {k:v for k,v in manifest['counts'].items() if k!='candidates'})
    print('Estado: CANDIDATOS, no Gold verificados')
    if not args.build:
        print('VISTA PREVIA: no se escribió ningún archivo')
        return
    OUT.mkdir(parents=True,exist_ok=True)
    dataset_path=OUT/'candidates.jsonl'
    report_path=OUT/'generation_report.json'
    if dataset_path.exists() or report_path.exists():
        raise FileExistsError('Output exists; refusing overwrite')
    with dataset_path.open('x',encoding='utf-8') as handle:
        for row in rows:
            handle.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')
    report_path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n', encoding='utf-8')
    print('Generado:',dataset_path)
    print('Reporte:',report_path)

if __name__=='__main__':
    main()
