"""Utilidades del entrenador v2: scheduler con warmup, gradient clipping y estimación de parámetros LoRA.

Sin dependencias pesadas (solo torch). Con lr_scheduler='constant', warmup 0 y max_grad_norm=None el paso de
optimización es idéntico al del entrenador histórico (AdamW con LR constante, sin clipping).
"""
from __future__ import annotations

import math

import torch
from torch.optim.lr_scheduler import LambdaLR

SCHEDULERS = ("constant", "linear", "cosine")
# Dimensiones de XiYanSQL-QwenCoder-7B (Qwen2.5-7B): hidden, intermediate, capas, dimensión k/v (4 cabezas KV x 128).
QWEN25_7B = {"hidden": 3584, "intermediate": 18944, "layers": 28, "kv": 512}
ALL_LINEAR = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]


def count_optimizer_steps(n_examples: int, accumulation: int, epochs: int) -> int:
    return math.ceil(n_examples / accumulation) * epochs


def warmup_steps(total_steps: int, warmup_ratio: float) -> int:
    if not 0 <= warmup_ratio < 1:
        raise ValueError("warmup_ratio debe estar en [0, 1)")
    return int(math.ceil(total_steps * warmup_ratio)) if warmup_ratio else 0


def lr_factor(step: int, kind: str, n_warmup: int, total: int, min_ratio: float = 0.0) -> float:
    """Factor multiplicativo del LR para el paso de optimización `step` (0-indexado), semántica de HF."""
    if kind not in SCHEDULERS:
        raise ValueError(f"scheduler desconocido: {kind}")
    if n_warmup and step < n_warmup:
        return step / max(1, n_warmup)
    if kind == "constant":
        return 1.0
    progress = (step - n_warmup) / max(1, total - n_warmup)
    if kind == "linear":
        return max(min_ratio, 1.0 - progress)
    return max(min_ratio, 0.5 * (1.0 + math.cos(math.pi * progress)))


def build_scheduler(optimizer, kind: str, n_warmup: int, total: int, min_ratio: float = 0.0) -> LambdaLR:
    return LambdaLR(optimizer, lambda s: lr_factor(s, kind, n_warmup, total, min_ratio))


def optimizer_step(params, optimizer, scheduler, max_grad_norm: float | None):
    """Clipping opcional + paso del optimizador + paso del scheduler. Devuelve la norma previa al recorte."""
    norm = None
    if max_grad_norm is not None:
        norm = float(torch.nn.utils.clip_grad_norm_(params, max_grad_norm))
    optimizer.step()
    scheduler.step()
    return norm


def lora_trainable_params(r: int, modules: list[str], dims: dict = QWEN25_7B) -> int:
    h, i, kv, L = dims["hidden"], dims["intermediate"], dims["kv"], dims["layers"]
    shapes = {"q_proj": (h, h), "k_proj": (h, kv), "v_proj": (h, kv), "o_proj": (h, h),
              "gate_proj": (h, i), "up_proj": (h, i), "down_proj": (i, h)}
    return L * sum(r * (shapes[m][0] + shapes[m][1]) for m in modules)
