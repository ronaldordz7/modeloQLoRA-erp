#!/usr/bin/env python3
"""Ajuste experimental focalizado. Reutiliza v1.7 y conserva originales.

Modos: check (sin GPU), smoke (8 ejemplos, 4 Gold + 4 saldo), full (124 ejemplos).
El entrenamiento NO prueba calidad ni seguridad; medir con la sonda y el benchmark posterior.
"""
from __future__ import annotations
import argparse
import json
import math
import os
import re
import sys
import gc
from pathlib import Path
from collections import Counter

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src'))
CONFIG = ROOT/'configs/qlora_v183_saldo_warmstart.yaml'


def preflight(mode):
    cfg = yaml.safe_load(CONFIG.read_text(encoding='utf-8'))
    assert cfg['experiment']['id']=='xiyansql_v183_saldo_warmstart'
    assert cfg['dataset']['train_examples']==124
    assert cfg['training']['num_train_epochs']==1
    assert cfg['training']['per_device_train_batch_size']==1
    assert cfg['training']['gradient_accumulation_steps']==4
    assert cfg['model']['max_length']==1024
    assert cfg['training']['learning_rate']==0.00003
    root=ROOT.resolve()
    paths={}
    for key in ('train','validation'):
        p=(ROOT/cfg['paths'][key]).resolve()
        assert p.is_relative_to(root/'data'/'processed'), f'Ruta insegura {key}'
        assert p.is_file(), f'Falta {key}: {p}'
        paths[key]=p
    adapter=(ROOT/cfg['warmstart']['adapter']).resolve()
    assert adapter.is_relative_to(root/'outputs'/'adapters')
    assert (adapter/'adapter_config.json').is_file(), f'Falta adaptador de partida: {adapter}'
    lora=json.loads((adapter/'adapter_config.json').read_text(encoding='utf-8'))
    assert lora.get('r')==8 and lora.get('lora_alpha')==16, 'LoRA base incompatible'
    assert {'q_proj','v_proj'}<=set(lora.get('target_modules',[])), 'Módulos LoRA incompatibles'
    rows=[json.loads(line) for line in paths['train'].read_text(encoding='utf-8').splitlines() if line.strip()]
    assert len(rows)==124
    assert len({r['id'] for r in rows})==124
    assert sum(bool(re.fullmatch(r'LB-GOLD-\d{4}',r['id'])) for r in rows)==100
    assert sum(r['id'].startswith('LB-V183-SALDO-CONTRATO-') for r in rows)==24
    assert all(len(r['messages'])==2 and [m['role'] for m in r['messages']]==['user','assistant'] for r in rows)
    historical=[json.loads(line) for line in paths['validation'].read_text(encoding='utf-8').splitlines() if line.strip()]
    assert len(historical)==7
    assert not {r['id'] for r in rows}&{r['id'] for r in historical}
    if mode!='check':
        out=ROOT/'outputs/adapters'/f"{cfg['experiment']['id']}_{mode}"
        metric=ROOT/'outputs/metrics'/f"{cfg['experiment']['id']}_{mode}.json"
        if out.exists() or metric.exists():
            raise FileExistsError(f'Salida existente: {out} / {metric}')
    print(f'PRECHECK OK | 100 Gold originales + 24 saldo = {len(rows)} | validación=7 | LoRA v1.7 compatible')
    print('Reutiliza el adaptador v1.7, NO parte de LoRA aleatorio.')
    return cfg,paths,adapter


def run(mode,cfg,paths,adapter):
    import torch
    from torch.optim import AdamW
    from peft import PeftModel, prepare_model_for_kbit_training
    from transformers import AutoModelForCausalLM, BitsAndBytesConfig
    from dotenv import load_dotenv
    from data.prepare_training_data import MAX_LENGTH, MODEL_ID, load_split, tokenizer
    from training.dynamic_sql_collator import DynamicSQLCollator

    load_dotenv(ROOT/'.env')
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise RuntimeError('CUDA/BF16 requerido')
    assert cfg['model']['id']==MODEL_ID
    assert cfg['model']['max_length']==MAX_LENGTH
    torch.manual_seed(42)
    torch.cuda.manual_seed_all(42)
    train=load_split('train',paths['train'],cfg['dataset']['contract_version'])
    validation=load_split('validation',paths['validation'],cfg['dataset']['contract_version'])
    assert len(train)==124 and len(validation)==7
    if mode=='smoke':
        train=train[:4]+train[-4:]
        print('SMOKE: 4 Gold históricos y 4 casos contractuales; no evalúa precisión.')
    else:
        print('FULL: 124 casos, 100 Gold + 24 saldo contractual; 1 época, LR=3e-5')
    accum=4
    quant=BitsAndBytesConfig(load_in_4bit=True,bnb_4bit_quant_type='nf4',bnb_4bit_use_double_quant=True,bnb_4bit_compute_dtype=torch.bfloat16)
    kwargs=dict(quantization_config=quant,device_map={'':0},dtype=torch.bfloat16,low_cpu_mem_usage=True,local_files_only=True)
    if os.environ.get('HF_HUB_CACHE'):
        kwargs['cache_dir']=os.environ['HF_HUB_CACHE']
    base=AutoModelForCausalLM.from_pretrained(MODEL_ID,**kwargs)
    base.config.use_cache=False
    base=prepare_model_for_kbit_training(base,use_gradient_checkpointing=True)
    model=PeftModel.from_pretrained(base,str(adapter),is_trainable=True)
    trainable=sum(p.numel() for p in model.parameters() if p.requires_grad)
    assert 0<trainable<50_000_000, f'Parámetros entrenables inesperados: {trainable}'
    print('Parámetros LoRA entrenables:',trainable)
    model.train()
    optim=AdamW([p for p in model.parameters() if p.requires_grad],lr=3e-5)
    collator=DynamicSQLCollator(tokenizer.pad_token_id)
    def batch(example):
        return {k:v.to('cuda:0') for k,v in collator([example]).items()}
    order=torch.randperm(len(train),generator=torch.Generator().manual_seed(42)).tolist()
    losses=[]
    optim.zero_grad(set_to_none=True)
    for start in range(0,len(order),accum):
        group=order[start:start+accum]
        optim.zero_grad(set_to_none=True)
        loss_acc=0.0
        for idx in group:
            inputs=batch(train[idx])
            output=model(**inputs)
            loss=output.loss
            if not torch.isfinite(loss):
                raise RuntimeError('Loss no finita')
            loss_acc+=loss.detach().item()
            (loss/len(group)).backward()
            del inputs,output,loss
        optim.step()
        losses.append(loss_acc/len(group))
        print(f"Paso {len(losses)}/{math.ceil(len(order)/accum)} | loss {losses[-1]:.4f}",flush=True)
    val_loss=None
    if mode=='full':
        model.eval()
        with torch.inference_mode():
            values=[]
            for item in validation:
                inputs=batch(item)
                output=model(**inputs)
                values.append(output.loss.item())
                del inputs,output
        val_loss=sum(values)/len(values)
    out=ROOT/'outputs'/'adapters'/f"{cfg['experiment']['id']}_{mode}"
    metric=ROOT/'outputs'/'metrics'/f"{cfg['experiment']['id']}_{mode}.json"
    # Nunca sobrescribir experimentos anteriores.
    if out.exists() or metric.exists():
        raise FileExistsError('Salida existente; no se sobrescribe')
    out.mkdir(parents=True,exist_ok=False)
    model.save_pretrained(out)
    tokenizer.save_pretrained(out)
    metric.parent.mkdir(parents=True,exist_ok=True)
    result={
        'experiment_id':cfg['experiment']['id'], 'mode':mode,
        'started_from_adapter':str(adapter.relative_to(ROOT)),
        'training_examples':len(train), 'optimizer_steps':len(losses),
        'learning_rate':3e-5, 'epochs':1, 'training_loss_mean':sum(losses)/len(losses),
        'validation_loss':val_loss,
        'note':'warm-start de v1.7 con replay; entrenamiento NO demuestra mejora. Evaluar la sonda y métricas externas.'
    }
    with metric.open('x',encoding='utf-8') as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
    print('RESULTADO:',json.dumps(result,ensure_ascii=False,indent=2))
    print('Adaptador nuevo:',out)
    del model,optim,base
    gc.collect()
    torch.cuda.empty_cache()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--mode',required=True,choices=('check','smoke','full'))
    args=parser.parse_args()
    cfg,paths,adapter=preflight(args.mode)
    if args.mode=='check':
        print('GPU: no usada; no se modificó ningún archivo')
        return
    run(args.mode,cfg,paths,adapter)


if __name__=='__main__':
    main()
