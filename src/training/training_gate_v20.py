#!/usr/bin/env python3
"""Compuerta de autorización de entrenamiento v2.0 (A0/A1/A2/B). No entrena, no usa GPU, no abre el test congelado.

  ./venvQLoRA/bin/python src/training/training_gate_v20.py            # evalúa y escribe audits/training_v20/gate_<ts>.json
  ./venvQLoRA/bin/python src/training/training_gate_v20.py --lock     # fija hashes de configs/semillas (no sobrescribe)
  ./venvQLoRA/bin/python src/training/training_gate_v20.py --baseline # línea base de integridad (no sobrescribe)

Criterios (todos deben PASAR para autorizar):
  G1 DEV certificado y congelado (manifiesto + ledger con cadena válida + casos CONGELADO).
  G2 Independencia DEV↔TRAIN (auditoría de splits sin fugas) y DEV ausente del dataset de entrenamiento.
  G3 Paridad del contrato: sin FALLA; cada NO_VERIFICADO/FALLA requiere un reconocimiento firmado por una persona.
  G4 Integridad de datos y adaptadores históricos (manifiestos de fase + línea base).
  G5 Configuraciones y semillas fijadas (rejilla coherente + hashes iguales al lock).
  G6 Plan de evaluación (EX, EM, P/R/F1) con implementación existente; TS/VES posteriores y no oficiales.
  G7 Presupuesto de memoria, política v2 (configs/g7_memory_policy_v2.yaml): smoke de cada configuración completado,
     sin OOM, memoria compartida permitida bajo los techos, estable y con RAM suficiente; resultados originales
     sin alterar. El límite v1 de 7,2 GiB se publica como referencia y no decide.
  Superar G7 no autoriza nada por sí solo: «autorizado» exige G1–G7.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

FORBIDDEN = ("test_7_frozen", "legacy_test_7_frozen", "test_xiyansql")
GRID = "configs/qlora_v20_grid.yaml"
EVAL_PLAN = "configs/evaluation_plan_v20.yaml"
ACKS = ROOT / "configs/training_gate_v20_acknowledgements.yaml"
OUT = ROOT / "audits/training_v20"
NO_ACK_NEEDED = {"PASA", "DIFERENCIA_DELIBERADA", "PARAMETRIZACION_DE_VALORES"}


def current_lock() -> Path | None:
    """Último lock versionado (config_lock_vN.json). Los anteriores se conservan como historial."""
    locks = sorted(OUT.glob("config_lock_v*.json"), key=lambda p: int(re.search(r"_v(\d+)", p.name).group(1)))
    return locks[-1] if locks else None


def next_lock() -> Path:
    cur = current_lock()
    n = int(re.search(r"_v(\d+)", cur.name).group(1)) + 1 if cur else 1
    return OUT / f"config_lock_v{n}.json"
BASELINE = OUT / "integrity_baseline_v1.json"
MANIFESTS = ["audits/v2.0_phase6/manifest_phase6.json", "audits/v2.0_phase5/manifest_phase5.json",
             "audits/v2.0_phase4/manifest_pilot_and_reports.json", "data/candidates/v2.0_phase4/manifest_phase4.json",
             "data/candidates/v2.0_phase3/manifest_phase3.json", "data/candidates/v2.0_reviewed_proposal/manifest.json"]


def forbidden(path: str) -> bool:
    return any(t in path for t in FORBIDDEN)


def sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def historical_files() -> list[Path]:
    """Datos procesados/crudos y adaptadores históricos. Las rutas del test se excluyen ANTES de leerlas."""
    pats = ["data/processed/**/*.jsonl", "data/raw/**/*.jsonl", "data/raw/**/*.json",
            "outputs/adapters/*/adapter_model.safetensors", "outputs/adapters/*/adapter_config.json",
            "outputs/adapters/*/epoch_*/adapter_model.safetensors", "outputs/metrics/*.json"]
    files = {p for pat in pats for p in ROOT.glob(pat) if p.is_file()}
    return sorted(p for p in files if not forbidden(str(p.relative_to(ROOT))) and "v20_" not in p.name)


def config_files() -> dict:
    grid = yaml.safe_load((ROOT / GRID).read_text(encoding="utf-8"))
    return {"grid": grid, "paths": [GRID, EVAL_PLAN] + list(grid["configuraciones"].values())}


# --------------------------------------------------------------------------- criterios

def g1_dev_frozen(plan: dict) -> dict:
    from benchmarks.certification import read_ledger, verify_chain, current_state
    man = ROOT / plan["benchmark"]["manifiesto_congelado"]
    entries = read_ledger()
    chain = verify_chain(entries)
    ids = sorted({e["caso"] for e in entries if e.get("caso")})
    states = {c: current_state(entries, c) for c in ids}
    frozen = [c for c, s in states.items() if s == "CONGELADO"]
    ok = man.exists() and chain and len(frozen) >= plan["benchmark"]["minimo_casos_congelados"]
    if man.exists():
        m = json.loads(man.read_text(encoding="utf-8"))
        ok = ok and set(m.get("casos", {})) <= set(frozen)
    hist = {}
    for s in states.values():
        hist[s] = hist.get(s, 0) + 1
    return {"ok": ok, "manifiesto": str(man.relative_to(ROOT)), "existe": man.exists(), "ledger_cadena_valida": chain,
            "estados": hist, "congelados": len(frozen)}


def g2_independence(plan: dict) -> dict:
    """Auditoría de fase 6 (6 niveles) sin coincidencias, que cubra el TRAIN de la rejilla y el mismo nº de casos DEV
    que el manifiesto congelado; además se recomprueba la coincidencia exacta de SQL DEV↔TRAIN."""
    audit = json.loads((ROOT / "audits/v2.0_phase6/split_audit.json").read_text(encoding="utf-8"))
    hits = {f"{par}.{nivel}": len(v) for par, niveles in audit["auditoria_separacion"].items()
            for nivel, v in niveles.items() if v}
    grid = yaml.safe_load((ROOT / GRID).read_text(encoding="utf-8"))
    trains = {yaml.safe_load((ROOT / p).read_text(encoding="utf-8"))["paths"]["train"]
              for p in grid["configuraciones"].values()}
    covered = trains <= set(audit["procedencia"]["TRAIN_archivos"])
    dev_sql = {json.loads(l)["sql"].strip() for l in
               (ROOT / "data/candidates/dev_v2_pilot/pilot_20.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()}
    train_sql = {json.loads(l)["messages"][1]["content"].strip() for t in trains for l in
                 (ROOT / t).read_text(encoding="utf-8").splitlines() if l.strip()}
    overlap = len(dev_sql & train_sql)
    man = ROOT / plan["benchmark"]["manifiesto_congelado"]
    n_frozen = len(json.loads(man.read_text(encoding="utf-8")).get("casos", {})) if man.exists() else None
    same_dev = n_frozen is None or n_frozen <= audit["conjuntos"]["DEV"]["registros"]
    return {"ok": not hits and covered and overlap == 0 and same_dev, "coincidencias_auditoria": hits,
            "train_de_la_rejilla_auditado": covered, "sql_dev_en_train_exacto": overlap,
            "dev_auditado": audit["conjuntos"]["DEV"]["registros"],
            "nota": "Si el DEV congelado crece más allá de lo auditado, hay que repetir la auditoría de fase 6."}


def g3_parity() -> dict:
    reports = sorted((ROOT / "audits/contract_parity").glob("parity_*.json"))
    if not reports:
        return {"ok": False, "motivo": "no hay informe de paridad"}
    res = json.loads(reports[-1].read_text(encoding="utf-8"))
    acks = (yaml.safe_load(ACKS.read_text(encoding="utf-8")) or {}).get("reconocimientos", []) if ACKS.exists() else []
    acked = {a["clave"] for a in acks if a.get("firmado_por") and a.get("fecha") and a.get("justificacion")}
    pending = sorted(k for k, v in res.items() if v["estado"] not in NO_ACK_NEEDED and k not in acked)
    by_state = {}
    for v in res.values():
        by_state[v["estado"]] = by_state.get(v["estado"], 0) + 1
    return {"ok": not pending, "informe": str(reports[-1].relative_to(ROOT)), "sin_reconocer": pending,
            "reconocidos": sorted(acked), "estados": by_state}


def g4_integrity() -> dict:
    bad = []
    for m in MANIFESTS:
        d = json.loads((ROOT / m).read_text(encoding="utf-8"))
        for key in ("sha256", "entradas_sha256"):
            for path, h in (d.get(key) or {}).items():
                if forbidden(path):
                    continue
                p = ROOT / path
                if not p.exists() or sha(p) != h:
                    bad.append(path)
    base = {}
    if BASELINE.exists():
        base = json.loads(BASELINE.read_text(encoding="utf-8"))["sha256"]
        for path, h in base.items():
            p = ROOT / path
            if not p.exists() or sha(p) != h:
                bad.append(path)
    return {"ok": not bad and BASELINE.exists(), "alterados": bad, "linea_base": BASELINE.exists(),
            "ficheros_linea_base": len(base),
            "nota": "La línea base solo detecta cambios posteriores a su creación; antes, la integridad se apoya en "
                    "los manifiestos de fase."}


def g5_configs() -> dict:
    from training.check_experiment_grid import check
    grid = check()
    cf = config_files()
    lp = current_lock()
    lock = json.loads(lp.read_text(encoding="utf-8")) if lp else None
    mism = [p for p in cf["paths"] if lock and lock["sha256"].get(p) != sha(ROOT / p)]
    seeds_ok = lock is not None and lock.get("semillas") == cf["grid"]["semillas"]
    return {"ok": grid["estado"] == "PASA" and lock is not None and not mism and seeds_ok,
            "rejilla": grid["estado"], "lock": lp.name if lp else None, "distintos_del_lock": mism,
            "semillas": cf["grid"]["semillas"]}


HISTORICAL_7_SCRIPTS = {"scripts/evaluar_metricas_sql_v1.py", "src/evaluation/evaluate_sql_components_v1.py"}


def g6_eval_plan(plan: dict) -> dict:
    need = plan["implementacion_requerida"]
    missing = [f"{k}: {v}" for k, v in need.items() if not (ROOT / v).exists()]
    bound_to_7 = sorted(set(need.values()) & HISTORICAL_7_SCRIPTS)
    tsves = plan["reporte"]["no_oficiales_posteriores"] == ["TS", "VES"]
    impl_tsves = None
    if not missing:
        from evaluation.evaluate_dev_v2 import TS_VES
        impl_tsves = TS_VES == {"TS": "NO IMPLEMENTADO", "VES": "NO IMPLEMENTADO"}
    return {"ok": not missing and not bound_to_7 and tsves and bool(impl_tsves), "faltan": missing,
            "cableado_a_validacion_7": bound_to_7, "ts_ves_posteriores_no_oficiales": tsves,
            "evaluador_declara_ts_ves_no_implementado": impl_tsves,
            "nota": "G6 comprueba que la implementación existe; su uso real exige el DEV congelado (G1)."}


def g7_memory() -> dict:
    """G7 con la política v2 (memoria compartida autorizada con techos y controles). La v1 (7,2 GiB) se informa
    como referencia histórica y no decide."""
    from training.g7_policy_v2 import POLICY, check_snapshot, evaluate_configs, load_policy
    from training.smoke_protocol_v20 import SELECTION
    pol = load_policy()
    res = evaluate_configs(pol)
    integ = check_snapshot()
    hist = {}
    for p in sorted((ROOT / "outputs/metrics").glob("xiyansql_v1*_full.json")):
        v = json.loads(p.read_text(encoding="utf-8")).get("peak_vram_gib")
        if v is not None:
            hist[p.stem] = round(v, 2)
    configs = res["configuraciones"]
    ok = SELECTION.exists() and integ["ok"] and all(c["ok"] for c in configs.values())
    return {"ok": ok, "politica": {"version": pol["version"], "fichero": str(POLICY.relative_to(ROOT)),
                                   "sha256": sha(POLICY), "autorizacion": pol["autorizacion"]},
            "referencia_v1": {"limite_reservado_gib": res["limite_v1_gib"],
                              "pasaria": all(r["ok"] for c in configs.values() for r in c["referencia_v1"].values())
                              if configs else False},
            "seleccion_congelada": SELECTION.exists(), "integridad_smokes_originales": integ,
            "configuraciones": {k: {"estado": c["estado"], "ok": c["ok"], "ejecuciones": c["ejecuciones"]}
                                for k, c in configs.items()},
            "historico_max_memory_allocated_gib": hist,
            "nota": "G7 solo certifica el presupuesto de memoria. No autoriza por sí solo el entrenamiento completo."}


def evaluate() -> dict:
    plan = yaml.safe_load((ROOT / EVAL_PLAN).read_text(encoding="utf-8"))
    checks = {"G1_dev_certificado_congelado": g1_dev_frozen(plan), "G2_independencia": g2_independence(plan),
              "G3_paridad_contrato": g3_parity(), "G4_integridad_historicos": g4_integrity(),
              "G5_configs_semillas_fijadas": g5_configs(), "G6_plan_evaluacion": g6_eval_plan(plan),
              "G7_memoria_oom": g7_memory()}
    return {"fecha_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "autorizado": all(c["ok"] for c in checks.values()), "criterios": checks}


def write_once(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lock", action="store_true")
    ap.add_argument("--baseline", action="store_true")
    a = ap.parse_args()
    if a.lock:
        cf = config_files()
        prev = current_lock()
        target = next_lock()
        write_once(target, {"semillas": cf["grid"]["semillas"], "sha256": {p: sha(ROOT / p) for p in cf["paths"]},
                            "sustituye_a": prev.name if prev else None,
                            "fecha_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        print("lock ->", target.relative_to(ROOT))
        return
    if a.baseline:
        files = historical_files()
        write_once(BASELINE, {"fecha_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                              "excluidos": "rutas del test congelado (no leídas)",
                              "sha256": {str(p.relative_to(ROOT)): sha(p) for p in files}})
        print(f"línea base ({len(files)} ficheros) ->", BASELINE.relative_to(ROOT))
        return
    res = evaluate()
    out = OUT / f"gate_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    write_once(out, res)
    for k, v in res["criterios"].items():
        print(f"{k:32} {'PASA' if v['ok'] else 'FALLA'}  " +
              json.dumps({x: y for x, y in v.items() if x not in ('ok', 'nota')}, ensure_ascii=False)[:230])
    print("ENTRENAMIENTO AUTORIZADO" if res["autorizado"] else "ENTRENAMIENTO NO AUTORIZADO", "->", out.relative_to(ROOT))
    sys.exit(0 if res["autorizado"] else 2)


if __name__ == "__main__":
    main()
