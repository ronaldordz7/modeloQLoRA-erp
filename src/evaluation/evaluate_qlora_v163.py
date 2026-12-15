#!/usr/bin/env python3
"""Evaluación emparejada de XiYanSQL base vs QLoRA (JSON v1.0).

Reutiliza el evaluador PostgreSQL del proyecto, sin cambiarlo. No usa test.
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import psycopg
import torch
from dotenv import load_dotenv
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src' / 'evaluation'))
import evaluate_ab_postgres as checker

load_dotenv(ROOT / '.env')
BASE_FILE = ROOT / 'outputs/metrics/ab_base_v1.6.3_20261010T194448Z.json'
VALIDATION = ROOT / 'data/raw/xiyansql_v1.6.3/splits/validation_7_frozen.jsonl'
MODEL_ID = 'XGenerationLab/XiYanSQL-QwenCoder-7B-2504'
MAX_NEW_TOKENS = 384

# Mismo prompt que compare_input_modes.py; solo varía el modelo.
PROMPT_TEMPLATE = """你是一名{dialect}专家，现在需要阅读并理解下面的〖数据库schema〗描述，以及可能用到的〖参考信息〗，并运用{dialect}知识生成sql语句回答〖用户问题〗。
〖用户问题〗
{question}

〖数据库schema〗
{db_schema}

〖参考信息〗
{evidence}

〖用户问题〗
{question}

```sql"""


def clean_sql(text: str) -> str:
    text = text.strip()
    if text.startswith('```sql'):
        text = text[6:].strip()
    elif text.startswith('```'):
        text = text[3:].strip()
    return text.split('```', 1)[0].strip()


def main():
    parser = argparse.ArgumentParser(description='Evaluación JSON de adaptadores XiYanSQL en PostgreSQL')
    parser.add_argument(
        '--adapter',
        choices=(
            'xiyansql_v163_json_v10_full',
            'xiyansql_v17_json_v10_balanced_full',
            'xiyansql_v17_json_v10_massive_full',
            'xiyansql_v171_json_v10_semantic_full',
        ),
        required=True,
        help='Nombre de adaptador entrenado dentro de outputs/adapters/',
    )
    args = parser.parse_args()
    ADAPTER = ROOT / 'outputs' / 'adapters' / args.adapter
    report_stem = args.adapter.removesuffix('_full')
    OUTPUT = ROOT / 'outputs' / 'metrics' / f'{report_stem}_qlora_execution.json'
    if OUTPUT.exists():
        raise SystemExit(f'Reporte existente: {OUTPUT}. No se sobrescribió.')
    if not BASE_FILE.is_file() or not VALIDATION.is_file():
        raise SystemExit('Faltan datos de evaluación originales.')
    if not (ADAPTER / 'adapter_config.json').is_file() or not (ADAPTER / 'adapter_model.safetensors').is_file():
        raise SystemExit('Faltan archivos del adaptador completo.')
    if not (ROOT / 'src/evaluation/evaluate_ab_postgres.py').is_file():
        raise SystemExit('Falta el evaluador PostgreSQL previo.')
    url = os.getenv('DATABASE_URL_READONLY')
    if not url:
        raise SystemExit('Falta DATABASE_URL_READONLY en .env; no se imprime su valor.')
    old = json.loads(BASE_FILE.read_text(encoding='utf-8'))['results']
    with VALIDATION.open(encoding='utf-8') as f:
        cases = [json.loads(line) for line in f if line.strip()]
    if len(cases) != 7 or len(old) != 7 or {x['id'] for x in cases} != {x['id'] for x in old}:
        raise SystemExit('No coinciden los siete casos del experimento base.')
    if {x['id'] for x in cases} != checker.EXPECTED_IDS:
        raise SystemExit('IDs de validación inesperados.')
    previous = {x['id']: x for x in old}
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise SystemExit('GPU CUDA BF16 no disponible.')

    print('=== INFERENCIA XIYANSQL + QLORA (7 CASOS) ===', flush=True)
    print('Adaptador:', args.adapter, flush=True)
    tokenizer = AutoTokenizer.from_pretrained(MODEL_ID, cache_dir=os.getenv('HF_HUB_CACHE'), local_files_only=True)
    qconfig = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type='nf4', bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=torch.bfloat16)
    base = AutoModelForCausalLM.from_pretrained(MODEL_ID, cache_dir=os.getenv('HF_HUB_CACHE'), local_files_only=True, quantization_config=qconfig, device_map={'': 0}, dtype=torch.bfloat16)
    model = PeftModel.from_pretrained(base, str(ADAPTER), is_trainable=False)
    model.eval()
    generated_sql = {}
    timings = {}
    try:
        with torch.inference_mode():
            for rec in cases:
                cid = rec['id']
                question = json.dumps(rec['request'], ensure_ascii=False, sort_keys=True, separators=(',', ':'))
                if question != previous[cid]['structured_request']:
                    raise RuntimeError(f'Prompt JSON diferente al experimento base: {cid}')
                prompt = PROMPT_TEMPLATE.format(dialect=rec['dialect'], question=question, db_schema=rec['db_schema'], evidence=rec['evidence'])
                rendered = tokenizer.apply_chat_template([{'role': 'user', 'content': prompt}], tokenize=False, add_generation_prompt=True)
                inputs = tokenizer(rendered, return_tensors='pt').to('cuda:0')
                input_len = inputs['input_ids'].shape[1]
                torch.cuda.synchronize()
                started = time.perf_counter()
                output = model.generate(**inputs, max_new_tokens=MAX_NEW_TOKENS, do_sample=False, num_beams=1, pad_token_id=tokenizer.pad_token_id or tokenizer.eos_token_id, eos_token_id=tokenizer.eos_token_id)
                torch.cuda.synchronize()
                timings[cid] = round(time.perf_counter() - started, 3)
                tokens = output[0][input_len:]
                sql = clean_sql(tokenizer.decode(tokens, skip_special_tokens=True))
                generated_sql[cid] = sql
                print(f'{cid} | {timings[cid]} s | salida: {len(tokens)} tokens | {sql}', flush=True)
                del inputs, output, tokens
    finally:
        del model, base
        gc.collect()
        torch.cuda.empty_cache()

    print('\n=== EVALUACIÓN POSTGRESQL EMPAREJADA ===', flush=True)
    report = {'base_model': MODEL_ID, 'adapter': str(ADAPTER.relative_to(ROOT)), 'dataset': 'v1.6.3_validation_frozen', 'comparison': 'Base JSON vs QLoRA JSON en la misma instantánea PostgreSQL', 'cases': []}
    with psycopg.connect(url, connect_timeout=10, autocommit=True, prepare_threshold=None) as conn:
        with conn.transaction():
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            conn.execute("SET LOCAL statement_timeout = '5s'")
            conn.execute("SET LOCAL lock_timeout = '2s'")
            if conn.execute('SHOW transaction_read_only').fetchone()[0] != 'on':
                raise RuntimeError('Transacción no es de solo lectura')
            idx = 0
            for rec in cases:
                cid = rec['id']
                gold_sql = rec['sql']
                if gold_sql.strip() != previous[cid]['gold_sql'].strip():
                    raise RuntimeError(f'SQL Gold diferente: {cid}')
                idx += 1
                gold_info, gold_rows = checker.ejecutar(conn, gold_sql, f'qlora_eval_{idx}')
                row = {'id': cid, 'gold_status': gold_info['estado'], 'results': {}}
                for mode, sql in [('base_json', previous[cid]['B']['sql']), ('qlora_json', generated_sql[cid])]:
                    idx += 1
                    info, rows = checker.ejecutar(conn, sql, f'qlora_eval_{idx}')
                    state, reason = checker.comparar(gold_info, gold_rows, info, rows, gold_sql)
                    row['results'][mode] = {'status': state, 'reason': reason, 'execution_status': info['estado'], 'sqlstate': info.get('sqlstate'), 'column_names_equal': info.get('columnas') == gold_info.get('columnas') if info['estado'] == 'ok' and gold_info['estado'] == 'ok' else None}
                    print(f'{cid} | {mode}: {state} ({reason})', flush=True)
                row['qlora_generation_seconds'] = timings[cid]
                report['cases'].append(row)

    report['summary'] = {mode: dict(Counter(r['results'][mode]['status'] for r in report['cases'])) for mode in ('base_json', 'qlora_json')}
    report['limitations'] = ['Coincidencia de resultados en una instantánea; no demuestra equivalencia semántica universal.', 'Solo siete casos de validación utilizados previamente en desarrollo; no es test final.', 'No se compara la etapa externa de generación del request JSON.']
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open('x', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write('\n')
    print('\n=== RESUMEN ===')
    for mode, stats in report['summary'].items():
        print(mode, stats)
    print('Reporte:', OUTPUT)
    print('No se guardaron filas de datos contables.')


if __name__ == '__main__':
    main()
