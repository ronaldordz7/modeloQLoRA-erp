#!/usr/bin/env python3
"""Evaluación offline (inferencia GPU) de 7 casos históricos con v1.8.3.
Utiliza el mismo cache_dir del cargador de la sonda que funciona.
No accede al test congelado, PostgreSQL ni realiza entrenamiento.
"""
import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
VALIDATION = ROOT / 'data/processed/v1.6.3_json_v1.0/validation_xiyansql.jsonl'
ADAPTER = ROOT / 'outputs/adapters/xiyansql_v183_saldo_warmstart_full'
REPORT = ROOT / 'outputs/metrics/xiyansql_v183_warmstart_validation_7_ast.json'
EXPECTED_IDS = {'LB-GOLD-0008', 'LB-GOLD-0039', 'LB-GOLD-0026', 'LB-GOLD-0027', 'LB-GOLD-0046', 'LB-GOLD-0047', 'LB-GOLD-0003'}


def load_cases():
    if not VALIDATION.is_file():
        raise SystemExit(f'No se encontró la validación: {VALIDATION}')
    rows = [json.loads(line) for line in VALIDATION.read_text(encoding='utf-8').splitlines() if line.strip()]
    if len(rows) != 7 or {r['id'] for r in rows} != EXPECTED_IDS:
        raise SystemExit('La validación histórica no corresponde a los 7 casos esperados')
    for r in rows:
        roles = [m.get('role') for m in r['messages']]
        if roles.count('user') != 1 or roles.count('assistant') != 1:
            raise SystemExit('Roles incorrectos: ' + r['id'])
    if not (ADAPTER / 'adapter_config.json').is_file():
        raise SystemExit(f'No se encontró el adaptador v1.8.3: {ADAPTER}')
    if REPORT.exists():
        raise SystemExit(f'El reporte ya existe; no se sobrescribirá: {REPORT}')
    return rows


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--mode', choices=('check', 'run'), default='check')
    args = p.parse_args()
    rows = load_cases()
    print('PRECHECK OK: 7 casos históricos; adaptador v1.8.3; sin test congelado', flush=True)
    if args.mode == 'check':
        print('Sin GPU. Para evaluar: --mode run')
        return

    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env')
    import torch
    from transformers import AutoModelForCausalLM, BitsAndBytesConfig
    from peft import PeftModel
    from data.prepare_training_data import tokenizer, MODEL_ID
    from evaluation.evaluate_sql_components_v1 import get_sqlglot, analyze_pair, parse_sql, components_of
    from scripts.sonda_saldo_warmstart_v183 import extract_sql

    if not torch.cuda.is_available():
        raise SystemExit('CUDA no disponible')

    quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type='nf4',
                              bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=torch.bfloat16)
    kwargs = dict(local_files_only=True, quantization_config=quant,
                  device_map={'': 0}, dtype=torch.bfloat16, low_cpu_mem_usage=True)
    # Esta línea faltaba en el bloque anterior. Es igual a la sonda que sí cargó el modelo.
    if os.environ.get('HF_HUB_CACHE'):
        kwargs['cache_dir'] = os.environ['HF_HUB_CACHE']
    print('Cargando modelo base y adaptador v1.8.3 (solo inferencia)...', flush=True)
    base = AutoModelForCausalLM.from_pretrained(MODEL_ID, **kwargs)
    model = PeftModel.from_pretrained(base, str(ADAPTER), is_trainable=False)
    model.eval()
    sg, exp, error_level = get_sqlglot()
    results = []
    total_tp = total_gold = total_pred = 0
    for i, case in enumerate(rows, 1):
        prompt = next(m['content'] for m in case['messages'] if m['role'] == 'user')
        gold = next(m['content'] for m in case['messages'] if m['role'] == 'assistant')
        inputs = tokenizer.apply_chat_template(
            [{'role': 'user', 'content': prompt}], tokenize=True,
            add_generation_prompt=True, return_tensors='pt'
        ).to('cuda:0')
        with torch.inference_mode():
            output = model.generate(**inputs, do_sample=False, max_new_tokens=256,
                                   pad_token_id=tokenizer.pad_token_id,
                                   eos_token_id=tokenizer.eos_token_id)
        decoded = tokenizer.decode(output[0][inputs['input_ids'].shape[1]:],
                                   skip_special_tokens=True)
        predicted = extract_sql(decoded)
        a = analyze_pair(gold, predicted, sg, exp, error_level)
        s = a.get('overall_component_score')
        if s is not None:
            tp = s['true_positive']
            ngold = s['gold_count']
            npred = s['predicted_count']
        else:
            ast, _, ro = parse_sql(gold, sg, exp, error_level)
            if not ro:
                raise SystemExit('Gold no es SELECT de solo lectura: ' + case['id'])
            ngold = sum(sum(c.values()) for c in components_of(ast, exp).values())
            tp, npred = 0, 0
        total_tp += tp
        total_gold += ngold
        total_pred += npred
        record = {'id': case['id'], 'parse': a['prediction_parse_ok'],
                  'read_only': a['prediction_read_only_shape'],
                  'set_proxy': a['component_set_match_proxy'],
                  'f1': s['f1'] if s else 0.0,
                  'diferencias': [k for k, v in (a.get('component_scores') or {}).items()
                                  if v['exact_component_match'] is False]}
        results.append(record)
        print(f"{i}/7 {record['id']}: parse={record['parse']} set={record['set_proxy']} F1={record['f1']:.4f}", flush=True)
        del inputs, output
    micro_f1 = 2 * total_tp / (total_gold + total_pred) if total_gold + total_pred else 0
    summary = {'model': ADAPTER.name, 'evaluation': 'Local AST component matching: 7 historical validation cases',
               'parse_ok': sum(r['parse'] for r in results),
               'read_only_ok': sum(r['read_only'] for r in results),
               'set_proxy_ok': sum(r['set_proxy'] is True for r in results),
               'micro_f1': round(micro_f1, 6), 'cases': results,
               'limitations': 'Not Spider official EM, PostgreSQL EX, TS, VES or independent benchmark'}
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    with REPORT.open('x', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print('\n=== RESULTADO V1.8.3 SOBRE 7 CASOS ===')
    print('Parse:', summary['parse_ok'], '/7 | Solo lectura:', summary['read_only_ok'], '/7')
    print('Set proxy:', summary['set_proxy_ok'], '/7 | Micro F1:', summary['micro_f1'])
    print('Referencia v1.7: Set proxy 3/7; Micro F1 0.725')
    print('Reporte:', REPORT)
    print('Sin entrenamiento, test congelado ni PostgreSQL.')

if __name__ == '__main__':
    main()
