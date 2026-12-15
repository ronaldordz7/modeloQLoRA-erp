"""Candidatos auditables de políticas del contrato JSON v1.1 (solo train).

Lee exclusivamente request, db_schema y el catálogo autorizado. No accede
al campo sql, a validation ni a test. No modifica Gold ni políticas existentes.
Genera UN reporte JSON con marcadores de revisión, no una migración aprobada.
"""

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRAIN = ROOT / 'data/raw/xiyansql_v1.6.3/splits/train_100.jsonl'
METRICS = ROOT / 'data/raw/xiyansql_v1.6.3/rules/metrics_catalog_v0.3.json'
REPORT = ROOT / 'outputs/metrics/request_contract_v1.1_review_candidates.json'

# Sugerencias de identidad por dimensión, no reglas autorizadas.
# Cada candidato solo aparece si la columna existe en db_schema del caso.
IDENTITIES = {
    'supply': ['supply.id', 'supply.name', 'supply.unit_of_measure'],
    'supplier': ['supplier.id', 'supplier.business_name'],
    'customer': ['customer.id', 'customer.first_name', 'customer.last_name'],
    'dish': ['dish.id', 'dish.name'],
    'payment_type': ['payment_type.id', 'payment_type.name'],
    'accounting_account': ['accounting_account.id', 'accounting_account.code', 'accounting_account.name'],
    'journal_entry': ['journal_entry.id', 'journal_entry.entry_date'],
    'sales_invoice': ['sales_invoice.id', 'sales_invoice.series', 'sales_invoice.number'],
    'purchase_invoice': ['purchase_invoice.id', 'purchase_invoice.series', 'purchase_invoice.number'],
    'sales_order': ['sales_order.id', 'sales_order.code'],
    'purchase_order_item': ['purchase_order_item.id'],
    'inventory_movement': ['inventory_movement.id'],
}

# Dimensiones que se almacenan como campos, no como tablas.
SCALAR_DIMENSIONS = {
    'voucher_type': 'voucher_type',
    'order_type': 'order_type',
    'movement_type': 'movement_type',
    'book': 'book',
    'account_type': 'type',
}


def parse_schema(schema):
    fields = {}
    for table, body in re.findall(
        r'# Table:\s*([A-Za-z_]\w*)\s*\n\s*\[(.*?)\]',
        schema, flags=re.S,
    ):
        for col, dtype in re.findall(
            r'\(\s*([A-Za-z_]\w*)\s*:\s*([^,\)]+)', body
        ):
            fields[f'{table}.{col}'] = dtype.strip().upper()
    return fields


def candidate_fields(dimension, schema_fields):
    if dimension in IDENTITIES:
        available = [field for field in IDENTITIES[dimension] if field in schema_fields]
        return available, [] if available else [f'identity_absent_in_schema:{dimension}']
    if dimension in SCALAR_DIMENSIONS:
        suffix = '.' + SCALAR_DIMENSIONS[dimension]
        matches = sorted(field for field in schema_fields if field.endswith(suffix))
        if len(matches) == 1:
            return matches, []
        if len(matches) > 1:
            return [], [f'ambiguous_dimension:{dimension}']
        return [], [f'dimension_field_not_in_schema:{dimension}']
    return [], [f'dimension_policy_not_defined:{dimension}']


def unique_ordered(items):
    return list(dict.fromkeys(items))


def build_report():
    dataset = TRAIN.read_bytes()
    rows = [json.loads(line) for line in dataset.splitlines() if line.strip()]
    if len(rows) != 100 or len({r['id'] for r in rows}) != 100:
        raise ValueError('Expected exactly 100 unique training cases')
    metrics = {item['id']: item for item in json.loads(METRICS.read_text(encoding='utf-8'))}
    items = []
    groups = defaultdict(list)
    date_counts = Counter()
    projection_counts = Counter()
    problems = Counter()
    for record in rows:
        # Never access record['sql'] or record['metadata']['template_id'].
        req = record['request']
        available = parse_schema(record['db_schema'])
        proposed = []
        issues = []
        for dimension in req.get('dimensions') or []:
            suggestions, problems_for_dim = candidate_fields(dimension, available)
            proposed.extend(suggestions)
            issues.extend(problems_for_dim)
        for metric in req.get('metrics') or []:
            if metrics.get(metric, {}).get('status') in {'enabled', 'limited'}:
                proposed.append(metric)
            else:
                issues.append(f'metric_not_permitted:{metric}')
        proposed = unique_ordered(proposed)
        projection_counts['candidate_present' if proposed else 'candidate_empty'] += 1

        time = req.get('time')
        time_candidate = []
        if isinstance(time, dict) and time.get('concept') == 'date':
            temporal = sorted(
                f for f, dtype in available.items()
                if dtype.startswith('DATE') or dtype.startswith('TIMESTAMP')
            )
            if len(temporal) == 1:
                time_candidate = [
                    {'scope': 'request_period', 'concept': 'date', 'field': temporal[0]}
                ]
                date_counts['single_temporal_field'] += 1
            elif len(temporal) > 1:
                issues.append('multiple_temporal_sources_require_business_mapping')
                date_counts['multiple_temporal_fields'] += 1
            else:
                issues.append('no_temporal_field_in_schema')
                date_counts['no_temporal_field'] += 1
        elif isinstance(time, dict):
            date_counts['specific_or_other_time_concept'] += 1
        else:
            date_counts['no_time'] += 1

        if req.get('intent') in {'list', 'detail', 'ranking'}:
            issues.append('projection_may_require_additional_descriptive_fields')
        if req.get('intent') == 'comparison':
            issues.append('comparison_semantics_require_explicit_approval')
        problems.update(set(issues))

        row = {
            'id': record['id'],
            'intent': req.get('intent'),
            'subject': req.get('subject'),
            'metrics_requested': req.get('metrics') or [],
            'dimensions_requested': req.get('dimensions') or [],
            'output_fields_candidate_unapproved': proposed,
            'time_concept': time.get('concept') if isinstance(time, dict) else None,
            'time_sources_candidate_unapproved': time_candidate,
            'temporal_schema_fields': sorted(
                f for f, dtype in available.items()
                if dtype.startswith('DATE') or dtype.startswith('TIMESTAMP')
            ),
            'review_flags': sorted(set(issues)),
            'business_approval': 'pending',
        }
        items.append(row)
        signature = json.dumps(
            {'intent': req.get('intent'), 'subject': req.get('subject'),
             'dimensions': req.get('dimensions') or []},
            ensure_ascii=False, sort_keys=True,
        )
        groups[signature].append(record['id'])

    return {
        'status': 'candidates_only_not_approved',
        'source': str(TRAIN.relative_to(ROOT)),
        'source_sha256': hashlib.sha256(dataset).hexdigest(),
        'methodology': (
            'Uses only request, db_schema and authorized metrics catalog. '
            'Identity fields are suggested display policies, not Gold-derived answers. '
            'No SQL Gold, validation or test used. Approve manually before applying.'
        ),
        'summary': {
            'records': len(items),
            'projection_patterns_intent_subject_dimensions': len(groups),
            'projection_candidates': dict(projection_counts),
            'time_cases': dict(date_counts),
            'review_flags_count': dict(problems),
        },
        'groups': [
            {'pattern': json.loads(signature), 'case_ids': ids, 'count': len(ids)}
            for signature, ids in sorted(groups.items(), key=lambda item: (-len(item[1]), item[0]))
        ],
        'cases': items,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dry-run', action='store_true', help='Only show summary')
    args = p.parse_args()
    report = build_report()
    summary = report['summary']
    print('=== PROPUESTAS DE POLITICAS JSON v1.1 ===')
    print('Registros de train:', summary['records'])
    print('Patrones proyeccion (intent/subject/dimensions):',
          summary['projection_patterns_intent_subject_dimensions'])
    print('Candidatos de proyeccion:', summary['projection_candidates'])
    print('Origen temporal:', summary['time_cases'])
    print('Borrador SIN APROBAR; NO apto para entrenamiento.')
    if args.dry_run:
        print('VISTA PREVIA: no se escribieron archivos.')
        return
    if REPORT.exists():
        raise SystemExit('Reporte ya existe; se preserva y no se sobrescribe: ' + str(REPORT))
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    with REPORT.open('x', encoding='utf-8') as out:
        json.dump(report, out, ensure_ascii=False, indent=2)
        out.write('\n')
    print('Reporte guardado:', REPORT.relative_to(ROOT))
    print('Los datos fuente y las políticas existentes permanecen intactos.')


if __name__ == '__main__':
    main()
