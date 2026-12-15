#!/usr/bin/env python3
"""A/B sin entrenamiento de una mejora de prompt en 4 sondas sintéticas saldo_cuenta.
No usa test congelado ni datos financieros. Base y mismo adaptador para A/B.
"""
import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'src'))

OLD_EVIDENCE = 'Group debit and credit by account and account type; do not derive account balance.'
NEW_EVIDENCE = 'Group debit and credit by account and account type; do not derive account balance. Return only account_code, account_type, total_debit and total_credit, in this order. Use GROUP BY aa.id, aa.code, aa.type; do not group by aa.name. Do not add ORDER BY when the request has an empty order_by.'
ADAPTER_NAMES = {
    'v17': 'xiyansql_v17_json_v10_balanced_full',
    'v183': 'xiyansql_v183_saldo_warmstart_full',
}


def cases_ab():
    from scripts.sonda_saldo_warmstart_v183 import make_cases
    cases = make_cases()
    assert len(cases) == 4
    variants = []
    for c in cases:
        prompt = c['prompt']
        if prompt.count(OLD_EVIDENCE) != 1:
            raise RuntimeError('No se encuentra exactamente una evidencia conocida en '+c['id'])
        changed = prompt.replace(OLD_EVIDENCE, NEW_EVIDENCE, 1)
        assert changed != prompt
        assert changed.count(NEW_EVIDENCE) == 1
        variants.append((c, prompt, changed))
    return variants


def shape_projections(sql, gold):
    import sqlglot
    from sqlglot import exp
    try:
        p = sqlglot.parse_one(sql, read='postgres', error_level='RAISE')
        g = sqlglot.parse_one(gold, read='postgres', error_level='RAISE')
        if not isinstance(p, exp.Select):
            return False, False, False, []
        projections = [e.sql(dialect='postgres') for e in p.expressions]
        gold_projections = [e.sql(dialect='postgres') for e in g.expressions]
        names = [e.alias_or_name for e in p.expressions]
        return projections == gold_projections, bool(p.args.get('order')), bool(p.find(exp.CTE)), names
    except Exception:
        return False, False, False, []


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--mode', choices=['check', 'run'], default='check')
    parser.add_argument('--adapter', choices=['v17','v183'], default='v183')
    args = parser.parse_args()
    items = cases_ab()
    print('PRECHECK OK | 4 casos sintéticos de 2028 | prompt A y B | test congelado intacto', flush=True)
    if args.mode == 'check':
        print('GPU: no usada | ERP: no modificado | adaptar el prompt solo si B mejora')
        return

    adapter_name = ADAPTER_NAMES[args.adapter]
    adapter_path = ROOT/'outputs/adapters'/adapter_name
    report_path = ROOT/'outputs/metrics'/f'xiyansql_{args.adapter}_saldo_prompt_ab_4.json'
    if report_path.exists():
        raise SystemExit('Reporte existente: no se sobrescribe: '+str(report_path))
    if not (adapter_path/'adapter_config.json').exists():
        raise SystemExit('Adaptador no encontrado: '+str(adapter_path))

    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env')
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, BitsAndBytesConfig
    from data.prepare_training_data import tokenizer, MODEL_ID
    from evaluation.evaluate_sql_components_v1 import get_sqlglot, analyze_pair
    from scripts.sonda_saldo_warmstart_v183 import extract_sql
    if not torch.cuda.is_available():
        raise SystemExit('CUDA no está disponible')
    quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type='nf4', bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=torch.bfloat16)
    kwargs = {'local_files_only':True,'quantization_config':quant, 'device_map':{'':0}, 'dtype':torch.bfloat16, 'low_cpu_mem_usage':True}
    if os.environ.get('HF_HUB_CACHE'):
        kwargs['cache_dir'] = os.environ['HF_HUB_CACHE']
    print('Cargando una vez el modelo base y el adaptador '+args.adapter+'; NO se entrena...', flush=True)
    base = AutoModelForCausalLM.from_pretrained(MODEL_ID, **kwargs)
    model = PeftModel.from_pretrained(base, str(adapter_path), is_trainable=False)
    model.eval()
    sg, exp, err = get_sqlglot()
    results = []
    for case, prompt_a, prompt_b in items:
        for variant, prompt in [('A_original', prompt_a), ('B_instruccion', prompt_b)]:
            tokenized = tokenizer.apply_chat_template(
                [{'role':'user','content':prompt}], tokenize=True,
                add_generation_prompt=True, return_tensors='pt',
            ).to('cuda:0')
            with torch.inference_mode():
                output = model.generate(
                    **tokenized, do_sample=False, max_new_tokens=256,
                    pad_token_id=tokenizer.pad_token_id,
                    eos_token_id=tokenizer.eos_token_id,
                )
            decoded = tokenizer.decode(output[0][tokenized['input_ids'].shape[1]:], skip_special_tokens=True)
            prediction = extract_sql(decoded)
            analyzed = analyze_pair(case['gold_sql'], prediction, sg, exp, err)
            exact_projection, has_order, has_cte, names = shape_projections(prediction, case['gold_sql'])
            score = analyzed.get('overall_component_score') or {}
            result = {
                'case_id': case['id'], 'variant': variant,
                'parse_ok': bool(analyzed['prediction_parse_ok']),
                'read_only_shape': bool(analyzed['prediction_read_only_shape']),
                'set_proxy': analyzed.get('component_set_match_proxy') is True,
                'ast_f1': score.get('f1'),
                'exact_gold_projection': exact_projection,
                'extra_order_by': has_order,
                'has_cte': has_cte,
                'select_aliases': names,
            }
            results.append(result)
            print(f"{case['id']} {variant}: set={result['set_proxy']} proyeccion_exacta={exact_projection} ORDER_BY_extra={has_order} F1={result['ast_f1']}", flush=True)
            del tokenized, output

    summary = {}
    for label in ('A_original','B_instruccion'):
        rows = [r for r in results if r['variant']==label]
        summary[label] = {
            'set_proxy': sum(r['set_proxy'] for r in rows),
            'projection_exact': sum(r['exact_gold_projection'] for r in rows),
            'unnecessary_order_by': sum(r['extra_order_by'] for r in rows),
            'ast_f1_mean_unweighted': round(sum((r['ast_f1'] or 0) for r in rows)/len(rows),4),
        }
    output_report = {
        'adapter':str(adapter_path),
        'note':'Misma familia y 4 preguntas sintéticas; A/B prompt, sin test congelado. No mide EX ni F1 general.',
        'summary':summary, 'results':results,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(output_report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('\n=== RESUMEN A/B PROMPT SALDO ===')
    for name, result in summary.items():
        print(name, result)
    print('Reporte:', report_path)
    print('No se modificaron pesos, ERP ni datos de validación. No se ejecutó PostgreSQL.')

if __name__ == '__main__':
    main()
