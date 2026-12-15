#!/usr/bin/env python3
"""Read-only offline preflight: does not touch ERP, PostgreSQL, GPU or adapters."""
import hashlib, json, re, sys
from collections import Counter
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
TRAIN=ROOT/'data/processed/v1.9_curated_candidate/train_xiyansql.jsonl'
META=ROOT/'audits/v1.9_curated_candidate/manifest.json'
VAL=ROOT/'data/processed/v1.6.3_json_v1.0/validation_xiyansql.jsonl'

def read(path):
    return [json.loads(t) for t in path.read_text(encoding='utf-8').splitlines() if t.strip()]

def main():
    manifest=json.loads(META.read_text(encoding='utf-8'))
    assert hashlib.sha256(TRAIN.read_bytes()).hexdigest()==manifest['train_sha256'], 'dataset SHA256 mismatch'
    data=read(TRAIN); val=read(VAL)
    assert len(data)==400 and len(val)==7
    assert len({x['id'] for x in data})==400
    assert len({tuple(m['content'] for m in x['messages']) for x in data})==400
    assert not set(x['id'] for x in data)&set(x['id'] for x in val)
    assert not ({(x['messages'][0]['content'],x['messages'][1]['content']) for x in data}&
                {(x['messages'][0]['content'],x['messages'][1]['content']) for x in val})
    cats=Counter('original_gold' if re.fullmatch(r'LB-GOLD-\d{4}',x['id']) else
                 'temporal_verified_derivations' if '-TMP-' in x['id'] else
                 'saldo_contract_synthetic' if x['id'].startswith('LB-V183-SALDO-CONTRATO-') else
                 'structural_semantic_review_pending' if '-SEM-' in x['id'] else 'unknown'
                 for x in data)
    assert dict(cats)==manifest['partition'], (dict(cats),manifest['partition'])
    assert all([m['role'] for m in x['messages']]==['user','assistant'] for x in data)
    sys.path.insert(0,str(ROOT/'src/evaluation'))
    from evaluate_sql_components_v1 import get_sqlglot, parse_sql
    sg,exp,lev=get_sqlglot()
    cte=0
    for x in data:
        q=x['messages'][-1]['content']; ast,error,ro=parse_sql(q,sg,exp,lev)
        if ast is None or error or not ro:
            raise AssertionError(f'SQL no analizable o no read-only: {x["id"]}: {error}')
        cte+=int(q.lstrip().upper().startswith('WITH '))
    assert cte==43,(cte,43)
    print('V1.9 PREFLIGHT OFFLINE: OK')
    print('Total: 400 (100 Gold + 216 temporales + 24 saldo + 60 estructurales)')
    print('SQL validos y solo lectura: 400/400 | CTE: 43')
    print('Validacion: 7 historicos preservados; sin IDs ni mensajes completos coincidentes')
    print('ADVERTENCIA: 60 estructurales pendientes de revision semantica de negocio.')
    print('No se accedio a PostgreSQL, ERP, test congelado ni GPU.')

if __name__=='__main__':main()
