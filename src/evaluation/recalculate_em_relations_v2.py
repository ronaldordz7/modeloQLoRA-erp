#!/usr/bin/env python3
"""Audita el Exact Match existente sin GPU, PostgreSQL ni reentrenamiento.

Conserva EM estricto y EM lexical original, e incorpora una variante limitada:
EM normalizado-AS-relacion: quita SOLAMENTE el AS opcional entre una tabla
simple (FROM/JOIN) y su alias. No renombra alias, no elimina SELECT AS,
no reordena columnas ni filtros, ni altera NULLS FIRST/LAST.

NO equivale a Exact Set Match estructural ni a equivalencia semantica.
Lee solo los cuatro reportes Exact Match previamente generados.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from evaluate_exact_match_xiyansql import sql_tokens

ROOT = Path(__file__).resolve().parents[2]
METRICS = ROOT / 'outputs/metrics'
STEMS = (
    'xiyansql_base_json',
    'xiyansql_v163_json_v10',
    'xiyansql_v17_json_v10_balanced',
    'xiyansql_v171_json_v10_semantic',
)
IDS = {
    'LB-GOLD-0008', 'LB-GOLD-0039', 'LB-GOLD-0026', 'LB-GOLD-0027',
    'LB-GOLD-0046', 'LB-GOLD-0047', 'LB-GOLD-0003',
}


def is_sql_identifier(token: str) -> bool:
    if token.startswith('"') and token.endswith('"') and len(token) > 2:
        return True
    if not token or not (token[0].isalpha() or token[0] == '_'):
        return False
    return all(ch.isalnum() or ch in '_$' for ch in token)


def without_optional_relation_as(sql: str) -> tuple[str, ...]:
    """Ignora `AS` únicamente en `FROM tabla AS alias` y `JOIN tabla AS alias`.

    Soporta nombres calificados schema.tabla. Conserva el nombre exacto del
    alias y no cambia SELECT expr AS columna ni CAST(expr AS tipo).
    """
    tokens = sql_tokens(sql)
    skip: set[int] = set()
    for i, token in enumerate(tokens):
        if token not in ('from', 'join'):
            continue
        j = i + 1
        # FROM ONLY tabla y JOIN ONLY tabla permiten AS de alias.
        if j < len(tokens) and tokens[j] == 'only':
            j += 1
        if j >= len(tokens) or not is_sql_identifier(tokens[j]):
            continue
        j += 1
        while j + 1 < len(tokens) and tokens[j] == '.' and is_sql_identifier(tokens[j+1]):
            j += 2
        if j + 1 < len(tokens) and tokens[j] == 'as' and is_sql_identifier(tokens[j + 1]):
            skip.add(j)
    return tuple(token for i, token in enumerate(tokens) if i not in skip)


def ratio(x: int, n: int) -> str:
    return f'{x}/{n} ({100 * x / n:.2f}%)'


def audit() -> dict:
    rows = []
    validation_hash = None
    for stem in STEMS:
        path = METRICS / f'{stem}_exact_match.json'
        if not path.is_file():
            raise RuntimeError(f'Falta el reporte histórico: {path}')
        source = json.loads(path.read_text(encoding='utf-8'))
        if source.get('evaluation') != 'Text-to-SQL Exact Match (validation, JSON request 1.0)':
            raise RuntimeError(f'Reporte incompatible: {path}')
        items = source.get('cases')
        if not isinstance(items, list) or len(items) != 7 or {c.get('id') for c in items} != IDS:
            raise RuntimeError(f'Casos inesperados: {path}')
        if len(set(c['id'] for c in items)) != 7:
            raise RuntimeError(f'IDs duplicados: {path}')
        sha = source.get('validation_sha256')
        if not sha or (validation_hash is not None and validation_hash != sha):
            raise RuntimeError(f'Validaciones de diferente origen: {path}')
        validation_hash = sha
        new_count = 0
        strict_count = 0
        lexical_count = 0
        ex_count = 0
        deltas = []
        cases_out = []
        for case in items:
            gold, pred = case['gold_sql'], case['predicted_sql']
            strict = gold.strip() == pred.strip()
            lexical = sql_tokens(gold) == sql_tokens(pred)
            improved = without_optional_relation_as(gold) == without_optional_relation_as(pred)
            if strict != case['exact_match_textual'] or lexical != case['exact_match_normalized']:
                raise RuntimeError(f'Métricas originales inconsistentes para {case["id"]} ({path})')
            if lexical and not improved:
                raise RuntimeError(f'Inconsistencia en la normalización de {case["id"]}')
            strict_count += strict
            lexical_count += lexical
            new_count += improved
            if improved and not lexical:
                deltas.append(case['id'])
            ex_status = case.get('execution_status_existing_report')
            ex_count += ex_status in ('coincide', 'coincide_sin_filas')
            cases_out.append({
                'id': case['id'], 'exact_match_textual': strict,
                'exact_match_lexical_v1': lexical,
                'exact_match_relation_as_v2': improved,
                'historical_execution_status': ex_status,
            })
        rows.append({
            'model': source['model'], 'original_report': str(path.relative_to(ROOT)),
            'exact_match_textual': strict_count, 'exact_match_lexical_v1': lexical_count,
            'exact_match_relation_as_v2': new_count,
            'execution_accuracy_historical': ex_count,
            'new_matches_vs_lexical_v1': deltas,
            'cases': cases_out,
        })
    return {
        'evaluation': 'Exact Match reanalysis (relation AS tolerance, v2)',
        'validation_sha256': validation_hash,
        'num_validation_cases': 7,
        'models': rows,
        'definitions': {
            'exact_match_textual': 'SQL idéntico tras strip; métrica original intacta.',
            'exact_match_lexical_v1': 'Tokenización original sin normalización de AS; intacta.',
            'exact_match_relation_as_v2': 'Solo elimina AS opcional en alias de tablas tras FROM o JOIN; preserva alias, proyecciones, condiciones, orden, literales y NULLS LAST. No equivale a SQL AST exact set match.',
            'execution_accuracy_historical': 'Estados almacenados del experimento anterior; no se ejecutó PostgreSQL.',
        },
        'no_database_queries_executed': True,
        'no_model_inference': True,
        'test_split_used': False,
    }


def self_test() -> None:
    pairs_equal = [
        ('SELECT COUNT(t.id) FROM supply AS t', 'SELECT COUNT(t.id) FROM supply t'),
        ("SELECT x FROM public.supply AS t WHERE t.name = 'FROM x AS y'", "select x from public.supply t where t.name = 'FROM x AS y'"),
        ("SELECT COUNT(t.id) FROM supply AS t WHERE t.d >= DATE '2026-09-01'", "SELECT COUNT(t.id) FROM supply t WHERE t.d >= DATE'2026-09-01'"),
        ('SELECT x FROM s AS a JOIN t AS b ON a.id=b.id', 'SELECT x FROM s a JOIN t b ON a.id=b.id'),
    ]
    pairs_different = [
        ('SELECT a FROM t AS x', 'SELECT b FROM t x'),
        ('SELECT a FROM t AS x ORDER BY a NULLS LAST', 'SELECT a FROM t x ORDER BY a'),
        ('SELECT a AS v FROM t', 'SELECT a FROM t'),
        ('SELECT CAST(a AS numeric) FROM t', 'SELECT CAST(a numeric) FROM t'),
        ('SELECT a FROM t AS x', 'SELECT a FROM t AS y'),
        ('SELECT a FROM t WHERE a <> 0', 'SELECT a FROM t WHERE a IS NOT NULL'),
        ('SELECT SUM(a) FROM t', 'SELECT COALESCE(SUM(a),0) FROM t'),
        ('SELECT a FROM t AS x', 'SELECT a FROM t AS x ORDER BY a'),
    ]
    for a, b in pairs_equal:
        assert without_optional_relation_as(a) == without_optional_relation_as(b), (a, b)
    for a, b in pairs_different:
        assert without_optional_relation_as(a) != without_optional_relation_as(b), (a, b)
    print(f'SELF-TEST: OK ({len(pairs_equal)} equivalencias superficiales, {len(pairs_different)} diferencias preservadas)')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--self-test', action='store_true')
    parser.add_argument('--save', action='store_true', help='Guarda informe v2 sin sobreescribir los v1')
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    result = audit()
    print('=== COMPARACIÓN EXACT MATCH (VALIDACIÓN, 7 CASOS) ===')
    print(f'{"Modelo":42} {"EM estricto":>12} {"EM léxico v1":>12} {"EM-AS v2":>12} {"EX histórico":>12}')
    for m in result['models']:
        print(f'{m["model"][-42:]:42} {m["exact_match_textual"]:>9}/7 {m["exact_match_lexical_v1"]:>9}/7 {m["exact_match_relation_as_v2"]:>9}/7 {m["execution_accuracy_historical"]:>9}/7')
        if m['new_matches_vs_lexical_v1']:
            print('  Solo diferencias de AS en alias de relación:', ', '.join(m['new_matches_vs_lexical_v1']))
    print('Los reportes originales permanecen intactos. No se consultó PostgreSQL ni se utilizó GPU o test.')
    if args.save:
        destination = METRICS / 'exact_match_relation_as_v2_comparison.json'
        if destination.exists():
            previous = json.loads(destination.read_text(encoding='utf-8'))
            if previous != result:
                raise RuntimeError(f'El reporte ya existe y difiere: {destination}')
            print('Reporte previamente generado, idéntico:', destination.relative_to(ROOT))
        else:
            with destination.open('x', encoding='utf-8') as f:
                json.dump(result, f, ensure_ascii=False, indent=2)
                f.write('\n')
            print('Reporte:', destination.relative_to(ROOT))


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, ValueError, KeyError, OSError) as error:
        raise SystemExit(f'ERROR: {error}')
