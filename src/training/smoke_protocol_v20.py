#!/usr/bin/env python3
"""Protocolo de smoke de memoria para A0/A1/A2/B (G7). Los pasos `select` y `report` NO usan GPU.

  CUDA_VISIBLE_DEVICES='' ./venvQLoRA/bin/python src/training/smoke_protocol_v20.py --step select
      Tokeniza en CPU el TRAIN de la rejilla y congela los 8 ejemplos más largos en
      audits/training_v20/smoke_selection_v1.json (no sobrescribe).
  ./venvQLoRA/bin/python src/training/smoke_protocol_v20.py --step plan
      Imprime los comandos: UNA configuración por ejecución, en orden A0, A2, A1, B (de menor a mayor memoria esperada).
  ./venvQLoRA/bin/python src/training/smoke_protocol_v20.py --step report
      Resume outputs/metrics/*_smoke*.json frente al límite de configs/qlora_v20_grid.yaml (sin cambiarlo).

Indicadores registrados por el smoke (train_qlora_xiyansql_v2.py --mode smoke):
  peak_vram_gib            torch.cuda.max_memory_allocated: tensores vivos de PyTorch (lo que reportaba el histórico).
  peak_vram_reserved_gib   torch.cuda.max_memory_reserved: caché del asignador de PyTorch (≥ asignada). Es la que
                           compara G7 con el límite.
  dedicated_total_gib      torch.cuda.mem_get_info()[1]: VRAM dedicada visible para CUDA.
  nvidia_smi_peak_used_mib pico de memory.used muestreado con nvidia-smi (incluye contexto CUDA y otros procesos).
  desborde_memoria_compartida  reservada > dedicada: solo posible si el controlador de Windows (WDDM/WSL2) desvía
                           asignaciones a memoria compartida del sistema. Esa memoria no se puede leer desde WSL2.
  segundos_por_paso        tiempo de pared por paso de optimizador (el desborde lo multiplica).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

GRID = ROOT / "configs/qlora_v20_grid.yaml"
SELECTION = ROOT / "audits/training_v20/smoke_selection_v1.json"
ORDER = ["A0", "A2", "A1", "B"]
N = 8


def _grid():
    return yaml.safe_load(GRID.read_text(encoding="utf-8"))


def _train_path() -> Path:
    g = _grid()
    trains = {yaml.safe_load((ROOT / p).read_text(encoding="utf-8"))["paths"]["train"]
              for p in g["configuraciones"].values()}
    if len(trains) != 1:
        raise SystemExit("Las configuraciones no comparten TRAIN; la selección no es común")
    return ROOT / trains.pop()


def select_longest(lengths: list[int], n: int = N) -> list[int]:
    """Índices de los n ejemplos más largos; empates por índice (determinista)."""
    return sorted(range(len(lengths)), key=lambda i: (-lengths[i], i))[:n]


def step_select():
    from data.prepare_training_data import load_split  # tokenizador en CPU, sin modelo
    train = _train_path()
    contract = yaml.safe_load((ROOT / _grid()["configuraciones"]["A0"]).read_text())["dataset"]["contract_version"]
    data = load_split("train", train, contract)
    ids = [json.loads(l)["id"] for l in train.read_text(encoding="utf-8").splitlines() if l.strip()]
    lengths = [len(ex["input_ids"]) for ex in data]
    idx = select_longest(lengths)
    sel = {"train": str(train.relative_to(ROOT)), "train_sha256": hashlib.sha256(train.read_bytes()).hexdigest(),
           "indices": idx, "ids": [ids[i] for i in idx], "tokens": [lengths[i] for i in idx],
           "tokens_max_dataset": max(lengths), "tokens_media_dataset": round(sum(lengths) / len(lengths), 1)}
    SELECTION.parent.mkdir(parents=True, exist_ok=True)
    with SELECTION.open("x", encoding="utf-8") as fh:
        json.dump(sel, fh, ensure_ascii=False, indent=2)
    print(json.dumps(sel, ensure_ascii=False, indent=1))


def step_plan():
    g = _grid()
    print("# Una configuración por ejecución; comprobar entre ejecuciones que no queda ningún proceso en la GPU:")
    print("#   nvidia-smi --query-compute-apps=pid --format=csv,noheader   (debe salir vacío)")
    for name in ORDER:
        print(f"./venvQLoRA/bin/python src/training/train_qlora_xiyansql_v2.py --config {g['configuraciones'][name]} "
              f"--mode smoke --seed 42")
    print("# Si una ejecución termina en OOM, el proceso se detiene y deja <id>_s42_smoke_OOM.json; no se reintenta")
    print("# cambiando batch, max_length ni r. Después: smoke_protocol_v20.py --step report")


def summarize(metrics: list[dict], limit: float) -> dict:
    out = {}
    for m in metrics:
        reasons = []
        if m.get("oom"):
            reasons.append("OOM")
        if m.get("peak_vram_reserved_gib") is None:
            reasons.append("sin memoria reservada registrada")
        elif m["peak_vram_reserved_gib"] > limit:
            reasons.append(f"reservada {m['peak_vram_reserved_gib']:.2f} GiB > límite {limit}")
        if m.get("desborde_memoria_compartida"):
            reasons.append("desborde a memoria compartida")
        if m.get("seleccion_smoke") != "smoke_selection_v1":
            reasons.append("no usó la selección congelada")
        out[m["experiment_id"]] = {"ok": not reasons, "motivos": reasons,
                                   **{k: m.get(k) for k in ("peak_vram_gib", "peak_vram_reserved_gib",
                                                            "dedicated_total_gib", "nvidia_smi_peak_used_mib",
                                                            "segundos_por_paso")}}
    return out


def step_report():
    g = _grid()
    files = sorted((ROOT / "outputs/metrics").glob("xiyansql_v20_*_smoke*.json"))
    if not files:
        print("Sin smokes v2.0 registrados")
        return
    from training.g7_policy_v2 import evaluate_configs, load_policy
    v2 = evaluate_configs(load_policy(), g)["configuraciones"]
    print(json.dumps({"politica_v2_vigente": {k: {"estado": c["estado"], "ejecuciones": {
        r: {x: e[x] for x in ("estado", "smoke_completado", "OOM", "memoria_compartida", "advertencia_rendimiento",
                              "bloqueos", "advertencias")} for r, e in c["ejecuciones"].items()}} for k, c in v2.items()},
        "referencia_v1_7_2_gib": summarize([json.loads(p.read_text(encoding="utf-8")) for p in files],
                                           g["presupuesto_memoria"]["limite_pico_reservado_gib"])},
        ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--step", choices=("select", "plan", "report"), required=True)
    {"select": step_select, "plan": step_plan, "report": step_report}[ap.parse_args().step]()


if __name__ == "__main__":
    main()
