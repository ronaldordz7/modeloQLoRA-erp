#!/usr/bin/env python3
"""Condiciones del modo `exploratorio` de train_qlora_xiyansql_v2.py (entrenamiento NO_CERTIFICADO, aislado).

No toca --mode full ni su compuerta G1–G7: es un camino distinto que solo admite configuraciones de configs/exploratory/
(nunca las de la rejilla), etiquetadas NO_CERTIFICADA, con la receta de v1.7 idéntica campo a campo, y un TRAIN que
coincida con su manifiesto de construcción. Las salidas van exclusivamente a outputs/exploratory_v20/ y el camino
certificado (generate_dev_v2.resolve_model) nunca lee de allí.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

TAG = "NO_CERTIFICADA"
CONFIG_DIR = ROOT / "configs/exploratory"
OUT_ROOT = ROOT / "outputs/exploratory_v20"
RECIPE_REF = ROOT / "configs/qlora_v17_json_v10_balanced.yaml"
GRID = ROOT / "configs/qlora_v20_grid.yaml"
V17_TRAIN = ROOT / "data/processed/v1.7_json_v1.0_balanced/train_xiyansql.jsonl"
RECIPE_TRAINING = ("learning_rate", "per_device_train_batch_size", "gradient_accumulation_steps", "num_train_epochs",
                   "gradient_checkpointing", "bf16", "seed")
V2_FIXED = {"lr_scheduler": "constant", "warmup_ratio": 0.0, "max_grad_norm": None, "weight_decay": 0.01}


class ExploratoryRefused(SystemExit):
    def __init__(self, motivos: list[str]):
        self.motivos = motivos
        super().__init__("ENTRENAMIENTO EXPLORATORIO RECHAZADO:\n  - " + "\n  - ".join(motivos))


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def check(cfg: dict, config_path: str, seed: int) -> dict:
    motivos = []
    p = (ROOT / config_path).resolve()
    rel = str(p.relative_to(ROOT.resolve())).replace("\\", "/") if p.is_relative_to(ROOT.resolve()) else None
    if rel is None or not p.is_relative_to(CONFIG_DIR.resolve()):
        motivos.append(f"la configuración debe estar en {CONFIG_DIR.relative_to(ROOT)}/")
    grid = yaml.safe_load(GRID.read_text(encoding="utf-8"))
    if rel in set(grid["configuraciones"].values()):
        motivos.append("las configuraciones de la rejilla A0/A1/A2/B solo se entrenan con --mode full (compuerta)")
    if (cfg.get("exploratorio") or {}).get("etiqueta") != TAG:
        motivos.append(f"falta exploratorio.etiqueta = {TAG}")
    ref = yaml.safe_load(RECIPE_REF.read_text(encoding="utf-8"))
    if cfg.get("model") != ref["model"]:
        motivos.append("modelo/cuantización distintos de v1.7")
    if cfg.get("lora") != ref["lora"]:
        motivos.append("LoRA (r, alpha, dropout, módulos) distinto de v1.7")
    tc = cfg.get("training", {})
    diff = [k for k in RECIPE_TRAINING if tc.get(k) != ref["training"].get(k)]
    diff += [k for k, v in V2_FIXED.items() if tc.get(k, 0.01 if k == "weight_decay" else None) != v]
    if diff:
        motivos.append(f"receta distinta de v1.7 en {diff}")
    if seed != ref["training"]["seed"]:
        motivos.append(f"semilla {seed} distinta de la de v1.7 ({ref['training']['seed']})")
    man_p = ROOT / (cfg.get("exploratorio") or {}).get("manifest_train", "")
    train = ROOT / cfg["paths"]["train"]
    man = json.loads(man_p.read_text(encoding="utf-8")) if man_p.is_file() else None
    if man is None:
        motivos.append("falta el manifiesto del TRAIN exploratorio")
    else:
        if man.get("certificacion") != TAG or man.get("archivo") != cfg["paths"]["train"]:
            motivos.append("el manifiesto no corresponde a este TRAIN NO_CERTIFICADO")
        if not train.is_file() or _sha(train) != man.get("sha256"):
            motivos.append("el TRAIN no coincide con el hash de su manifiesto")
        if cfg["dataset"].get("train_examples") != man.get("registros"):
            motivos.append("dataset.train_examples distinto del manifiesto")
        if man.get("originales_intactos_sha256") != _sha(V17_TRAIN) or not man.get("primeras_400_lineas_identicas"):
            motivos.append("los 400 originales de v1.7 no están intactos")
    if motivos:
        raise ExploratoryRefused(motivos)
    return {"certificacion": TAG, "exploratorio": True, "config": rel, "config_sha256": _sha(p),
            "receta_igual_v17": True, "receta_referencia": str(RECIPE_REF.relative_to(ROOT)),
            "train": cfg["paths"]["train"], "train_sha256": man["sha256"], "manifest_train": str(man_p.relative_to(ROOT)),
            "manifest_train_sha256": _sha(man_p), "registros": man["registros"], "nuevos": man["nuevos"],
            "salidas": str(OUT_ROOT.relative_to(ROOT))}
