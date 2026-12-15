"""Verifica cobertura y procedencia del borrador del catálogo de condiciones.

Solo lee train_100.jsonl y condition_catalog_v1.1_draft.json.
No consulta validation/test, no hace conexiones y no modifica Gold.
"""
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRAIN = ROOT / 'data/raw/xiyansql_v1.6.3/splits/train_100.jsonl'
CATALOG = ROOT / 'configs/condition_catalog_v1.1_draft.json'


def main():
    with TRAIN.open(encoding='utf-8') as file:
        rows = [json.loads(line) for line in file if line.strip()]
    with CATALOG.open(encoding='utf-8') as file:
        catalog = json.load(file)

    if catalog.get('status') != 'supported_by_train_evidence_pending_business_approval':
        raise ValueError('Estado del catálogo inesperado; requiere revisión manual')
    if catalog.get('scope') != 'train_only':
        raise ValueError('El catálogo debe proceder exclusivamente del train')

    definitions = catalog.get('conditions', {})
    by_id = {r['id']: r for r in rows}
    if len(by_id) != len(rows):
        raise ValueError('IDs repetidos en train')

    encountered = Counter()
    errors = []
    for r in rows:
        req = r['request']
        for code in req.get('conditions') or []:
            subject = req['subject']
            encountered[(code, subject)] += 1
            variant = definitions.get(code, {}).get('contexts', {}).get(subject)
            if variant is None:
                errors.append(f"{r['id']}: falta definición de {code} para {subject}")
                continue
            if not isinstance(variant.get('meaning'), str) or not variant['meaning'].strip():
                errors.append(f"{code}/{subject}: definición vacía")
            found = {entry['case_id'] for entry in variant.get('source_cases', [])}
            if r['id'] not in found:
                errors.append(f"{r['id']}: falta trazabilidad {code}/{subject}")

    for code, condition in definitions.items():
        for subject, variant in condition.get('contexts', {}).items():
            evidence = variant.get('source_cases', [])
            if not evidence:
                errors.append(f'{code}/{subject}: sin casos fuente')
            for entry in evidence:
                case_id = entry.get('case_id')
                row = by_id.get(case_id)
                if row is None or code not in (row['request'].get('conditions') or []) or row['request']['subject'] != subject:
                    errors.append(f'{code}/{subject}: referencia inválida {case_id}')
                    continue
                if sorted(entry.get('rule_ids', [])) != sorted(row.get('metadata', {}).get('business_rules', [])):
                    errors.append(f'{code}/{subject}: reglas de negocio distintas en {case_id}')
            if (code, subject) not in encountered:
                errors.append(f'{code}/{subject}: variante no utilizada en train')

    print('=== VERIFICACIÓN CATÁLOGO DE CONDICIONES v1.1 ===')
    print('Registros train:', len(rows))
    print('Condiciones distintas:', len({code for code, _ in encountered}))
    print('Variantes por subject:', len(encountered))
    print('Usos cubiertos:', sum(encountered.values()))
    print('Estado:', catalog.get('status'))
    if errors:
        for error in errors:
            print('ERROR:', error)
        raise SystemExit(2)
    print('COBERTURA: OK')
    print('IMPORTANTE: definiciones pendientes de aprobación documental del negocio.')
    print('No se modificaron datasets.')


if __name__ == '__main__':
    main()
