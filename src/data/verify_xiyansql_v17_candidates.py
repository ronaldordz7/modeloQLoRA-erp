#!/usr/bin/env python3
"""Read-only PostgreSQL smoke verification for v1.7 temporal SQL candidates.

Execution success != Gold semantic validation. Never reads frozen validation/test.
"""
import argparse
import hashlib
import json
import os
import re
import time
from collections import Counter
from pathlib import Path

import psycopg
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'data/gold/v1.7_temporal_candidates/candidates.jsonl'
MANIFEST = SOURCE.with_name('generation_report.json')
OUT = ROOT / 'data/gold/v1.7_temporal_candidates'
REPORT = OUT / 'postgres_verification_report.json'
EXECUTABLE = OUT / 'executable_candidates.jsonl'
REJECTED = OUT / 'postgres_rejections.jsonl'
SQL_START = re.compile(r'^\s*(?:SELECT\b|WITH\b)', re.I)


def read_candidates():
    manifest = json.loads(MANIFEST.read_text(encoding='utf-8'))
    source = ROOT / 'data/raw/xiyansql_v1.6.3/splits/train_100.jsonl'
    assert hashlib.sha256(source.read_bytes()).hexdigest() == manifest['source_sha256'], 'Source hash changed'
    with SOURCE.open(encoding='utf-8') as fh:
        items = [json.loads(line) for line in fh if line.strip()]
    assert len(items) == manifest['candidate_examples'] == 1302, 'Unexpected candidate count'
    assert len({x['id'] for x in items}) == len(items), 'Duplicate IDs'
    # A source Gold record may not declare leakage_group. The generator then
    # uses its source ID as semantic_family_id; verify the exact same mapping.
    origins = {}
    for line in source.read_text(encoding='utf-8').splitlines():
        if not line.strip():
            continue
        base = json.loads(line)
        origin_id = base['id']
        assert origin_id not in origins, 'Duplicate source ID'
        origins[origin_id] = base.get('metadata', {}).get('leakage_group') or origin_id
    assert len(origins) == manifest['source_train_examples'] == 100, 'Unexpected source examples'
    for row in items:
        meta = row['metadata']
        origin_id = meta['origin_id']
        assert origin_id in origins, f'Unknown origin: {origin_id}'
        assert meta['semantic_family_id'] == origins[origin_id], f'Family mismatch: {row["id"]}'
        assert meta['split'] == 'train', 'Nontrain candidate'
    return items, manifest


def allowed(sql):
    sql = sql.strip()
    # Only generator-derived, single SELECT/CTE statements; DB role and transaction are the true barriers.
    return bool(SQL_START.match(sql)) and sql.count(';') <= 1 and (';' not in sql or sql.endswith(';'))


def run(limit, save, timeout_ms):
    items, manifest = read_candidates()
    if save and limit is not None:
        raise SystemExit('To save a full verified batch, omit --limit.')
    if save and any(p.exists() for p in (REPORT, EXECUTABLE, REJECTED)):
        raise SystemExit('Verification output exists; refusing overwrite.')

    load_dotenv(ROOT / '.env')
    uri = os.getenv('DATABASE_URL_READONLY')
    if not uri:
        raise SystemExit('DATABASE_URL_READONLY is missing from .env')
    chosen = items if limit is None else items[:limit]
    accepted, rejected = [], []
    status = Counter()
    began = time.perf_counter()
    print('=== V1.7 POSTGRESQL READ-ONLY VERIFICATION ===', flush=True)
    print('Candidates:', len(chosen), '| timeout:', timeout_ms, 'ms', flush=True)

    with psycopg.connect(uri, connect_timeout=10, autocommit=True) as conn:
        # Assert each evaluation transaction is read-only; database-role permissions are managed separately.
        with conn.transaction():
            conn.execute('SET TRANSACTION READ ONLY')
            ro = conn.execute('SHOW transaction_read_only').fetchone()[0]
            if ro != 'on':
                raise RuntimeError('Cannot establish read-only transaction')
        for index, row in enumerate(chosen, 1):
            sql = row.get('sql', '')
            code, reason = None, None
            if not isinstance(sql, str) or not allowed(sql):
                reason = 'not_single_select'
            else:
                try:
                    with conn.transaction():
                        conn.execute('SET TRANSACTION READ ONLY')
                        conn.execute('SELECT set_config(%s, %s, true)', ('statement_timeout', str(timeout_ms)))
                        with conn.cursor() as cur:
                            cur.execute(sql)
                            if cur.description is None:
                                raise RuntimeError('Expected result set')
                            columns = len(cur.description)
                            # Never save or print actual accounting rows.
                            row_found = bool(cur.fetchmany(1))
                    status['executed'] += 1
                    if not row_found:
                        status['empty_result'] += 1
                    accepted.append(row)
                    if index % 100 == 0 or index == len(chosen):
                        print(f"{index}/{len(chosen)} processed | successful: {len(accepted)} | rejected: {len(rejected)}", flush=True)
                    continue
                except psycopg.Error as ex:
                    code = ex.sqlstate
                    reason = ('statement_timeout' if code == '57014' else 'postgres_error')
                except Exception:
                    reason = 'unexpected_execution_error'
            status[reason] += 1
            rejected.append({'id': row['id'], 'origin_id': row['metadata']['origin_id'],
                             'status': reason, 'sqlstate': code})
            if index % 100 == 0 or index == len(chosen):
                print(f'{index}/{len(chosen)} processed | successful: {len(accepted)} | rejected: {len(rejected)}', flush=True)
    report = {
        'dataset': 'v1.7_temporal_candidates',
        'source_sha256': manifest['source_sha256'],
        'candidates_checked': len(chosen),
        'executable_sql': len(accepted),
        'rejected': len(rejected),
        'counts': dict(status),
        'runtime_seconds': round(time.perf_counter() - began, 2),
        'status': 'EXECUTION CHECK ONLY; semantic correctness and diversity NOT established',
        'validation_test_used': False,
        'database_rows_exported': False,
    }
    print('\n=== SUMMARY ===')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if save:
        with EXECUTABLE.open('x', encoding='utf-8') as f:
            for row in accepted:
                f.write(json.dumps(row, ensure_ascii=False) + '\n')
        with REJECTED.open('x', encoding='utf-8') as f:
            for row in rejected:
                f.write(json.dumps(row, ensure_ascii=False) + '\n')
        with REPORT.open('x', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
            f.write('\n')
        print('Saved:', EXECUTABLE, REJECTED, REPORT, sep='\n')
    else:
        print('Preview only; no files written.')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--limit', type=int, default=None)
    ap.add_argument('--save', action='store_true')
    ap.add_argument('--timeout-ms', type=int, default=2500)
    args = ap.parse_args()
    if args.limit is not None and args.limit < 1:
        ap.error('--limit must be >= 1')
    if not 100 <= args.timeout_ms <= 10000:
        ap.error('--timeout-ms must be between 100 and 10000')
    run(args.limit, args.save, args.timeout_ms)
