#!/usr/bin/env python3
"""Evaluación histórica offline de XiYanSQL: EM local y P/R/F1 de componentes.

- Inferencia determinista con los adaptadores existentes, sin actualizar pesos.
- Gold: solo 7 casos de validación histórica (NO lee test congelado).
- No conecta PostgreSQL ni toca ERP.
- No guarda prompts, SQL, cuentas, importes ni credenciales.
- EM textual/normalizado y AST set proxy son métricas LOCALES, NO oficiales Spider.
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'src'))
VAL = ROOT / 'data/processed/v1.6.3_json_v1.0/validation_xiyansql.jsonl'
METRICS = ROOT / 'outputs/metrics'
ADAPTERS = {
    'v17': ROOT / 'outputs/adapters/xiyansql_v17_json_v10_balanced_full',
    'v183': ROOT / 'outputs/adapters/xiyansql_v183_saldo_warmstart_full',
    'v19': ROOT / 'outputs/adapters/xiyansql_v19_curated_candidate_full',
}
EXPECTED_IDS = {'LB-GOLD-0008', 'LB-GOLD-0039', 'LB-GOLD-0026', 'LB-GOLD-0027',
                'LB-GOLD-0046', 'LB-GOLD-0047', 'LB-GOLD-0003'}


def check(models):
    if not VAL.is_file():
        raise RuntimeError(f'Falta validación: {VAL}')
    rows = [json.loads(x) for x in VAL.read_text(encoding='utf-8').splitlines() if x.strip()]
    ids = [r.get('id') for r in rows]
    if len(rows) != 7 or len(set(ids)) != 7 or set(ids) != EXPECTED_IDS:
        raise RuntimeError('La validación no corresponde a los 7 casos históricos')
    for r in rows:
        if [m.get('role') for m in r.get('messages', [])] != ['user', 'assistant']:
            raise RuntimeError('Roles incorrectos en validación: ' + str(r.get('id')))
    for label in models:
        if not (ADAPTERS[label] / 'adapter_config.json').is_file():
            raise RuntimeError(f'Falta adaptador {label}: {ADAPTERS[label]}')
    report = METRICS / ('xiyansql_metricas_offline_v1_' + '_'.join(models) + '.json')
    if report.exists():
        raise RuntimeError(f'Reporte existente; no se sobrescribirá: {report}')
    return rows, report


def counts_empty(names):
    return {x: {'tp': 0, 'gold': 0, 'pred': 0, 'f1_cases': []} for x in names}


def aggregate(count):
    tp, g, p = count['tp'], count['gold'], count['pred']
    return {
        'precision': round(tp/p, 6) if p else (0.0 if g else None),
        'recall': round(tp/g, 6) if g else (0.0 if p else None),
        'f1': round(2*tp/(p+g), 6) if p+g else None,
        'true_positive': tp, 'gold_count': g, 'predicted_count': p,
        'macro_f1_active_cases': round(sum(count['f1_cases'])/len(count['f1_cases']), 6)
        if count['f1_cases'] else None,
        'active_cases': len(count['f1_cases']),
    }


def run_model(label, rows, tokenizer, model_id, torch, AutoModelForCausalLM,
              BitsAndBytesConfig, PeftModel, get_sqlglot, parse_sql,
              components_of, analyze_pair, COMPONENTS, extract_sql):
    sg, exp, errors = get_sqlglot()
    quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type='nf4',
                              bnb_4bit_use_double_quant=True,
                              bnb_4bit_compute_dtype=torch.bfloat16)
    kwargs = dict(local_files_only=True, quantization_config=quant,
                  device_map={'': 0}, dtype=torch.bfloat16, low_cpu_mem_usage=True)
    if os.environ.get('HF_HUB_CACHE'):
        kwargs['cache_dir'] = os.environ['HF_HUB_CACHE']
    print('Cargando', label, '(solo inferencia)...', flush=True)
    base = AutoModelForCausalLM.from_pretrained(model_id, **kwargs)
    model = PeftModel.from_pretrained(base, str(ADAPTERS[label]), is_trainable=False)
    model.eval()

    per = counts_empty(COMPONENTS)
    total = {'tp': 0, 'gold': 0, 'pred': 0, 'f1_cases': []}
    stats = {'parse_ok': 0, 'read_only_ok': 0, 'em_texto': 0,
             'em_sqlglot_normalizado': 0, 'set_proxy': 0}
    cases_out = []
    try:
        for i, case in enumerate(rows, 1):
            prompt, gold = (m['content'] for m in case['messages'])
            tokens = tokenizer.apply_chat_template(
                [{'role': 'user', 'content': prompt}], tokenize=True,
                add_generation_prompt=True, return_tensors='pt').to('cuda:0')
            with torch.inference_mode():
                output = model.generate(**tokens, do_sample=False, max_new_tokens=256,
                                        pad_token_id=tokenizer.pad_token_id,
                                        eos_token_id=tokenizer.eos_token_id)
            text_out = tokenizer.decode(output[0][tokens['input_ids'].shape[1]:],
                                        skip_special_tokens=True)
            pred = extract_sql(text_out)
            result = analyze_pair(gold, pred, sg, exp, errors)
            gold_ast, _, gold_ro = parse_sql(gold, sg, exp, errors)
            pred_ast, _, pred_ro = parse_sql(pred, sg, exp, errors)
            if not gold_ro:
                raise RuntimeError('Gold no es lectura: ' + case['id'])
            assert gold_ast is not None
            gold_parts = components_of(gold_ast, exp)
            stats['parse_ok'] += int(bool(result['prediction_parse_ok']))
            stats['read_only_ok'] += int(bool(pred_ro))
            em_text = gold.strip() == pred.strip()
            em_norm = bool(pred_ro and
                           gold_ast.sql(dialect='postgres', normalize=True, pretty=False) ==
                           pred_ast.sql(dialect='postgres', normalize=True, pretty=False))
            stats['em_texto'] += int(em_text)
            stats['em_sqlglot_normalizado'] += int(em_norm)
            stats['set_proxy'] += int(result['component_set_match_proxy'] is True)
            parts = result.get('component_scores') or {}
            case_tp = case_g = case_p = 0
            for key in COMPONENTS:
                x = parts.get(key)
                if x is not None:
                    tp, g, p = x['true_positive'], x['gold_count'], x['predicted_count']
                else:
                    tp, g, p = 0, sum(gold_parts[key].values()), 0
                per[key]['tp'] += tp
                per[key]['gold'] += g
                per[key]['pred'] += p
                case_tp += tp
                case_g += g
                case_p += p
                if p+g:
                    per[key]['f1_cases'].append(2*tp/(p+g))
            total['tp'] += case_tp
            total['gold'] += case_g
            total['pred'] += case_p
            f1_case = 2*case_tp/(case_g+case_p) if case_g+case_p else None
            if f1_case is not None:
                total['f1_cases'].append(f1_case)
            record = {'id': case['id'], 'parse_ok': bool(result['prediction_parse_ok']),
                      'read_only': bool(pred_ro), 'em_texto': em_text,
                      'em_sqlglot_normalizado': em_norm,
                      'set_proxy': result['component_set_match_proxy'] is True,
                      'f1_components': round(f1_case, 6) if f1_case is not None else None,
                      'componentes_distintos': [k for k, x in parts.items()
                                                if x['exact_component_match'] is False]}
            cases_out.append(record)
            print(f" {label} {i}/7 {case['id']}: EM_norm={em_norm} "
                  f"set={record['set_proxy']} F1={record['f1_components']}", flush=True)
            del tokens, output, prompt, gold, pred, text_out
    finally:
        del model, base
        gc.collect()
        torch.cuda.empty_cache()
    return {
        'adapter': ADAPTERS[label].name,
        'n': len(rows),
        **stats,
        'overall_components_micro': aggregate(total),
        'components': {k: aggregate(v) for k, v in per.items()},
        'cases': cases_out,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mode', choices=('check', 'run'), default='check')
    p.add_argument('--models', nargs='+', choices=tuple(ADAPTERS),
                   default=['v17', 'v183', 'v19'])
    args = p.parse_args()
    if len(set(args.models)) != len(args.models):
        p.error('Modelos repetidos en --models')
    rows, report_path = check(args.models)
    print('PRECHECK OK | modelos:', ', '.join(args.models),
          '| validación histórica=7 | ERP intacto | test congelado sin leer')
    if args.mode == 'check':
        print('Sin GPU, SQL ni PostgreSQL. Para ejecutar: --mode run')
        return
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env')
    import torch
    from transformers import AutoModelForCausalLM, BitsAndBytesConfig
    from peft import PeftModel
    from data.prepare_training_data import tokenizer, MODEL_ID
    from evaluation.evaluate_sql_components_v1 import (
        get_sqlglot, parse_sql, components_of, analyze_pair, COMPONENTS)
    from scripts.sonda_saldo_warmstart_v183 import extract_sql
    if not torch.cuda.is_available():
        raise RuntimeError('CUDA no disponible')
    report = {
        'protocol': 'v1: validation historical 7, greedy generation, max_new_tokens=256',
        'validation_sha256': hashlib.sha256(VAL.read_bytes()).hexdigest(),
        'metrics_scope': {
            'em_texto': 'igualdad exacta luego de strip; NO EM oficial Spider',
            'em_sqlglot_normalizado': 'igualdad canonica AST SQLGlot; NO EM oficial Spider',
            'set_proxy': 'multiconjuntos de componentes AST; NO Spider oficial',
            'precision_recall_f1': 'multiconjuntos de fragmentos AST por clausula; positional SELECT/ORDER BY',
            'ex': None, 'ts': None, 'ves': None,
        },
        'models': {},
        'limitations': [
            'Solo 7 casos historicos; no son prueba independiente amplia.',
            'No lee el test congelado; no almacena SQL, prompts, claves ni credenciales.',
            'EX, TS y VES requieren protocolos de ejecucion separados.',
        ],
    }
    for label in args.models:
        report['models'][label] = run_model(
            label, rows, tokenizer, MODEL_ID, torch, AutoModelForCausalLM,
            BitsAndBytesConfig, PeftModel, get_sqlglot, parse_sql,
            components_of, analyze_pair, COMPONENTS, extract_sql)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open('x', encoding='utf-8') as fp:
        json.dump(report, fp, indent=2, ensure_ascii=False)
    print('\n=== COMPARACION OFFLINE: EM, PRECISION, RECALL, F1 ===')
    for label, stats in report['models'].items():
        m = stats['overall_components_micro']
        print(f"{label}: EM texto {stats['em_texto']}/7 | EM SQLGlot {stats['em_sqlglot_normalizado']}/7 | "
              f"Set {stats['set_proxy']}/7 | P={m['precision']:.4f} "
              f"R={m['recall']:.4f} F1={m['f1']:.4f}")
    print('Reporte:', report_path)
    print('EX, TS, VES: NO medidos en este paso. No se tocaron ERP ni PostgreSQL.')


if __name__ == '__main__':
    main()
