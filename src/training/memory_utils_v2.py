#!/usr/bin/env python3
"""Utilidades de memoria para QLoRA v2.0 (sin GPU en las pruebas).

1) masked_lm_loss: calcula los logits SOLO en las posiciones cuyo token siguiente tiene etiqueta (≠ -100), usando
   `logits_to_keep` de transformers. Es la misma pérdida que ForCausalLMLoss (CE media sobre tokens etiquetados, logits
   en fp32); cambia solo cuántas filas de logits se materializan. Preserva matemáticamente A0 (diferencias de redondeo
   posibles por el orden de las operaciones, no por el objetivo).

2) estimate(): estimación ARITMÉTICA del pico de memoria asignada a partir de config.json del modelo (no carga pesos).
   Es una cota orientativa; la medición válida es el smoke.

  ./venvQLoRA/bin/python src/training/memory_utils_v2.py --model-config <config.json> [--tokens 818 --etiquetados N]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

GIB = 1024 ** 3


def masked_lm_loss(model, batch: dict):
    import torch.nn.functional as F
    labels = batch["labels"]
    if labels.shape[0] != 1:
        raise ValueError("masked_lm_loss asume batch físico 1 (como el entrenador)")
    shift = labels[0, 1:]
    pos = (shift != -100).nonzero(as_tuple=True)[0]
    out = model(input_ids=batch["input_ids"], attention_mask=batch["attention_mask"], logits_to_keep=pos)
    return F.cross_entropy(out.logits[0].float(), shift[pos])


def decoder_linear_params(c: dict) -> int:
    h, i, L = c["hidden_size"], c["intermediate_size"], c["num_hidden_layers"]
    kv = h // c["num_attention_heads"] * c["num_key_value_heads"]
    return L * (h * h + 2 * h * kv + h * h + 3 * h * i)


def estimate(c: dict, lora_params: int, tokens: int, labeled: int, *, emb_fp32: bool = True,
             logits_solo_etiquetados: bool = False) -> dict:
    """Componentes en GiB de la memoria ASIGNADA por PyTorch (sin contexto CUDA ni caché del asignador)."""
    v, h, i, L = c["vocab_size"], c["hidden_size"], c["intermediate_size"], c["num_hidden_layers"]
    n_emb = 1 if c.get("tie_word_embeddings") else 2
    w4 = decoder_linear_params(c)
    rows = labeled if logits_solo_etiquetados else tokens
    comp = {
        "pesos_nf4_y_estados_cuantizacion": w4 * (0.5 + 0.127 / 8) / GIB,
        "embed_y_lm_head": n_emb * v * h * (4 if emb_fp32 else 2) / GIB,
        "lora_pesos_grad_adam_fp32": lora_params * 16 / GIB,
        # logits fp32 (lm_head fp32) + log_softmax + gradiente de logits, en el pico del backward
        "logits_y_perdida": 3 * rows * v * 4 / GIB,
        # checkpointing: entrada de cada capa en bf16 + recomputación de una capa (MLP domina)
        "activaciones_checkpointing": (L * tokens * h * 2 + tokens * (4 * i + 6 * h) * 2) / GIB,
    }
    comp["total_estimado"] = sum(comp.values())
    return comp


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model-config", type=Path, required=True)
    ap.add_argument("--tokens", type=int, default=818)
    ap.add_argument("--etiquetados", type=int, required=True)
    a = ap.parse_args()
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from training.schedule_utils_v2 import ALL_LINEAR, lora_trainable_params
    c = json.loads(a.model_config.read_text(encoding="utf-8"))
    rows = {}
    for name, mods in (("q/v r8 (A0, A2)", ["q_proj", "v_proj"]), ("todas las lineales r8 (A1, B)", ALL_LINEAR)):
        lp = lora_trainable_params(8, mods)
        for emb32 in (True, False):
            for masked in (False, True):
                e = estimate(c, lp, a.tokens, a.etiquetados, emb_fp32=emb32, logits_solo_etiquetados=masked)
                rows[f"{name} | embed/lm_head {'fp32' if emb32 else 'bf16'} | logits "
                     f"{'etiquetados' if masked else 'completos'}"] = {k: round(v, 2) for k, v in e.items()}
    print(json.dumps(rows, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
