#!/usr/bin/env python3
"""Recheck only prior v1.7 failures against PostgreSQL, with reconnection and checkpoint.

Reads no frozen validation/test; never overwrites original verification artifacts.
Execution success is NOT semantic Gold validation.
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
BASE = ROOT / 'data/gold/v1.7_temporal_candidates'
CANDIDATES = BASE / 'candidates.jsonl'
ORIGINAL_OK = BASE / 'executable_candidates.jsonl'
ORIGINAL_BAD = BASE / 'postgres_rejections.jsonl'
PREFIX = 'recheck_v17_rejections'
PROGRESS = BASE / (PREFIX + '.progress.json')
NEW_OK = BASE / (PREFIX + '_executable.jsonl')
NEW_BAD = BASE / (PREFIX + '_errors.jsonl')
REPORT = BASE / (PREFIX + '_report.json')
SQL_START = re.compile(r'^\s*(SELECT\b|WITH\b)', re.I)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_jsonl(path):
    with path.open(encoding='utf-8') as f:
        return [json.loads(s) for s in f if s.strip()]


def save_json_atomic(path, value):
    tmp = path.with_suffix(path.suffix + '.tmp')
    with tmp.open('x', encoding='utf-8') as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write('\n')
    os.replace(tmp, path)


def valid_sql(sql):
    if not isinstance(sql, str):
        return False
    s = sql.strip()
    return bool(SQL_START.match(s)) and s.count(';') <= 1 and (';' not in s or s.endswith(';'))


def open_connection(uri):
    return psycopg.connect(uri, connect_timeout=10, autocommit=True)


def evaluate(conn, sql, timeout_ms):
    with conn.transaction():
        conn.execute('SET TRANSACTION READ ONLY')
        conn.execute(f'SET LOCAL statement_timeout = {timeout_ms}')
        with conn.cursor() as cur:
            cur.execute(sql)
            if cur.description is None:
                raise ValueError('Query did not produce a result set')
            return bool(cur.fetchmany(1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--limit', type=int, help='Only inspect first N pending records; do not save')
    ap.add_argument('--timeout-ms', type=int, default=2500)
    ap.add_argument('--connection-batch', type=int, default=40)
    args = ap.parse_args()
    if not 100 <= args.timeout_ms <= 10000:
        ap.error('--timeout-ms must be 100..10000')
    if args.connection_batch < 1 or args.connection_batch > 100:
        ap.error('--connection-batch must be 1..100')
    if args.limit is not None and args.limit < 1:
        ap.error('--limit must be >= 1')
    for path in (CANDIDATES, ORIGINAL_OK, ORIGINAL_BAD):
        if not path.exists():
            raise SystemExit(f'Missing required file: {path}')
    if any(x.exists() for x in (NEW_OK, NEW_BAD, REPORT)):
        raise SystemExit('Final recheck outputs already exist. Refusing overwrite.')

    candidates = load_jsonl(CANDIDATES)
    ok = load_jsonl(ORIGINAL_OK)
    bad = load_jsonl(ORIGINAL_BAD)
    by_id = {x['id']: x for x in candidates}
    ok_ids = {x['id'] for x in ok}
    bad_ids = [x['id'] for x in bad]
    if len(by_id) != len(candidates) or len(ok_ids) != len(ok) or len(set(bad_ids)) != len(bad):
        raise SystemExit('Duplicate candidate/decision IDs')
    if ok_ids & set(bad_ids) or ok_ids | set(bad_ids) != set(by_id):
        raise SystemExit('Previous accepted/rejected split does not match all candidates')
    if len(candidates) != 1302 or len(bad_ids) != 769 or len(ok_ids) != 533:
        raise SystemExit('Unexpected count: inspect artifacts before continuing')
    fingerprint = {p.name: sha256(p) for p in (CANDIDATES, ORIGINAL_OK, ORIGINAL_BAD)}
    chosen = bad_ids if args.limit is None else bad_ids[:args.limit]

    load_dotenv(ROOT / '.env')
    uri = os.getenv('DATABASE_URL_READONLY')
    if not uri:
        raise SystemExit('DATABASE_URL_READONLY missing from .env')

    if args.limit is not None:
        results = []
        print(f'=== DIAGNOSTIC PREVIEW: {len(chosen)} previously rejected queries ===', flush=True)
    elif PROGRESS.exists():
        saved = json.loads(PROGRESS.read_text(encoding='utf-8'))
        if saved.get('source_hashes') != fingerprint:
            raise SystemExit('Input files changed since checkpoint; refusing resume')
        results = saved['results']
        if [r['id'] for r in results] != chosen[:len(results)]:
            raise SystemExit('Checkpoint IDs do not match rejected order')
        print(f'Resuming verified checkpoint at {len(results)}/{len(chosen)}', flush=True)
    else:
        results = []
        print(f'=== RESUME VERIFICATION: {len(chosen)} previously rejected queries ===', flush=True)

    conn = None
    session_count = 0
    start = time.perf_counter()
    try:
        for idx in range(len(results), len(chosen)):
            case_id = chosen[idx]
            sql = by_id[case_id].get('sql')
            if not valid_sql(sql):
                result = {'id': case_id, 'status': 'not_single_select'}
            else:
                result = None
                for attempt in range(3):
                    try:
                        if conn is None or conn.closed or session_count >= args.connection_batch:
                            if conn is not None:
                                conn.close()
                            conn = open_connection(uri)
                            session_count = 0
                        found = evaluate(conn, sql, args.timeout_ms)
                        session_count += 1
                        result = {'id': case_id, 'status': 'executed', 'empty_result': not found}
                        break
                    except (psycopg.Error, ValueError) as exc:
                        code = getattr(exc, 'sqlstate', None)
                        connection_problem = (isinstance(exc, psycopg.OperationalError)
                                              or code is None and isinstance(exc, psycopg.Error)
                                              or bool(code and code.startswith('08')))
                        if connection_problem:
                            if conn is not None:
                                try:
                                    conn.close()
                                except Exception:
                                    pass
                            conn = None
                            if attempt == 2:
                                raise RuntimeError(
                                    f'Connectivity failure after 3 tries at index {idx + 1}, '
                                    f'case {case_id}, type={type(exc).__name__}, sqlstate={code}. '
                                    'Progress has been checkpointed; stop and inspect connection.'
                                ) from exc
                            time.sleep(1 + attempt)
                            continue
                        result = {'id': case_id, 'status': 'postgres_error',
                                  'error_type': type(exc).__name__, 'sqlstate': code}
                        break
                if result is None:
                    raise RuntimeError(f'Internal verification error at {case_id}')
            results.append(result)
            if (idx + 1) % 25 == 0 or idx + 1 == len(chosen):
                counts = Counter(r['status'] for r in results)
                print(f'{idx + 1}/{len(chosen)} | executed={counts["executed"]} '
                      f'| errors={len(results) - counts["executed"]}', flush=True)
                if args.limit is None:
                    save_json_atomic(PROGRESS, {'source_hashes': fingerprint, 'results': results})
    finally:
        if conn is not None:
            conn.close()

    counts = Counter(r['status'] for r in results)
    print('=== RECHECK SUMMARY ===')
    print('Original accepted (preserved):', len(ok))
    print('Pending checked:', len(results))
    print('Newly executable:', counts['executed'])
    print('Still errors:', len(results) - counts['executed'])
    print('Elapsed seconds:', round(time.perf_counter() - start, 2))
    if args.limit is not None:
        print('PREVIEW ONLY: no files written')
        return

    with NEW_OK.open('x', encoding='utf-8') as f:
        for r in results:
            if r['status'] == 'executed':
                f.write(json.dumps(by_id[r['id']], ensure_ascii=False) + '\n')
    with NEW_BAD.open('x', encoding='utf-8') as f:
        for r in results:
            if r['status'] != 'executed':
                f.write(json.dumps(r, ensure_ascii=False) + '\n')
    save_json_atomic(REPORT, {
        'source_hashes': fingerprint,
        'original_accepted': len(ok),
        'rechecked': len(results),
        'new_executable': counts['executed'],
        'remaining_errors': len(results) - counts['executed'],
        'total_executable': len(ok) + counts['executed'],
        'status': 'EXECUTION CHECK ONLY; semantic correctness NOT established',
        'validation_test_used': False,
        'database_rows_exported': False,
    })
    PROGRESS.unlink(missing_ok=True)
    print('Saved:', NEW_OK, NEW_BAD, REPORT, sep='\n')


if __name__ == '__main__':
    main()
