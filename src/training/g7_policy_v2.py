#!/usr/bin/env python3
"""Política G7 v2: memoria compartida permitida con controles de OOM, estabilidad, rendimiento y RAM.

No usa GPU ni entrena: solo lee los reportes de smoke ya escritos por train_qlora_xiyansql_v2.py --mode smoke.

  ./venvQLoRA/bin/python src/training/g7_policy_v2.py
      Verifica los smokes v2.0 existentes con la política v2 (y la v1 de 7,2 GiB como referencia) y escribe
      audits/training_v20/g7_verificacion_v2_<ts>.json. La primera vez fija además la instantánea de hashes de los
      reportes y adaptadores de smoke (audits/training_v20/g7_smoke_snapshot_v1.json, no se sobrescribe); la compuerta
      la usa para detectar cualquier alteración posterior de esos resultados originales.

Estados por ejecución: smoke_completado, OOM, memoria_compartida, advertencia_rendimiento (ver la política).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

POLICY = ROOT / "configs/g7_memory_policy_v2.yaml"
GRID = ROOT / "configs/qlora_v20_grid.yaml"
METRICS = ROOT / "outputs/metrics"
ADAPTERS = ROOT / "outputs/adapters"
OUT = ROOT / "audits/training_v20"
SNAPSHOT = OUT / "g7_smoke_snapshot_v1.json"


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def load_policy(path: Path = POLICY) -> dict:
    pol = yaml.safe_load(path.read_text(encoding="utf-8"))
    if pol.get("version") != 2 or not pol["memoria_compartida"]["permitida"]:
        raise ValueError("Política G7 inesperada")
    return pol


def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) else None


def classify_run(m: dict, pol: dict) -> dict:
    """Clasifica UNA ejecución de smoke (métricas o registro OOM)."""
    blocks, warns = [], []
    s, mc, est, rend, ram = (pol["smoke"], pol["memoria_compartida"], pol["estabilidad"], pol["rendimiento"],
                             pol["ram"])
    oom = bool(m.get("oom"))
    if oom:
        blocks.append("OOM")
    steps = m.get("optimizer_steps")
    completed = not oom and steps == s["pasos_optimizador_esperados"]
    if not oom and not completed:
        blocks.append(f"pasos de optimizador {steps} != {s['pasos_optimizador_esperados']}")

    # memoria
    reserved, dedicated = _num(m.get("peak_vram_reserved_gib")), _num(m.get("dedicated_total_gib"))
    spill = None
    if not oom:
        if reserved is None or dedicated is None:
            blocks.append("memoria reservada o dedicada no registrada")
        else:
            spill = max(0.0, reserved - dedicated)
            if reserved > mc["pico_reservado_max_gib"]:
                blocks.append(f"reservada {reserved:.2f} GiB > techo {mc['pico_reservado_max_gib']} GiB")
            if spill > mc["desborde_max_gib"]:
                blocks.append(f"desborde {spill:.2f} GiB > máximo {mc['desborde_max_gib']} GiB")
    shared = bool(m.get("desborde_memoria_compartida")) or bool(spill)
    if not oom:
        if m.get("seleccion_smoke") != s["seleccion"]:
            blocks.append("no usó la selección congelada")
        if m.get("max_input_tokens") != s["tokens_peor_caso"]:
            blocks.append(f"max_input_tokens {m.get('max_input_tokens')} != peor caso {s['tokens_peor_caso']}")

    # estabilidad
    loss = _num(m.get("train_loss_mean"))
    if not oom:
        if loss is None:
            blocks.append("pérdida media no finita o ausente")
        elif not 0 <= loss <= est["perdida_media_max"]:
            blocks.append(f"pérdida media {loss:.4f} fuera de [0, {est['perdida_media_max']}]")

    # rendimiento
    secs = [x for x in (m.get("segundos_por_paso") or []) if _num(x) is not None]
    perf_warn = False
    if not oom:
        if not secs:
            blocks.append("tiempos por paso no registrados")
        else:
            if max(secs) > rend["segundos_por_paso_bloqueo"]:
                blocks.append(f"paso de {max(secs):.0f} s > {rend['segundos_por_paso_bloqueo']} s")
            if max(secs) > rend["segundos_por_paso_advertencia"]:
                perf_warn = True
                warns.append(f"paso de {max(secs):.0f} s > {rend['segundos_por_paso_advertencia']} s")
            if min(secs) > 0 and max(secs) / min(secs) > rend["dispersion_pasos_advertencia"]:
                perf_warn = True
                warns.append(f"dispersión de tiempos {max(secs) / min(secs):.2f} > {rend['dispersion_pasos_advertencia']}")
        if shared:
            perf_warn = True
            warns.append("memoria compartida en uso: pasos más lentos que con VRAM dedicada")

    # RAM (WSL2)
    ram_rec = {k: _num(m.get(k)) for k in ("ram_disponible_inicio_gib", "ram_min_disponible_gib",
                                            "swap_usado_max_gib", "ram_proceso_pico_gib")}
    if not oom:
        if ram_rec["ram_min_disponible_gib"] is None or ram_rec["swap_usado_max_gib"] is None:
            (warns if ram["sin_registro"] == "advertencia" else blocks).append(
                "RAM no registrada en este smoke (anterior a la política v2)")
        else:
            if ram_rec["ram_min_disponible_gib"] < ram["minimo_disponible_durante_gib"]:
                blocks.append(f"RAM disponible mínima {ram_rec['ram_min_disponible_gib']:.2f} GiB < "
                              f"{ram['minimo_disponible_durante_gib']} GiB")
            if ram_rec["swap_usado_max_gib"] > ram["swap_usado_max_gib"]:
                blocks.append(f"swap usada {ram_rec['swap_usado_max_gib']:.2f} GiB > {ram['swap_usado_max_gib']} GiB")
        if (ram_rec["ram_disponible_inicio_gib"] is not None
                and ram_rec["ram_disponible_inicio_gib"] < ram["minimo_disponible_al_inicio_gib"]):
            blocks.append("RAM disponible al inicio por debajo del mínimo")

    estado = "BLOQUEADO" if blocks else ("APTO_CON_ADVERTENCIAS" if warns else "APTO")
    return {"estado": estado, "smoke_completado": completed, "OOM": oom, "memoria_compartida": shared,
            "advertencia_rendimiento": perf_warn, "bloqueos": blocks, "advertencias": warns,
            "peak_vram_gib": _num(m.get("peak_vram_gib")), "peak_vram_reserved_gib": reserved,
            "dedicated_total_gib": dedicated, "desborde_gib": round(spill, 3) if spill is not None else None,
            "train_loss_mean": loss, "segundos_por_paso": secs, "ram": ram_rec,
            "cota_superior_horas_full": (round(rend["pasos_full"] * max(secs) / 3600, 2) if secs else None)}


def run_key(p: Path) -> str:
    return p.stem[:-4] if p.stem.endswith("_OOM") else p.stem


def smoke_files(exp_id: str) -> list[Path]:
    return sorted(METRICS.glob(f"{exp_id}_s*_smoke*.json"))


def evaluate_configs(pol: dict, grid: dict | None = None) -> dict:
    """Aplica la política v2 a todos los smokes de cada configuración de la rejilla."""
    from training.smoke_protocol_v20 import summarize  # política v1, solo como referencia
    grid = grid or yaml.safe_load(GRID.read_text(encoding="utf-8"))
    lim_v1 = grid["presupuesto_memoria"]["limite_pico_reservado_gib"]
    out = {}
    for name, path in grid["configuraciones"].items():
        exp = yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))["experiment"]["id"]
        files = smoke_files(exp)
        recs = {run_key(p): json.loads(p.read_text(encoding="utf-8")) for p in files}
        runs = {k: classify_run(m, pol) for k, m in recs.items()}
        v1 = summarize([{**m, "experiment_id": k} for k, m in recs.items()], lim_v1)
        estados = [r["estado"] for r in runs.values()]
        agg = ("SIN_SMOKE" if not runs else "BLOQUEADO" if "BLOQUEADO" in estados
               else "APTO_CON_ADVERTENCIAS" if "APTO_CON_ADVERTENCIAS" in estados else "APTO")
        out[name] = {"experimento": exp, "ficheros": [str(p.relative_to(ROOT)) for p in files], "estado": agg,
                     "ok": agg in ("APTO", "APTO_CON_ADVERTENCIAS"), "ejecuciones": runs,
                     "referencia_v1": {k: {"ok": v["ok"], "motivos": v["motivos"]} for k, v in v1.items()}}
    return {"limite_v1_gib": lim_v1, "configuraciones": out}


def snapshot_hashes(grid: dict | None = None) -> dict:
    """sha256 de los reportes de smoke y de los ficheros de sus adaptadores (resultados originales)."""
    grid = grid or yaml.safe_load(GRID.read_text(encoding="utf-8"))
    hashes = {}
    for path in grid["configuraciones"].values():
        exp = yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))["experiment"]["id"]
        for p in smoke_files(exp):
            hashes[str(p.relative_to(ROOT))] = sha(p)
        for d in sorted(ADAPTERS.glob(f"{exp}_s*_smoke")):
            for p in sorted(d.rglob("*")):
                if p.is_file():
                    hashes[str(p.relative_to(ROOT))] = sha(p)
    return hashes


def check_snapshot(snapshot: Path = SNAPSHOT) -> dict:
    if not snapshot.exists():
        return {"ok": False, "motivo": "sin instantánea de hashes de los smokes (ejecutar g7_policy_v2.py)"}
    ref = json.loads(snapshot.read_text(encoding="utf-8"))["sha256"]
    cur = snapshot_hashes()
    changed = sorted(p for p in ref if cur.get(p) != ref[p])
    new = sorted(set(cur) - set(ref))
    return {"ok": not changed, "instantanea": snapshot.name, "ficheros": len(ref), "alterados_o_ausentes": changed,
            "nuevos_no_incluidos": new}


def verify(write: bool = True) -> dict:
    pol = load_policy()
    res = evaluate_configs(pol)
    snap_created = False
    if write and not SNAPSHOT.exists():
        OUT.mkdir(parents=True, exist_ok=True)
        with SNAPSHOT.open("x", encoding="utf-8") as fh:
            json.dump({"fecha_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                       "nota": "Resultados originales de los smokes v2.0 (no se reejecutaron).",
                       "sha256": snapshot_hashes()}, fh, ensure_ascii=False, indent=2)
        snap_created = True
    report = {"fecha_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "politica": str(POLICY.relative_to(ROOT)), "politica_sha256": sha(POLICY),
              "reejecucion": False, "instantanea_creada": snap_created, "integridad": check_snapshot(),
              **res}
    if write:
        path = OUT / f"g7_verificacion_v2_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
        with path.open("x", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
        report["_escrito_en"] = str(path.relative_to(ROOT))
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sin-escribir", action="store_true", help="solo imprime; no escribe informe ni instantánea")
    a = ap.parse_args()
    r = verify(write=not a.sin_escribir)
    for name, c in r["configuraciones"].items():
        for k, run in c["ejecuciones"].items():
            print(f"{name:3} {k}: {run['estado']} | completado={run['smoke_completado']} OOM={run['OOM']} "
                  f"compartida={run['memoria_compartida']} adv_rendimiento={run['advertencia_rendimiento']} | "
                  f"reservada={run['peak_vram_reserved_gib']} desborde={run['desborde_gib']} | "
                  f"v1(7.2)={'PASA' if c['referencia_v1'][k]['ok'] else 'FALLA'}")
    print("integridad:", json.dumps(r["integridad"], ensure_ascii=False))
    if "_escrito_en" in r:
        print("informe ->", r["_escrito_en"])


if __name__ == "__main__":
    main()
