#!/usr/bin/env python3
"""Verifica la coherencia del diseño A0/A1/A2/B (configs/qlora_v20_grid.yaml) en modo plan, sin modelo ni GPU.

  ./venvQLoRA/bin/python src/training/check_experiment_grid.py [--out audits/training_v20/grid_check.json]

Comprueba: (1) cada comparación difiere EXACTAMENTE en las claves de los factores declarados; (2) las constantes
obligatorias (incluido max_grad_norm) son idénticas en las cuatro; (3) A0 coincide con la configuración histórica v1.7
salvo la validación (eliminada) y las claves explícitas que reproducen los valores por defecto históricos;
(4) plan() se ejecuta para cada configuración y semilla.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from training.train_qlora_xiyansql_v2 import load_config, plan  # noqa: E402

HISTORICAL_V17 = "configs/qlora_v17_json_v10_balanced.yaml"
# Diferencias admitidas A0↔v1.7: validación eliminada y claves explícitas con el valor implícito del entrenador histórico.
A0_ALLOWED = {"paths.validation": (None,), "dataset.validation_examples": (None,), "paths.output": (None,),
              "training.lr_scheduler": ("constant",), "training.warmup_ratio": (0.0,),
              "training.max_grad_norm": (None,), "training.weight_decay": (0.01,)}
IGNORED = {"experiment.id"}


def flat(d: dict, pre: str = "") -> dict:
    out = {}
    for k, v in d.items():
        key = f"{pre}{k}"
        out.update(flat(v, key + ".") if isinstance(v, dict) else {key: v})
    return out


def diff(a: dict, b: dict) -> set[str]:
    return {k for k in set(a) | set(b) if k not in IGNORED and a.get(k) != b.get(k)}


def check(grid_path: str = "configs/qlora_v20_grid.yaml") -> dict:
    grid = yaml.safe_load((ROOT / grid_path).read_text(encoding="utf-8"))
    cfgs = {n: load_config(p) for n, p in grid["configuraciones"].items()}
    fl = {n: flat(c) for n, c in cfgs.items()}
    errors, comps = [], []
    for c in grid["comparaciones"]:
        expected = {k for f in c["factores"] for k in grid["factores"][f]}
        got = diff(fl[c["de"]], fl[c["a"]])
        comps.append({"par": f"{c['de']}→{c['a']}", "factores": c["factores"], "claves_distintas": sorted(got),
                      "coherente": got == expected})
        if got != expected:
            errors.append(f"{c['de']}→{c['a']}: difiere en {sorted(got)}, se esperaba {sorted(expected)}")
    for k in grid["constantes_obligatorias"]:
        vals = {json.dumps(f.get(k)) for f in fl.values()}
        if len(vals) != 1:
            errors.append(f"constante no constante: {k} = {vals}")
    hist = flat(yaml.safe_load((ROOT / HISTORICAL_V17).read_text(encoding="utf-8")))
    a0_vs_hist = sorted(diff(hist, fl["A0"]))
    bad = [k for k in a0_vs_hist if k not in A0_ALLOWED or fl["A0"].get(k) not in A0_ALLOWED[k]]
    if bad:
        errors.append(f"A0 difiere de v1.7 en claves no admitidas: {bad}")
    plans = {n: [plan(c, s) for s in grid["semillas"]] for n, c in cfgs.items()}
    for n, ps in plans.items():
        if len({p["pasos_optimizador"] for p in ps}) != 1 or [p["semilla"] for p in ps] != grid["semillas"]:
            errors.append(f"plan incoherente para {n}")
    return {"estado": "PASA" if not errors else "FALLA", "errores": errors, "comparaciones": comps,
            "a0_vs_v17_diferencias": a0_vs_hist,
            "planes": {n: {k: ps[0][k] for k in ("pasos_optimizador", "warmup_pasos", "scheduler", "max_grad_norm",
                                                 "lr_por_paso_muestra", "lora")} | {"semillas": grid["semillas"]}
                       for n, ps in plans.items()},
            "reproducibilidad": grid["reproducibilidad"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    a = ap.parse_args()
    res = check()
    if a.out:
        out = ROOT / a.out
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("x", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=2)
    print(json.dumps({k: res[k] for k in ("estado", "errores", "comparaciones", "a0_vs_v17_diferencias")},
                     ensure_ascii=False, indent=1))
    for n, p in res["planes"].items():
        print(f"{n:3} pasos={p['pasos_optimizador']} warmup={p['warmup_pasos']} sched={p['scheduler']:8} "
              f"clip={p['max_grad_norm']} params_LoRA={p['lora']['parametros_entrenables_estimados']:,} "
              f"LR={list(p['lr_por_paso_muestra'].values())}")
    sys.exit(0 if res["estado"] == "PASA" else 1)


if __name__ == "__main__":
    main()
