#!/usr/bin/env python3
"""Verificación offline v1.8.3: NO entrena ni usa PostgreSQL real."""
import json, re, sqlite3, sys, hashlib
from pathlib import Path

train=Path('data/processed/v1.8.3_saldo_contract/train_xiyansql.jsonl')
manifest=Path('audits/v1.8.3_saldo_contract/manifest.json')
if not train.exists() or not manifest.exists():
    raise SystemExit('Faltan archivos v1.8.3: ejecutar desde la raíz de modeloQLoRA')
raw=train.read_bytes()
m=json.loads(manifest.read_text(encoding='utf-8'))
assert hashlib.sha256(raw).hexdigest()==m['sha256_training']
rows=[json.loads(s) for s in raw.decode().splitlines() if s]
assert len(rows)==424 and len({r['id'] for r in rows})==424
new=[r for r in rows if r['id'].startswith('LB-V183-SALDO-CONTRATO-')]
assert len(new)==24
assert not any('-SEM-' in r['id'] for r in rows)
assert len([r for r in rows if r not in new])==400

try:
    from sqlglot import parse_one, exp
except ImportError:
    raise SystemExit('Ejecutar con ./venvQLoRA/bin/python (requiere sqlglot)')

codes=['1011','101','201','401']
cx=sqlite3.connect(':memory:')
cx.executescript("""CREATE TABLE accounting_account(id INTEGER PRIMARY KEY, code TEXT, type TEXT);
CREATE TABLE journal_entry(id INTEGER PRIMARY KEY, entry_date TEXT, status INTEGER);
CREATE TABLE journal_entry_detail(id INTEGER PRIMARY KEY, entry_id INTEGER, account_id INTEGER, debit DECIMAL, credit DECIMAL);""")
for j,code in enumerate(codes):
    cx.execute('INSERT INTO accounting_account VALUES(?,?,?)',(j+1,code,'Activo' if j<2 else 'Pasivo'))
id_e=id_d=1
for month in range(1,7):
    for j,code in enumerate(codes):
        for status,debit,credit,day in ((1,month*100+j,month*10+j,15),(0,900,400,20)):
            cx.execute('INSERT INTO journal_entry VALUES(?,?,?)',(id_e,f'2026-{month:02d}-{day:02d}',status))
            cx.execute('INSERT INTO journal_entry_detail VALUES(?,?,?,?,?)',(id_d,id_e,j+1,debit,credit))
            id_e+=1;id_d+=1
cx.commit()

for r in new:
    assert r['dialect'].lower() in ('postgres','postgresql')
    u=next(msg['content'] for msg in r['messages'] if msg['role']=='user')
    s=next(msg['content'] for msg in r['messages'] if msg['role']=='assistant')
    reqs=re.findall(r'\{[^\n]*\}',u)
    assert len(reqs)==2 and reqs[0]==reqs[1]
    q=json.loads(reqs[0])
    assert q['domain']=='accounting' and q['intent']=='aggregate'
    assert q['subject']=='accounting_account' and q['metrics']==['total_debit','total_credit']
    assert q['dimensions']==['accounting_account','account_type']
    assert q['group_by']==['accounting_account'] and q['order_by']==[] and q['conditions']==[]
    assert len(q['filters'])==1 and q['filters'][0]['field']=='account_code'
    code=q['filters'][0]['value'];assert code in codes
    t=q['time']; assert t['concept']=='journal_entry_date' and t['start']<t['end_exclusive']
    assert 'journal_entry.status' not in u and '(status:BOOLEAN)' not in u
    assert 'Filter the requested account by accounting_account.code.' in u
    ast=parse_one(s,read='postgres')
    assert isinstance(ast,exp.Select) and not ast.args.get('with_') and not ast.find(exp.Subquery,exp.Coalesce,exp.Union)
    assert ast.args['from_'].this.name=='journal_entry_detail'
    assert len(ast.args.get('joins') or [])==2 and all(not x.side and x.args.get('on') is not None for x in ast.args['joins'])
    assert ast.args.get('group') is not None
    aliases={p.alias:p.this for p in ast.expressions if isinstance(p,exp.Alias)}
    assert {'total_debit','total_credit','account_code','account_type'}<=aliases.keys()
    assert all(isinstance(aliases[k],exp.Sum) for k in ('total_debit','total_credit'))
    # SQLite only as an isolated behavior unit test, never as PostgreSQL EX or business certification.
    sqlite_sql=re.sub(r"\bDATE\s*'([0-9]{4}-[0-9]{2}-[0-9]{2})'",r"'\1'",s)
    month=int(t['start'][5:7]);j=codes.index(code)
    got=cx.execute(sqlite_sql).fetchall()
    expected=(code,'Activo' if j<2 else 'Pasivo',month*100+j+900,month*10+j+400)
    assert len(got)==1 and tuple(got[0])==expected,(r['id'],got,expected)
    # Simulates P-4 filtering in the query, not the production injection implementation.
    post_filter=sqlite_sql.replace(' GROUP BY ', ' AND je.status = 1 GROUP BY ')
    got_p4=cx.execute(post_filter).fetchall()
    expected_p4=(code,'Activo' if j<2 else 'Pasivo',month*100+j,month*10+j)
    assert len(got_p4)==1 and tuple(got_p4[0])==expected_p4,(r['id'],got_p4,expected_p4)

# Empty-period behavior is essential: return no row, not zero for a missing account balance.
test_sql=next(msg['content'] for msg in new[0]['messages'] if msg['role']=='assistant')
q2=re.sub(r"DATE\s*'2026-01-01'", "'2028-01-01'", test_sql)
q2=re.sub(r"DATE\s*'2026-02-01'", "'2028-02-01'", q2)
assert cx.execute(q2).fetchall()==[]

print('AUDITORIA OFFLINE v1.8.3: OK')
print('Entrenamiento: 424 (400 v1.7 + 24 ejemplos contractuales)')
print('Contratos y AST: 24/24; prueba sintética SQLite: 24/24; P-4 simulada: 24/24')
print('Sin datos -> sin fila: OK')
print('PostgreSQL real: NO evaluado; validación de negocio: PENDIENTE; GPU: NO utilizada')
