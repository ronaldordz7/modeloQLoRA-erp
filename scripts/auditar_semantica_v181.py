#!/usr/bin/env python3
"""Auditoria metamorfica de 60 transformaciones v1.8.1, sin tocar train/val/test.

Offline: Python stdlib, compara solicitudes y fragmentos SQL con sus padres Gold.
PostgreSQL: usa credenciales locales DATABASE_URL_READONLY; solo transacciones READ ONLY;
no registra ni imprime resultados financieros. Esta prueba NO certifica el Gold base.
"""
from __future__ import annotations
import argparse
import collections
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'data/processed/v1.7_json_v1.0_balanced/train_xiyansql.jsonl'
NEW = ROOT / 'data/processed/v1.8.1_quality_patch/train_xiyansql.jsonl'
REPORT = ROOT / 'audits/v1.8.1_quality_patch/revision_semantica_postgres.json'
MAX_ROWS = 2000

def read(path):
    return [json.loads(s) for s in path.read_text(encoding='utf-8').splitlines() if s.strip()]

def request(r):
    user = next(m['content'] for m in r['messages'] if m['role']=='user')
    return json.loads(user.split('\n〖用户问题〗\n',1)[1].split('\n〖数据库schema〗',1)[0])

def sql(r):
    return next(m['content'] for m in r['messages'] if m['role']=='assistant').strip()

def compact(s):
    return re.sub(r'\s+', ' ', s.strip()).strip()

def category(rid):
    if '-SEM-having_threshold_' in rid: return 'HAVING'
    if '-SEM-bounded_rank-' in rid: return 'LIMIT_3'
    if '-SEM-reverse_rank-' in rid: return 'REVERSE_ORDER'
    raise ValueError('Metodo de transformacion inesperado')

def order_segment(s):
    # Los 60 SQL seleccionados son SELECT sin CTE. ORDER BY final obligatorio.
    m = list(re.finditer(r'\bORDER\s+BY\b',s,re.I))
    if not m: raise ValueError('ORDER BY ausente')
    rest=s[m[-1].end():].strip().rstrip(';')
    rest=re.sub(r'\s+LIMIT\s+\d+\s*$','',rest,flags=re.I)
    return rest.strip()

def validate_derivation(parent, variant):
    original=sql(parent); current=sql(variant)
    a=request(parent); b=request(variant)
    kind=category(variant['id'])
    c={key:value for key,value in b.items()}
    if kind=='HAVING':
        added=[x for x in b.get('filters',[]) if x not in a.get('filters',[])]
        if len(added)!=1 or added[0].get('operator')!='gte' or added[0].get('value')!=10:
            raise ValueError('Filtro HAVING de solicitud no coincide')
        if added[0]['field'] not in b.get('metrics',[]):
            raise ValueError('Filtro HAVING no es metrica solicitada')
        c['filters']=a.get('filters',[])
        if not re.search(r'\bHAVING\b',current,re.I):
            raise ValueError('Falta HAVING')
        drop=re.sub(r'\s+HAVING\s+.+?(?=\s+ORDER\s+BY|\s+LIMIT\b|;\s*$)',
                    ' ', current, count=1,flags=re.I|re.S)
        if compact(drop)!=compact(original):
            raise ValueError('Ademas de HAVING se modifico SQL base')
    elif kind=='LIMIT_3':
        if b.get('limit')!=3 or not re.search(r'\bLIMIT\s+3\s*;?$',current,re.I):
            raise ValueError('El limite no es 3')
        c['limit']=a.get('limit')
        before_orig=original.upper().split(' ORDER BY ',1)[0]
        before_new=current.upper().split(' ORDER BY ',1)[0]
        if before_orig!=before_new:
            raise ValueError('Se modificaron SELECT/FROM/WHERE/GROUP/HAVING')
        ord_a=order_segment(original);ord_b=order_segment(current)
        if not ord_b.upper().startswith(ord_a.upper()):
            raise ValueError('Cambio el orden principal de SQL')
        trailing=ord_b[len(ord_a):].strip()
        if trailing and not re.fullmatch(r',\s*(?:\w+\.)?\w+\s+(?:ASC|DESC)',trailing,re.I):
            raise ValueError('Desempate no reconocido')
    else:
        if not b.get('order_by') or not a.get('order_by'):
            raise ValueError('ORDER BY ausente en contrato')
        original_dir=a['order_by'][0].get('direction','').lower()
        new_dir=b['order_by'][0].get('direction','').lower()
        if (original_dir,new_dir) not in (('asc','desc'),('desc','asc')):
            raise ValueError('Direccion no se invirtio')
        c['order_by']=a['order_by']
        before_orig=original.upper().split(' ORDER BY ',1)[0]
        before_new=current.upper().split(' ORDER BY ',1)[0]
        if before_orig!=before_new:
            raise ValueError('Se modifico SQL antes de ORDER BY')
        ord_a=order_segment(original);ord_b=order_segment(current)
        # Solo la direccion del primer componente es distinta.
        first_a=ord_a.split(',',1)[0].strip()
        first_b=ord_b.split(',',1)[0].strip()
        rest_a=ord_a.partition(',')[2].strip()
        rest_b=ord_b.partition(',')[2].strip()
        def strip_dir(k):
            return re.sub(r'\s+(ASC|DESC)\s*(?=(?:NULLS\s+(?:FIRST|LAST))?\s*$)',
                          '',k,flags=re.I).strip()
        if strip_dir(first_a).upper()!=strip_dir(first_b).upper() or rest_a!=rest_b:
            raise ValueError('Cambio algo distinto de la primera direccion de orden')
        # SQL ASC por defecto si no se expresa.
        def direction(k):
            m=re.search(r'\b(ASC|DESC)\b(?=\s*(?:NULLS\s+(?:FIRST|LAST))?\s*$)',k,re.I)
            return m.group(1).lower() if m else 'asc'
        if direction(first_a)!=original_dir or direction(first_b)!=new_dir:
            raise ValueError('Direccion SQL no coincide con JSON')
    if c != a:
        raise ValueError('Se cambiaron otros campos del contrato JSON')
    return kind

def drop_trailing_limit(s):
    return re.sub(r'\s+LIMIT\s+\d+\s*;?\s*$','',s,flags=re.I).rstrip().rstrip(';')+';'

def safe_sql(s):
    try:
        import sqlglot
        from sqlglot import exp, ErrorLevel
        asts=sqlglot.parse(s,read='postgres',error_level=ErrorLevel.RAISE)
        if len(asts)!=1 or not isinstance(asts[0],exp.Select):
            raise ValueError('SQL no es SELECT simple de solo lectura')
    except ImportError:
        # Si sqlglot no esta instalado, no ejecutar SQL contra PostgreSQL.
        raise RuntimeError('Falta sqlglot; usa venvQLoRA')

def fetch(conn, statement):
    safe_sql(statement)
    with conn.cursor() as cur:
        cur.execute(statement)
        cols=[d.name for d in cur.description]
        rows=cur.fetchmany(MAX_ROWS+1)
    if len(rows)>MAX_ROWS:
        raise OverflowError('El resultado supera el limite de 2000 filas')
    return cols, rows

def freeze(rows):
    try:
        return collections.Counter(rows)
    except TypeError:
        # No hay JSON/ARRAY en los 60 SELECT, pero conservamos compatibilidad.
        return collections.Counter(tuple(map(repr,row)) for row in rows)

def assess(parent,variant,conn):
    kind=category(variant['id'])
    base_sql=sql(parent)
    if kind=='LIMIT_3': base_sql=drop_trailing_limit(base_sql)
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute('SET TRANSACTION READ ONLY')
            cur.execute("SET LOCAL statement_timeout = '3000ms'")
            cur.execute("SET LOCAL lock_timeout = '1000ms'")
        bcols,brows=fetch(conn,base_sql)
        vcols,vrows=fetch(conn,sql(variant))
    if bcols!=vcols:
        raise ValueError('Las columnas de salida cambiaron')
    if kind=='HAVING':
        filt=[f for f in request(variant)['filters'] if f not in request(parent).get('filters',[])][0]
        metric=filt['field']
        if metric not in bcols:
            raise ValueError('El metric del HAVING no aparece en la proyeccion')
        idx=bcols.index(metric)
        expected=[row for row in brows if row[idx] is not None and row[idx]>=10]
        if freeze(expected)!=freeze(vrows):
            raise ValueError('HAVING difiere del filtrado del resultado original')
    elif kind=='LIMIT_3':
        if len(vrows)>3:
            raise ValueError('LIMIT 3 retorna mas de 3')
        if freeze(vrows)-freeze(brows):
            raise ValueError('LIMIT incluye filas no existentes en consulta base')
        # Comprobar tambien que los resultados respetan el valor de la primera
        # clave de ordenacion cuando esa columna forma parte de SELECT.
        first_key=order_segment(sql(variant)).split(',',1)[0].split()[0].split('.')[-1]
        if first_key in bcols:
            i=bcols.index(first_key)
            if [r[i] for r in vrows]!=[r[i] for r in brows[:3]]:
                raise ValueError('Los primeros 3 valores de la clave principal difieren')
    else:
        if freeze(brows)!=freeze(vrows):
            raise ValueError('Invertir ORDER BY cambio el conjunto de resultados')
    return {'status':'PASS','tipo':kind,'filas_base':len(brows),'filas_variante':len(vrows),
            'evidencia_con_datos':bool(brows)}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--postgres',action='store_true',help='Ejecutar auditoria de solo lectura')
    args=parser.parse_args()
    originals={r['id']:r for r in read(BASE)}
    variants=[r for r in read(NEW) if '-SEM-' in r['id']]
    if len(variants)!=60:
        raise SystemExit('No se encontraron los 60 candidatos estructurales')
    problems=[]
    for row in variants:
        rid=row['id'];parent_id=rid.split('-SEM-')[0]
        try:
            validate_derivation(originals[parent_id],row)
        except Exception as ex:
            problems.append({'id':rid,'motivo':str(ex)})
    print(f'DERIVACION OFFLINE: {60-len(problems)}/60 coherentes')
    if problems:
        for p in problems[:10]:print('ERROR',p['id'],p['motivo'])
        sys.exit(2)
    if not args.postgres:
        print('SQL y contrato verificados contra padres Gold. PostgreSQL NO ejecutado.')
        return
    try:
        import psycopg
        from dotenv import load_dotenv
    except ImportError:
        raise SystemExit('Faltan psycopg o python-dotenv en venvQLoRA')
    load_dotenv(ROOT/'.env')
    url=os.environ.get('DATABASE_URL_READONLY')
    if not url:
        raise SystemExit('DATABASE_URL_READONLY ausente en .env; nunca pegues credenciales aqui')
    if REPORT.exists():
        raise SystemExit('Informe ya existe; no se sobrescribira: '+str(REPORT))
    result={}
    try:
        with psycopg.connect(url,connect_timeout=10,autocommit=True,
                             options='-c default_transaction_read_only=on') as conn:
            for i,row in enumerate(variants,1):
                rid=row['id'];parent=originals[rid.split('-SEM-')[0]]
                try:
                    result[rid]=assess(parent,row,conn)
                except OverflowError as ex:
                    result[rid]={'status':'INCONCLUSO','tipo':category(rid),'causa':str(ex)}
                except Exception as ex:
                    result[rid]={'status':'FALLO','tipo':category(rid),
                                 'causa':type(ex).__name__,
                                 'sqlstate':getattr(ex,'sqlstate',None)}
                if i%10==0:
                    print(f'Validacion con PostgreSQL: {i}/60')
    except Exception as exc:
        raise SystemExit('Conexion PostgreSQL fallo: '+type(exc).__name__+
                         '. Comprueba que es una base aislada de prueba y que permite SELECT.')
    counts=collections.Counter(item['status'] for item in result.values())
    summary={'status':'RESULTADOS_TRANSFORMACION_NO_CERTIFICACION_GOLD',
             'total':len(result),'conteos':dict(counts),
             'datos_no_vacios':sum(bool(r.get('evidencia_con_datos')) for r in result.values()),
             'detalle':result,
             'disclaimer':'Confirma equivalencia estructural y de transformacion respecto a Gold original, no certeza contable del Gold original, ni EM/EX del modelo.'}
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    REPORT.write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('RESULTADO: PostgreSQL',dict(counts))
    print('Con datos originales no vacios:',summary['datos_no_vacios'],'de 60')
    print('Reporte:',REPORT)
    print('No se guardaron filas, SQL ni datos financieros.')
    if counts.get('FALLO') or counts.get('INCONCLUSO'):
        print('ATENCION: casos no aprobados o no concluyentes. No entrenar aun.')
        sys.exit(2)

if __name__=='__main__':main()
