#!/usr/bin/env python3
"""Sonda de inferencia limitada: 4 solicitudes sinteticas de saldo_cuenta.
No entrena, no toca el test congelado, no ejecuta SQL ni usa PostgreSQL.
Los casos son variaciones de UNA familia, no un benchmark independiente certificado.
"""
from __future__ import annotations
import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
SOURCE = ROOT / 'data/processed/v1.8.3_saldo_contract/train_xiyansql.jsonl'
ADAPTER = ROOT / 'outputs/adapters/xiyansql_v17_json_v10_balanced_full'
REPORT = ROOT / 'outputs/metrics/xiyansql_v17_saldo_contrato_sonda_4.json'


def make_cases():
    rows = [json.loads(x) for x in SOURCE.read_text(encoding='utf-8').splitlines() if x.strip()]
    baselines = {r['id']:r for r in rows if r['id'].startswith('LB-V183-SALDO-CONTRATO-01-')}
    spec = [
        ('01', '2028-02-01', '2028-03-01'),
        ('02', '2028-04-01', '2028-05-01'),
        ('03', '2028-06-01', '2028-07-01'),
        ('04', '2028-08-01', '2028-09-01'),
    ]
    training_inputs = {next(m['content'] for m in r['messages'] if m['role']=='user') for r in rows}
    ret = []
    for suffix, start, end in spec:
        orig = baselines['LB-V183-SALDO-CONTRATO-01-' + suffix]
        prompt = next(m['content'] for m in orig['messages'] if m['role']=='user')
        gold = next(m['content'] for m in orig['messages'] if m['role']=='assistant')
        for before, after in [('2026-01-01', start), ('2026-02-01', end)]:
            assert prompt.count(before)==2, (suffix, before, 'prompt')
            assert gold.count(before)==1, (suffix, before, 'gold')
            prompt = prompt.replace(before, after)
            gold = gold.replace(before, after)
        if prompt in training_inputs:
            raise ValueError('Entrada identica a una del entrenamiento, se detiene')
        ret.append({'id': 'SALDO-SONDA-2028-' + suffix, 'prompt':prompt, 'gold_sql':gold})
    assert len({x['prompt'] for x in ret})==4
    return ret


def extract_sql(decoded):
    text = decoded.strip()
    match = re.search(r'```(?:sql)?\s*(.*?)```', text, flags=re.I|re.S)
    if match:
        text = match.group(1).strip()
    else:
        text = re.sub(r'^```sql\s*', '', text, flags=re.I).strip()
        text = text.split('```')[0].strip()
    if text.upper().startswith('SQL:'):
        text=text[4:].strip()
    if ';' in text:
        text = text.split(';')[0].strip() + ';'
    return text


def check_cases(cases):
    from evaluation.evaluate_sql_components_v1 import get_sqlglot, analyze_pair
    sqlglot,exp,ErrorLevel=get_sqlglot()
    for c in cases:
        a=analyze_pair(c['gold_sql'],c['gold_sql'],sqlglot,exp,ErrorLevel)
        assert a['component_set_match_proxy'] is True and a['prediction_read_only_shape']
        assert a['overall_component_score']['f1']==1


def run(cases):
    if REPORT.exists():
        raise SystemExit('El reporte ya existe y no se sobrescribira: '+str(REPORT))
    if not ADAPTER.is_dir():
        raise SystemExit('No se encontro adaptador entrenado v1.7: '+str(ADAPTER))
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env')
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, BitsAndBytesConfig
    from data.prepare_training_data import tokenizer, MODEL_ID
    from evaluation.evaluate_sql_components_v1 import get_sqlglot,analyze_pair
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise SystemExit('Esta prueba de inferencia necesita CUDA con BF16')
    print('Cargando modelo base y adaptador v1.7; no se entrena...', flush=True)
    quant=BitsAndBytesConfig(load_in_4bit=True,bnb_4bit_quant_type='nf4',bnb_4bit_use_double_quant=True,bnb_4bit_compute_dtype=torch.bfloat16)
    kwargs={'local_files_only':True,'quantization_config':quant,'device_map':{'':0},'dtype':torch.bfloat16,'low_cpu_mem_usage':True}
    if os.environ.get('HF_HUB_CACHE'):
        kwargs['cache_dir']=os.environ['HF_HUB_CACHE']
    base=AutoModelForCausalLM.from_pretrained(MODEL_ID,**kwargs)
    model=PeftModel.from_pretrained(base,str(ADAPTER),is_trainable=False)
    model.eval()
    s,exp,err=get_sqlglot()
    results=[]
    for i,c in enumerate(cases,1):
        prompt=c['prompt']
        inputs=tokenizer.apply_chat_template([{'role':'user','content':prompt}],tokenize=True,add_generation_prompt=True,return_tensors='pt').to('cuda:0')
        with torch.inference_mode():
            output=model.generate(**inputs,do_sample=False,max_new_tokens=256,pad_token_id=tokenizer.pad_token_id,eos_token_id=tokenizer.eos_token_id)
        decoded=tokenizer.decode(output[0][inputs['input_ids'].shape[1]:],skip_special_tokens=True)
        pred=extract_sql(decoded)
        a=analyze_pair(c['gold_sql'],pred,s,exp,err)
        score=a.get('overall_component_score') or {}
        row={'id':c['id'],'parse':a['prediction_parse_ok'],'read_only_ast':a['prediction_read_only_shape'],'component_set_match_local':a.get('component_set_match_proxy'),'component_micro_f1':score.get('f1'),'parse_error_type':a.get('prediction_parse_error_type')}
        results.append(row)
        print(f"{i}/4 {c['id']}: parse={row['parse']} set_proxy={row['component_set_match_local']} F1={row['component_micro_f1']}",flush=True)
        del output,inputs
    summary={'description':'Sonda estructural, 4 variaciones de una familia; no EX oficial ni certificacion financiera',
             'model':'xiyansql_v17_json_v10_balanced_full',
             'cases':results,'parse_ok':sum(bool(r['parse']) for r in results),
             'set_proxy_ok':sum(r['component_set_match_local'] is True for r in results),
             'micro_f1_mean_unweighted':round(sum(r['component_micro_f1'] or 0 for r in results)/4,4)}
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    REPORT.write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print('RESULTADO:',summary['set_proxy_ok'],'/4 | F1 medio:',summary['micro_f1_mean_unweighted'])
    print('Reporte:',REPORT)
    print('IMPORTANTE: no equivale a Exact Match oficial, EX, TS, VES ni F1 general de 7 casos')


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--mode',choices=['check','run'],default='check')
    args=p.parse_args()
    cases=make_cases()
    check_cases(cases)
    print('SONDA: OK | 4 casos sintéticos de 2028 diferentes del entrenamiento | sin test congelado')
    if args.mode=='run':
        run(cases)
    else:
        print('No se usó GPU. Para inferencia: --mode run')

if __name__=='__main__':
    main()
