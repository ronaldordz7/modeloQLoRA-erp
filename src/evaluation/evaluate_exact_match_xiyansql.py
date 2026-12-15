#!/usr/bin/env python3
"""Exact Match reproducible de XiYanSQL (JSON v1.0) sobre validación v1.6.3.

Ejecución SIN PostgreSQL y SIN reentrenar. Compara SQL Gold con el SQL de la
línea base ya guardada o con inferencias deterministas de un adaptador QLoRA.

Métricas:
- EM textual: igualdad de la sentencia tras strip() (formato significativo).
- EM normalizado léxico: ignora espacios, mayúsculas no entrecomilladas y el
  punto y coma final. Conserva SELECT, alias, orden, literales, NULLS LAST,
  expresiones, condiciones y operadores. NO es equivalencia AST ni Spider
  Exact Set Match.
- EX histórica: muestra, sin recalcular, la ejecución del reporte existente.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW_VALIDATION = ROOT / 'data/raw/xiyansql_v1.6.3/splits/validation_7_frozen.jsonl'
BASE_PREDICTIONS = ROOT / 'outputs/metrics/ab_base_v1.6.3_20261010T194448Z.json'
METRICS = ROOT / 'outputs/metrics'
ADAPTERS = ROOT / 'outputs/adapters'
MODEL_ID = 'XGenerationLab/XiYanSQL-QwenCoder-7B-2504'
MAX_NEW_TOKENS = 384
EXPECTED_IDS = {
    'LB-GOLD-0008', 'LB-GOLD-0039', 'LB-GOLD-0026', 'LB-GOLD-0027',
    'LB-GOLD-0046', 'LB-GOLD-0047', 'LB-GOLD-0003',
}
NAME_RE = re.compile(r'\A[a-zA-Z][a-zA-Z0-9_\-]{2,120}\Z')
DOLLAR_RE = re.compile(r'\$([A-Za-z_][A-Za-z0-9_]*)?\$')
IDENT_RE = re.compile(r'[A-Za-z_][A-Za-z0-9_$]*')
NUMBER_RE = re.compile(r'(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?')
OPERATORS = tuple(sorted((
    '->>', '#>>', '!~*', '!~', '~*', '::', '<=', '>=', '<>', '!=', '||',
    '->', '#>', '&&', '<<', '>>', ':=', '@>', '<@', '?|', '?&',
), key=len, reverse=True))

# Idéntica plantilla, serialización y generación que evaluate_qlora_v163.py.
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


def read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding='utf-8') as source:
        return [json.loads(line) for line in source if line.strip()]


def clean_sql(text: str) -> str:
    text = text.strip()
    if text.startswith('```sql'):
        text = text[6:].strip()
    elif text.startswith('```'):
        text = text[3:].strip()
    return text.split('```', 1)[0].strip()


def sql_tokens(sql: str) -> tuple[str, ...]:
    """Tokenización conservadora: evita normalizaciones semánticas peligrosas.

    Los identificadores SQL PostgreSQL sin comillas son case-insensitive;
    NO se modifica el contenido de literales ni identificadores con comillas.
    Rechaza comentarios, cadenas sin cerrar y bytes de control no esperados.
    """
    tokens: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        ch = sql[i]
        if ch.isspace():
            i += 1
            continue
        if sql.startswith('--', i) or sql.startswith('/*', i):
            raise ValueError('El SQL contiene comentarios; normalización no disponible')
        if ch in ('\'', '"'):
            quote = ch
            start = i
            i += 1
            while i < n:
                if sql[i] == quote:
                    if i + 1 < n and sql[i + 1] == quote:
                        i += 2
                    else:
                        i += 1
                        break
                else:
                    i += 1
            else:
                raise ValueError('Literal o identificador entrecomillado sin cerrar')
            # PostgreSQL interpreta de forma diferente el contenido sensible a mayúsculas.
            tokens.append(sql[start:i])
            continue
        if ch == '$':
            match = DOLLAR_RE.match(sql, i)
            if match:
                delimiter = match.group(0)
                end = sql.find(delimiter, match.end())
                if end < 0:
                    raise ValueError('Literal dollar-quoted sin cerrar')
                tokens.append(sql[i:end + len(delimiter)])
                i = end + len(delimiter)
                continue
        match = IDENT_RE.match(sql, i)
        if match:
            tokens.append(match.group(0).lower())
            i = match.end()
            continue
        match = NUMBER_RE.match(sql, i)
        if match:
            tokens.append(match.group(0))
            i = match.end()
            continue
        operator = next((op for op in OPERATORS if sql.startswith(op, i)), None)
        if operator:
            tokens.append(operator)
            i += len(operator)
            continue
        if ord(ch) < 32 or ord(ch) == 127:
            raise ValueError('Carácter de control inesperado')
        tokens.append(ch)
        i += 1
    if tokens and tokens[-1] == ';':
        tokens.pop()
    return tuple(tokens)


def pair_metrics(gold_sql: str, predicted_sql: str) -> dict:
    textual = gold_sql.strip() == predicted_sql.strip()
    try:
        gold_tokens = sql_tokens(gold_sql)
        pred_tokens = sql_tokens(predicted_sql)
        normalized = gold_tokens == pred_tokens
        first_diff = None
        if not normalized:
            upto = max(len(gold_tokens), len(pred_tokens))
            index = next(i for i in range(upto)
                         if (gold_tokens[i] if i < len(gold_tokens) else None) !=
                            (pred_tokens[i] if i < len(pred_tokens) else None))
            first_diff = {
                'token_index_zero_based': index,
                'gold': gold_tokens[index] if index < len(gold_tokens) else None,
                'predicted': pred_tokens[index] if index < len(pred_tokens) else None,
            }
        return {
            'exact_match_textual': textual,
            'exact_match_normalized': normalized,
            'first_token_difference': first_diff,
            'normalization_error': None,
        }
    except ValueError as exc:
        return {
            'exact_match_textual': textual,
            'exact_match_normalized': False,
            'first_token_difference': None,
            'normalization_error': str(exc),
        }


def load_validation_and_base() -> tuple[list[dict], dict[str, dict], str]:
    if not RAW_VALIDATION.is_file() or not BASE_PREDICTIONS.is_file():
        raise RuntimeError('Falta validación Gold congelada o el reporte A/B del modelo base.')
    validation = read_jsonl(RAW_VALIDATION)
    old = json.loads(BASE_PREDICTIONS.read_text(encoding='utf-8')).get('results')
    if not isinstance(old, list) or len(old) != 7 or len(validation) != 7:
        raise RuntimeError('Deben existir 7 casos Gold y 7 predicciones base.')
    if {r['id'] for r in validation} != EXPECTED_IDS or {r['id'] for r in old} != EXPECTED_IDS:
        raise RuntimeError('IDs de validación/base inesperados; se detuvo la evaluación.')
    if len(set(r['id'] for r in old)) != 7 or len(set(r['id'] for r in validation)) != 7:
        raise RuntimeError('Hay IDs duplicados en los datos de evaluación.')
    previous = {r['id']: r for r in old}
    for row in validation:
        old_row = previous[row['id']]
        question = json.dumps(row['request'], ensure_ascii=False, sort_keys=True, separators=(',', ':'))
        if question != old_row.get('structured_request'):
            raise RuntimeError(f'Request JSON divergente: {row["id"]}')
        if row['sql'].strip() != old_row.get('gold_sql', '').strip():
            raise RuntimeError(f'SQL Gold divergente: {row["id"]}')
        if not isinstance(old_row.get('B'), dict) or not isinstance(old_row['B'].get('sql'), str):
            raise RuntimeError(f'Predicción base JSON ausente: {row["id"]}')
    checksum = hashlib.sha256(RAW_VALIDATION.read_bytes()).hexdigest()
    return validation, previous, checksum


def predict_qlora(adapter_path: Path, cases: list[dict], old: dict[str, dict]) -> tuple[dict[str, str], dict[str, float]]:
    # Importaciones diferidas: --base-only / --compare funcionan sin CUDA.
    import torch
    from dotenv import load_dotenv
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    load_dotenv(ROOT / '.env')
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise RuntimeError('GPU CUDA BF16 no disponible.')
    tokenizer = AutoTokenizer.from_pretrained(
        MODEL_ID, cache_dir=os.getenv('HF_HUB_CACHE'), local_files_only=True,
    )
    qconfig = BitsAndBytesConfig(
        load_in_4bit=True, bnb_4bit_quant_type='nf4',
        bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=torch.bfloat16,
    )
    base_model = AutoModelForCausalLM.from_pretrained(
        MODEL_ID, cache_dir=os.getenv('HF_HUB_CACHE'), local_files_only=True,
        quantization_config=qconfig, device_map={'': 0}, dtype=torch.bfloat16,
    )
    model = PeftModel.from_pretrained(base_model, str(adapter_path), is_trainable=False)
    model.eval()
    predictions: dict[str, str] = {}
    seconds: dict[str, float] = {}
    print(f'=== INFERENCIA EXACT MATCH: {adapter_path.name} ===', flush=True)
    with torch.inference_mode():
        for row in cases:
            cid = row['id']
            question = json.dumps(row['request'], ensure_ascii=False, sort_keys=True, separators=(',', ':'))
            prompt = PROMPT_TEMPLATE.format(
                dialect=row['dialect'], question=question,
                db_schema=row['db_schema'], evidence=row['evidence'],
            )
            rendered = tokenizer.apply_chat_template(
                [{'role': 'user', 'content': prompt}], tokenize=False,
                add_generation_prompt=True,
            )
            inputs = tokenizer(rendered, return_tensors='pt').to('cuda:0')
            input_length = inputs['input_ids'].shape[1]
            torch.cuda.synchronize()
            t0 = time.perf_counter()
            output = model.generate(
                **inputs, max_new_tokens=MAX_NEW_TOKENS, do_sample=False,
                num_beams=1,
                pad_token_id=tokenizer.pad_token_id or tokenizer.eos_token_id,
                eos_token_id=tokenizer.eos_token_id,
            )
            torch.cuda.synchronize()
            seconds[cid] = round(time.perf_counter() - t0, 3)
            predicted = clean_sql(tokenizer.decode(output[0][input_length:], skip_special_tokens=True))
            predictions[cid] = predicted
            print(f'{cid}: {seconds[cid]:.3f} s, {len(output[0]) - input_length} tokens', flush=True)
            del inputs, output
    return predictions, seconds


def past_execution_results(adapter_name: str | None, ids: set[str]) -> tuple[dict[str, str], str | None]:
    """Solo lee reportes previos; jamás ejecuta PostgreSQL."""
    if adapter_name:
        stem = adapter_name.removesuffix('_full')
        path = METRICS / f'{stem}_qlora_execution.json'
        mode = 'qlora_json'
    else:
        # Reportes emparejados admiten recuperar el mismo resultado base.
        names = (
            'xiyansql_v171_json_v10_semantic_qlora_execution.json',
            'xiyansql_v17_json_v10_balanced_qlora_execution.json',
            'xiyansql_v163_json_v10_qlora_execution.json',
        )
        path = next((METRICS / name for name in names if (METRICS / name).is_file()), None)
        mode = 'base_json'
    if path is None or not path.is_file():
        return {}, None
    obj = json.loads(path.read_text(encoding='utf-8'))
    cases = obj.get('cases', [])
    if len(cases) != 7 or {x.get('id') for x in cases} != ids:
        raise RuntimeError(f'Reporte EX incompatible con los 7 casos: {path}')
    statuses = {x['id']: x['results'][mode]['status'] for x in cases}
    return statuses, path.name


def build_report(cases: list[dict], predictions: dict[str, str], validation_sha: str,
                 model_label: str, durations: dict[str, float], exec_statuses: dict[str, str],
                 exec_report: str | None) -> dict:
    items = []
    for row in cases:
        cid = row['id']
        gold = row['sql']
        candidate = predictions[cid]
        item = {
            'id': cid,
            'gold_sql': gold,
            'predicted_sql': candidate,
            **pair_metrics(gold, candidate),
            'execution_status_existing_report': exec_statuses.get(cid),
            'generation_seconds': durations.get(cid),
        }
        items.append(item)
    n = len(items)
    summary = {
        metric: {
            'correct': sum(bool(item[metric]) for item in items),
            'total': n,
            'percent': round(100 * sum(bool(item[metric]) for item in items) / n, 2),
        }
        for metric in ('exact_match_textual', 'exact_match_normalized')
    }
    summary['normalized_not_evaluable_count'] = sum(item['normalization_error'] is not None for item in items)
    if len(exec_statuses) == n:
        good = sum(item['execution_status_existing_report'] in ('coincide', 'coincide_sin_filas') for item in items)
        summary['execution_accuracy_historical'] = {'correct': good, 'total': n, 'percent': round(100 * good / n, 2)}
    return {
        'evaluation': 'Text-to-SQL Exact Match (validation, JSON request 1.0)',
        'model': model_label,
        'validation': str(RAW_VALIDATION.relative_to(ROOT)),
        'validation_sha256': validation_sha,
        'base_prediction_source': str(BASE_PREDICTIONS.relative_to(ROOT)),
        'cases_count': n,
        'metrics': summary,
        'existing_execution_report': exec_report,
        'cases': items,
        'metric_definitions': {
            'exact_match_textual': 'Coincidencia del SQL completo tras eliminar solo espacios al inicio y al final.',
            'exact_match_normalized': 'Coincidencia de tokens: ignora espacios, mayúsculas de identificadores no citados y punto y coma final; preserva expresiones, alias, literales y orden.',
            'execution_accuracy_historical': 'Resultado de ejecución en reporte preexistente; NO se volvió a consultar PostgreSQL.',
        },
        'limitations': [
            'EM textual/normalizado es estricto: SQL distintos pero equivalentes pueden obtener 0.',
            'EM normalizado léxico NO es Exact Set Match estructural de Spider ni equivalencia semántica.',
            'Solo 7 casos de validación empleados anteriormente para desarrollar modelos; no es test final.',
            'No se evalúa la conversión previa de lenguaje natural a request JSON.',
        ],
        'no_database_queries_executed': True,
        'test_split_used': False,
    }


def write_new_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as dest:
        json.dump(data, dest, ensure_ascii=False, indent=2)
        dest.write('\n')


def print_report(report: dict) -> None:
    m = report['metrics']
    print(f'\n=== EXACT MATCH: {report["model"]} ===')
    for case in report['cases']:
        print(f'{case["id"]} | EM={int(case["exact_match_textual"])} | '
              f'EM-normalizado={int(case["exact_match_normalized"])}'
              + (f' | EX histórico={case["execution_status_existing_report"]}'
                 if case['execution_status_existing_report'] is not None else ''))
    for key in ('exact_match_textual', 'exact_match_normalized', 'execution_accuracy_historical'):
        if key in m:
            score = m[key]
            print(f'{key}: {score["correct"]}/{score["total"]} ({score["percent"]:.2f}%)')
    if m['normalized_not_evaluable_count']:
        print('Advertencia: normalizaciones no evaluables:', m['normalized_not_evaluable_count'])


def compare_reports() -> None:
    candidates = sorted(METRICS.glob('*_exact_match.json'))
    if not candidates:
        raise RuntimeError('No hay reportes Exact Match para comparar.')
    print('=== COMPARACIÓN EXACT MATCH (VALIDACIÓN) ===')
    print(f'{"Modelo":42} {"EM":>7} {"EM normal":>11} {"EX histórico":>12}')
    for path in candidates:
        obj = json.loads(path.read_text(encoding='utf-8'))
        if obj.get('evaluation') != 'Text-to-SQL Exact Match (validation, JSON request 1.0)':
            continue
        metrics = obj['metrics']
        def brief(name: str) -> str:
            score = metrics.get(name)
            return f'{score["correct"]}/{score["total"]}' if score else '—'
        print(f'{obj["model"][-42:]:42} {brief("exact_match_textual"):>7} '
              f'{brief("exact_match_normalized"):>11} '
              f'{brief("execution_accuracy_historical"):>12}')


def self_test() -> None:
    equal = [
        ('SELECT name FROM supply;', ' select  name from supply '),
        ("SELECT 'A B', \"MiCol\" FROM t;", "select 'A B', \"MiCol\" from t"),
        ('SELECT a::numeric >= 5;', 'select a :: numeric>=5'),
    ]
    different = [
        ("SELECT 'ABC';", "SELECT 'abc';"),
        ('SELECT a FROM t;', 'SELECT b FROM t;'),
        ('SELECT a FROM t ORDER BY a NULLS LAST;', 'SELECT a FROM t ORDER BY a;'),
        ('SELECT x FROM t;', 'SELECT t.x FROM t;'),
        ('SELECT SUM(a) FROM t;', 'SELECT COALESCE(SUM(a), 0) FROM t;'),
        ('SELECT a>=3', 'SELECT a> =3'),
    ]
    for a, b in equal:
        assert pair_metrics(a, b)['exact_match_normalized'], (a, b)
    for a, b in different:
        assert not pair_metrics(a, b)['exact_match_normalized'], (a, b)
    assert not pair_metrics('SELECT x;', 'select x')['exact_match_textual']
    assert pair_metrics(' SELECT x;', 'SELECT x;')['exact_match_textual']
    assert pair_metrics("SELECT 'unclosed", "SELECT 'unclosed")['normalization_error']
    print(f'SELF-TEST: OK ({len(equal)} equivalencias superficiales y {len(different)} diferencias relevantes)')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--adapter', help='Nombre exacto del directorio del adaptador bajo outputs/adapters/')
    mode.add_argument('--base-only', action='store_true', help='Calcula EM del modelo base desde los SQL guardados; no necesita GPU')
    mode.add_argument('--compare', action='store_true', help='Tabla con reportes Exact Match ya calculados')
    mode.add_argument('--self-test', action='store_true', help='Prueba normalización sin modelo, GPU ni BD')
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    if args.compare:
        compare_reports()
        return
    cases, previous, validation_sha = load_validation_and_base()
    if args.base_only:
        name = 'xiyansql_base_json'
        predictions = {cid: previous[cid]['B']['sql'] for cid in EXPECTED_IDS}
        times = {}
    else:
        name = args.adapter
        if not NAME_RE.fullmatch(name):
            raise RuntimeError('El nombre del adaptador debe ser un nombre simple; no se admiten rutas.')
        adapter = ADAPTERS / name
        if not (adapter / 'adapter_config.json').is_file() or not (adapter / 'adapter_model.safetensors').is_file():
            raise RuntimeError(f'Adaptador completo no encontrado: {adapter}')
    out = METRICS / f'{name.removesuffix("_full")}_exact_match.json'
    if out.exists():
        raise RuntimeError(f'Reporte existente, sin sobrescribir: {out}')
    if not args.base_only:
        predictions, times = predict_qlora(adapter, cases, previous)
    status, source = past_execution_results(None if args.base_only else name, {x['id'] for x in cases})
    report = build_report(cases, predictions, validation_sha, name, times, status, source)
    write_new_json(out, report)
    print_report(report)
    print('Reporte:', out.relative_to(ROOT))
    print('No se consultó PostgreSQL; no se utilizó test; no se guardaron filas de negocio.')


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, ValueError, OSError, KeyError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        sys.exit(2)
