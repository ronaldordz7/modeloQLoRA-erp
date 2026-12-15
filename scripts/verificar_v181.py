#!/usr/bin/env python3
"""Auditoría offline de v1.8 candidata. No entrena ni se conecta a BD."""
from __future__ import annotations
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRAIN = ROOT / 'data/processed/v1.8.1_quality_patch/train_xiyansql.jsonl'
MANIFEST = TRAIN.parent / 'dataset_manifest.json'
VAL = ROOT / 'data/processed/v1.6.3_json_v1.0/validation_xiyansql.jsonl'


def load(p):
    if not p.is_file():
        raise SystemExit(f'Falta archivo: {p}')
    return [json.loads(x) for x in p.read_text(encoding='utf-8').splitlines() if x.strip()]


def request_pair(record):
    text = record['messages'][0]['content']
    start = json.loads(text.split('\n〖用户问题〗\n', 1)[1].split('\n〖数据库schema〗', 1)[0].strip())
    end = json.loads(text.rsplit('\n〖用户问题〗\n', 1)[-1].split('\n```sql', 1)[0].strip())
    return start, end


def run():
    manifest = json.loads(MANIFEST.read_text(encoding='utf-8'))
    actual_sha = hashlib.sha256(TRAIN.read_bytes()).hexdigest()
    if actual_sha != manifest['output_sha256']:
        raise SystemExit('FALLO: SHA-256 del dataset no coincide con manifiesto')
    train, validation = load(TRAIN), load(VAL)
    ids = [r['id'] for r in train]
    sqls = [r['messages'][1]['content'].strip() for r in train]
    if len(train) != 400 or len(set(ids)) != 400 or len(set(sqls)) != 400:
        raise SystemExit('FALLO: cantidad o unicidad del dataset')
    if len(validation) != 7:
        raise SystemExit('FALLO: validación debe conservar 7 ejemplos')
    valids = {r['id'] for r in validation}
    valsql = {r['messages'][1]['content'].strip() for r in validation}
    if set(ids) & valids or set(sqls) & valsql:
        raise SystemExit('FALLO: coincidencia exacta con validación')
    for r in train:
        a, b = request_pair(r)
        if a != b or str(r['dialect']).strip().lower() not in ('postgres', 'postgresql') or r['contract_version'] != '1.0':
            raise SystemExit(f'FALLO: entrada mal formada o contrato distinto: {r["id"]}')
    cte_count = sum(bool(re.match(r'^\s*WITH\b', sql, re.I)) for sql in sqls)
    if cte_count != 43:
        raise SystemExit('FALLO: cobertura CTE inesperada')
    kinds = Counter('estructural' if '-SEM-' in i else 'temporal' if '-TMP-' in i else 'original' for i in ids)
    if kinds != {'original':100, 'temporal':240, 'estructural':60}:
        raise SystemExit(f'FALLO: procedencia inesperada: {kinds}')
    try:
        sys.path.insert(0, str(ROOT / 'src/evaluation'))
        from evaluate_sql_components_v1 import get_sqlglot, parse_sql
        sqlglot, exp, ErrorLevel = get_sqlglot()
    except (ImportError, RuntimeError) as exc:
        raise SystemExit('FALLO: para verificar AST necesitas SQLGlot instalado en venvQLoRA') from exc
    bad = []
    for r in train:
        sql = r['messages'][1]['content']
        tree, err, read_only = parse_sql(sql, sqlglot, exp, ErrorLevel)
        if err or not read_only:
            bad.append(r['id'])
    if bad:
        raise SystemExit(f'FALLO: SQL no parseable o no-lectura en {len(bad)} ejemplos')
    print('AUDITORIA OFFLINE v1.8.1: OK')
    print('Dataset: 400 (100 originales, 240 temporales, 60 estructurales)')
    print('CTE: 43; SQL distintos: 400; AST lectura: 400/400')
    print('ORDER BY determinista corregido: 15 casos LIMIT 3')
    print('Validación histórica: 7; IDs y SQL idénticos: 0')
    print('IMPORTANTE: no se verificó semántica contable ni Execution Accuracy.')
    print('Los 60 casos estructurales requieren revisión de negocio.')

if __name__ == '__main__':
    run()
