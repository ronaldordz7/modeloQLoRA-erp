#!/usr/bin/env python3
"""Auditoría read-only de entrenamiento v1.6.3 y evaluación base/QLoRA.
No usa Gold de validación para fabricar entradas. No consulta PostgreSQL.
Por defecto imprime el resumen sin escribir. --save guarda reporte nuevo sin sobrescribir.
"""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRAIN = ROOT / 'data/raw/xiyansql_v1.6.3/splits/train_100.jsonl'
EVAL = ROOT / 'outputs/metrics/xiyansql_v163_json_v10_qlora_execution.json'
OUTPUT = ROOT / 'outputs/metrics/audit_qlora_v163_json_v10.json'

FAILURE_CATEGORIES = {
    'LB-GOLD-0026': ['missing_output_column', 'null_sorting_not_guaranteed'],
    'LB-GOLD-0027': ['missing_required_inequality_condition'],
    'LB-GOLD-0047': ['null_aggregate_without_coalesce'],
    'LB-GOLD-0003': ['missing_output_column'],
}
UNCERTAIN_MATCHES = {
    'LB-GOLD-0046': ['same_current_result_not_proof_of_semantic_equivalence', 'null_aggregate_without_coalesce'],
}

def load_jsonl(p):
    with p.open(encoding='utf-8') as f:
        return [json.loads(line) for line in f if line.strip()]

def build_report():
    if not TRAIN.is_file() or not EVAL.is_file():
        raise FileNotFoundError('Falta train_100.jsonl o el reporte de evaluación QLoRA; no se creó ningún archivo.')
    rows = load_jsonl(TRAIN)
    evaluation = json.loads(EVAL.read_text(encoding='utf-8'))
    cases = evaluation.get('cases', [])
    if len(rows) != 100 or len(cases) != 7:
        raise ValueError('Cantidades inesperadas: se esperaban 100 train y 7 eval.')
    if len({r['id'] for r in rows}) != len(rows):
        raise ValueError('IDs de entrenamiento duplicados')
    dist = {name: Counter() for name in ('domain','intent','difficulty','sql_family','metric','condition','dimension','leakage_group')}
    coverage = Counter()
    for r in rows:
        req, meta, sql = r['request'], r['metadata'], r['sql'].upper()
        for name,key in (('domain','domain'),('difficulty','difficulty'),('sql_family','sql_family'),('leakage_group','leakage_group')):
            dist[name][str(meta.get(key) or '<missing>')] += 1
        dist['intent'][str(req.get('intent'))] += 1
        for name,key in (('metric','metrics'),('condition','conditions'),('dimension','dimensions')):
            for v in req.get(key) or []:
                dist[name][str(v)] += 1
        for label, token in [('join',' JOIN '),('left_join',' LEFT JOIN '),('group_by',' GROUP BY '),('having',' HAVING '),('coalesce','COALESCE('),('is_not_null',' IS NOT NULL'),('inequality',' <> '),('nulls_last',' NULLS LAST'),('cte','WITH '),('case','CASE '),('distinct','DISTINCT '),('window',' OVER ('),('union',' UNION ')]:
            if token in ('WITH ',) and not sql.lstrip().startswith(token):
                continue
            if token in sql:
                coverage[label] += 1
    results = []
    for c in cases:
        id_ = c['id']
        b = c.get('results', {}).get('base_json', {})
        q = c.get('results', {}).get('qlora_json', {})
        results.append({
            'id': id_,
            'base_status': b.get('status'),
            'qlora_status': q.get('status'),
            'qlora_failure_hypotheses_from_console_sql': FAILURE_CATEGORIES.get(id_, []),
            'matching_sql_semantic_caveats': UNCERTAIN_MATCHES.get(id_, []),
            'evaluator_reason': q.get('reason'),
            'column_names_equal': q.get('column_names_equal'),
        })
    return {
        'experiment': 'xiyansql_v163_json_v10',
        'methodology': 'Descriptiva, sin reentrenar ni consultar la BD. SQL QLoRA inspeccionado desde salida terminal del experimento (no conservado en JSON).',
        'train_examples': len(rows),
        'train_distribution': {k: dict(v.most_common()) for k,v in dist.items()},
        'training_sql_pattern_counts_heuristic': dict(coverage),
        'evaluation_summary': evaluation.get('summary', {}),
        'validation_cases': results,
        'recommendation': 'No añadir SQL de validación a train. Evaluar primero con casos sintéticos independientes y auditoría de condiciones/proyecciones; después ampliar Gold de train por familias deficitarias.',
        'limitations': [
            'El SQL de evaluación QLoRA no consta en el reporte guardado; las categorías semánticas se basan en la salida terminal compartida.',
            'Las frecuencias SQL son heurísticas de texto, no análisis sintáctico.',
            'Coincidencia por ejecución en una instantánea no prueba equivalencia semántica.',
            'La validación de siete casos no es test final y ya fue utilizada durante el desarrollo.',
            'No se inspeccionó el test congelado.'
        ]
    }

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--save', action='store_true', help='Guarda un único reporte de auditoría sin sobrescribir')
    args = parser.parse_args()
    r = build_report()
    print('=== AUDITORÍA QLORA v1.6.3 / CONTRATO JSON 1.0 ===')
    print('Train:',r['train_examples'])
    print('Intenciones:',r['train_distribution']['intent'])
    print('Patrones SQL (heurísticos):',r['training_sql_pattern_counts_heuristic'])
    print('Evaluación emparejada:',r['evaluation_summary'])
    print('\n=== CASOS DE VALIDACIÓN ===')
    for c in r['validation_cases']:
        tags=c['qlora_failure_hypotheses_from_console_sql']+c['matching_sql_semantic_caveats']
        print(f"{c['id']} | base={c['base_status']} | qlora={c['qlora_status']} | {', '.join(tags) or 'sin etiqueta semántica adicional'}")
    if args.save:
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        with OUTPUT.open('x',encoding='utf-8') as f:
            json.dump(r,f,ensure_ascii=False,indent=2)
            f.write('\n')
        print('\nREPORTE:',OUTPUT)
    else:
        print('\nMODO VISTA PREVIA: no se escribió ningún archivo.')

if __name__ == '__main__':
    main()
