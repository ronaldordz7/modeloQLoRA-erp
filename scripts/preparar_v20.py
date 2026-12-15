#!/usr/bin/env python3
"""XiYanSQL v2.0 - staging, synthetic test, approval gate.
Only writes into modelQLoRA; NEVER imports ERP or queries PostgreSQL.
"""
import argparse
import csv
import hashlib
import json
import re
import sqlite3
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STAGING = ROOT / 'data/processed/v2.0_safe_base_400/train_xiyansql.jsonl'
PROPOSED = ROOT / 'data/candidates/v2.0_structural_review/proposed_20.jsonl'
REVIEW = ROOT / 'audits/v2.0/review_decisions.csv'
VALID = ROOT / 'data/processed/v1.6.3_json_v1.0/validation_xiyansql.jsonl'
FINAL = ROOT / 'data/processed/v2.0_reviewed_400/train_xiyansql.jsonl'
CONFIG = ROOT / 'configs/qlora_v20_reviewed_400.yaml'


def load(path):
    if not path.exists():
        raise RuntimeError('Falta archivo: ' + str(path))
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def user_request(rec):
    text = next(m['content'] for m in rec['messages'] if m['role'] == 'user')
    requests = re.findall(r'〖用户问题〗\n(\{[^\n]+\})', text)
    if len(requests) != 2:
        raise ValueError('Dos solicitudes esperadas en ' + rec['id'])
    parsed = [json.loads(s) for s in requests]
    if parsed[0] != parsed[1]:
        raise ValueError('Solicitud duplicada inconsistente en ' + rec['id'])
    return parsed[0]


def sql_of(rec):
    return next(m['content'] for m in rec['messages'] if m['role'] == 'assistant').strip()


def check_sql(rec, sqlglot, exp, ErrorLevel):
    # Explicitly reject multiple statements; prevent data modifications.
    try:
        asts = sqlglot.parse(sql_of(rec), read='postgres', error_level=ErrorLevel.RAISE)
        if len(asts) != 1 or not isinstance(asts[0], exp.Select):
            raise ValueError('No es un SELECT simple / WITH-SELECT unico')
        ast = asts[0]
        for t in ('Insert', 'Update', 'Delete', 'Create', 'Drop', 'Alter', 'Command', 'Merge', 'Copy', 'Truncate'):
            cls = getattr(exp, t, None)
            if cls is not None and ast.find(cls):
                raise ValueError('Sentencia prohibida: '+t)
        return ast
    except Exception as exc:
        raise RuntimeError('SQL no aprobado: '+rec['id']+' '+str(exc)) from exc


def check():
    import sqlglot
    from sqlglot import exp, ErrorLevel
    train = load(STAGING)
    candidates = load(PROPOSED)
    valid = load(VALID)
    if (len(train),len(candidates),len(valid)) != (400,20,7):
        raise RuntimeError('Cantidad inesperada de registros')
    train_ids = [r['id'] for r in train]
    candidate_ids = [r['id'] for r in candidates]
    if len(set(train_ids))!=400 or len(set(candidate_ids))!=20:
        raise RuntimeError('IDs duplicados')
    if set(train_ids) & set(candidate_ids):
        raise RuntimeError('Candidatos filtrados al entrenamiento')
    if len({json.dumps(r['messages'],ensure_ascii=False,sort_keys=True) for r in candidates})!=20:
        raise RuntimeError('Duplicados en candidatos estructurales')
    valids = {r['id'] for r in valid}
    if valids & (set(train_ids)|set(candidate_ids)):
        raise RuntimeError('Leakage ID con validación')
    train_messages = {json.dumps(r['messages'],ensure_ascii=False,sort_keys=True) for r in train}
    valid_messages = {json.dumps(r['messages'],ensure_ascii=False,sort_keys=True) for r in valid}
    candidate_messages = {json.dumps(r['messages'],ensure_ascii=False,sort_keys=True) for r in candidates}
    if (train_messages | candidate_messages) & valid_messages:
        raise RuntimeError('Leakage mensajes con validación')
    ctypes=Counter()
    for r in train+candidates:
        request = user_request(r)
        if not isinstance(request.get('metrics'),list) or not isinstance(request.get('order_by'),list):
            raise ValueError('Contrato request incorrecto '+r['id'])
        ast=check_sql(r,sqlglot,exp,ErrorLevel)
        ctypes['staging_cte' if r in train else 'proposal_cte'] += int(ast.find(exp.CTE) is not None)
    print('V2.0 PRECHECK OK')
    print('Staging: 400 (100 Gold + 276 temporales + 24 saldo)')
    print('Propuestas estructurales separadas:',len(candidates))
    print('CTE staging:',ctypes['staging_cte'],'| nuevas CTE propuestas:',ctypes['proposal_cte'])
    print('Validación histórica: 7; sin IDs ni mensajes idénticos')
    print('PostgreSQL, test congelado, ERP y GPU: NO utilizados')
    print('IMPORTANTE: 20 propuestas NO certificadas como Gold ni incluidas en train')


def sqlite_fixture():
    conn = sqlite3.connect(':memory:')
    conn.executescript('''
    CREATE TABLE accounting_account (id INTEGER PRIMARY KEY,parent_id INTEGER,code TEXT,name TEXT,type TEXT,active INTEGER);
    CREATE TABLE journal_entry (id INTEGER PRIMARY KEY,entry_date TEXT,status INTEGER,book TEXT,code TEXT);
    CREATE TABLE journal_entry_detail (id INTEGER PRIMARY KEY,entry_id INTEGER,account_id INTEGER,debit REAL,credit REAL);
    INSERT INTO accounting_account VALUES
    (1,NULL,'1011','Caja','ASSET',1),(2,NULL,'2011','Proveedores','LIABILITY',1),
    (3,NULL,'4011','Ventas','REVENUE',1),(4,NULL,'5011','Gastos','EXPENSE',1),
    (5,1,'1012','Banco','ASSET',1),(6,NULL,'8011','Inactiva','ASSET',0);
    INSERT INTO journal_entry VALUES
    (1,'2026-09-10',1,'GENERAL','E001'),(2,'2026-09-20',0,'GENERAL','E002'),
    (3,'2026-10-05',1,'PURCHASES','E003'),(4,'2026-10-07',1,'SALES','E004'),
    (5,'2026-10-15',1,'GENERAL','E005'),(6,'2026-11-02',1,'GENERAL','E006'),
    (7,'2026-10-20',1,'GENERAL','E007');
    INSERT INTO journal_entry_detail VALUES
    (1,1,1,100,0),(2,1,3,0,100),(3,2,1,40,0),(4,2,2,0,40),
    (5,3,5,60,0),(6,3,2,0,60),(7,4,1,120,0),(8,4,3,0,120),
    (9,5,1,30,0),(10,5,4,0,30),(11,6,1,20,0),(12,6,2,0,20),(13,7,1,10,0);
    ''')
    return conn


def smoke_synthetic():
    # No external DB access. We intentionally use SQLite-compatible date casting
    # only in the synthetic fixture; source SQL remains PostgreSQL unchanged.
    conn=sqlite_fixture()
    rows_by_id={}
    for r in load(PROPOSED):
        pg=sql_of(r)
        sqlite_sql = re.sub(r"\bDATE\s*'(\d{4}-\d{2}-\d{2})'",r"'\1'",pg,flags=re.I)
        try:
            cur=conn.execute(sqlite_sql)
            rows=cur.fetchall()
        except sqlite3.Error as exc:
            raise RuntimeError('Fallo SQL sintético en '+r['id']+': '+str(exc)) from exc
        rows_by_id[r['id']]=rows
        if not rows:
            raise RuntimeError('Caso sintético vacío: '+r['id'])
    # Independent spot-checks based on manually planted fixture values.
    assert rows_by_id['LB-V20-NEW-001'][0] == ('1011',160,0)
    assert rows_by_id['LB-V20-NEW-004'] == [('8011','Inactiva')]
    assert rows_by_id['LB-V20-NEW-007'][0] == ('GENERAL',2)
    assert rows_by_id['LB-V20-NEW-008'] == [(7,'E007',10,0)]
    assert rows_by_id['LB-V20-NEW-015'] == [('8011','Inactiva')]
    assert rows_by_id['LB-V20-NEW-018'] == [('1011','ASSET',160,0)]
    assert rows_by_id['LB-V20-NEW-019'] == [('SALES',120),('PURCHASES',60)]
    assert len(rows_by_id['LB-V20-NEW-020'])==5
    conn.close()
    print('PRUEBA SINTETICA: 20/20 consultas ejecutan y devuelven filas')
    print('Aserciones financieras independientes para 8 escenarios: OK')
    print('No certifica semántica del ERP ni resultados PostgreSQL')
    print('ERP y PostgreSQL: no utilizados')


def finalize():
    """Never generates a train-ready dataset without explicit human approvals."""
    import yaml
    from sqlglot import exp, ErrorLevel
    import sqlglot
    if FINAL.exists() or CONFIG.exists():
        raise RuntimeError('Salida existente, sin sobrescritura')
    check()
    smoke_synthetic()
    train=load(STAGING);candidates=load(PROPOSED)
    with REVIEW.open(newline='',encoding='utf-8') as f:
        review={r['id']:r for r in csv.DictReader(f)}
    if set(review)!={r['id'] for r in candidates}:
        raise RuntimeError('IDs de revisión no coinciden')
    pending=[rid for rid,d in review.items()
        if d['estado'].strip().upper()!='APROBADO' or not d['revisor'].strip() or len(d['evidencia'].strip())<12]
    if pending:
        raise RuntimeError('No se creó el dataset FINAL: '+str(len(pending))+' casos requieren aprobación de negocio y evidencia. Primer caso: '+pending[0])
    # Keep 100 original, 24 saldo, all existing 30 temporal CTE, 226 additional temporal;
    # remove 20 temporal from staging, replace by 20 independently reviewed new cases.
    originals=[r for r in train if re.fullmatch(r'LB-GOLD-\d{4}',r['id'])]
    # Final selection is id-agnostic for contract records; identify by complement of original + temporal.
    temporals=[r for r in train if '-TMP-' in r['id']]
    saldo=[r for r in train if r not in originals and r not in temporals]
    assert (len(originals),len(temporals),len(saldo))==(100,276,24)
    ctes=[r for r in temporals if check_sql(r,sqlglot,exp,ErrorLevel).find(exp.CTE)]
    keep=ctes+[r for r in temporals if r not in ctes][:256-len(ctes)]
    final=originals+keep+saldo+candidates
    assert len(final)==400 and len({r['id'] for r in final})==400
    FINAL.parent.mkdir(parents=True,exist_ok=True)
    # Validation path and trainer config cloned from immutable v1.7.
    source_config=ROOT/'configs/qlora_v17_json_v10_balanced.yaml'
    config=yaml.safe_load(source_config.read_text(encoding='utf-8'))
    config['experiment']['id']='xiyansql_v20_reviewed_400'
    config['dataset']['id']='v2.0_reviewed_400'
    config['dataset']['train_examples']=400
    config['paths']['train']=str(FINAL.relative_to(ROOT))
    data=''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in final)
    FINAL.write_text(data,encoding='utf-8')
    CONFIG.parent.mkdir(parents=True,exist_ok=True)
    CONFIG.write_text(yaml.safe_dump(config,sort_keys=False,allow_unicode=True),encoding='utf-8')
    digest=hashlib.sha256(FINAL.read_bytes()).hexdigest()
    print('Dataset v2.0 FINAL creado: 400 (100 originales + 256 temporales + 24 saldo + 20 nuevos revisados)')
    print('SHA256:',digest)
    print('Config:', CONFIG.relative_to(ROOT))
    print('Antes del entrenamiento: ampliar validación independiente y revisar compatibilidad del contrato')


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--mode',choices=['check','sqlite','finalize'],required=True)
    args=ap.parse_args()
    {'check':check,'sqlite':smoke_synthetic,'finalize':finalize}[args.mode]()

if __name__=='__main__': main()
