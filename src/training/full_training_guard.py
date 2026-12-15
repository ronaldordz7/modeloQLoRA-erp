#!/usr/bin/env python3
"""Protección obligatoria del entrenamiento completo (--mode full) de la rejilla v2.0.

Se ejecuta SIEMPRE dentro de train_qlora_xiyansql_v2.train() antes de importar torch, cargar pesos o tocar la GPU.
No tiene ningún mecanismo de desactivación: no lee variables de entorno, no acepta flags ni parámetros de omisión y
no confía en informes gate_*.json escritos antes (que se pueden editar a mano). En su lugar:

  1. La configuración pedida debe ser una de las cuatro de la rejilla congelada y la semilla una de sus semillas.
  2. Evalúa G1–G7 EN VIVO con training_gate_v20.evaluate(), que relee el ledger y el manifiesto del DEV (G1), la
     auditoría de splits (G2), los reconocimientos firmados (G3), los hashes de datos y adaptadores (G4), el lock de
     configuraciones (G5), el plan de evaluación (G6) y los smokes con su instantánea de hashes (G7).
  3. G3 se apoya en el último informe de paridad: se recalcula la paridad ahora y se exige que coincida estado por
     estado; un informe desactualizado o editado a mano bloquea.
  4. Cualquier criterio que no pase bloquea y se muestra con su motivo.

Devuelve un registro (criterios y huella sha256 de los ficheros de los que depende la decisión) que el entrenador
guarda en las métricas del entrenamiento completo.
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))


class FullTrainingRefused(SystemExit):
    """Entrenamiento completo rechazado por la compuerta (código de salida distinto de 0)."""

    def __init__(self, motivos: list[str]):
        self.motivos = motivos
        super().__init__("ENTRENAMIENTO COMPLETO RECHAZADO por la compuerta G1–G7:\n  - " + "\n  - ".join(motivos)
                         + "\n(--mode smoke y --mode plan siguen disponibles como pruebas técnicas)")


def _sha(p: Path) -> str | None:
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None


_RESUMEN = {  # campos que explican el fallo de cada criterio
    "G1_dev_certificado_congelado": ("existe", "ledger_cadena_valida", "estados", "congelados"),
    "G2_independencia": ("coincidencias_auditoria", "train_de_la_rejilla_auditado", "sql_dev_en_train_exacto"),
    "G3_paridad_contrato": ("informe", "estados"),
    "G4_integridad_historicos": (),
    "G5_configs_semillas_fijadas": ("rejilla", "lock", "distintos_del_lock"),
    "G6_plan_evaluacion": ("faltan", "cableado_a_validacion_7"),
    "G7_memoria_oom": ("seleccion_congelada",),
}


def describe(name: str, crit: dict) -> str:
    parts = [f"{k}={json.dumps(crit[k], ensure_ascii=False)}" for k in _RESUMEN.get(name, ()) if k in crit]
    if name == "G3_paridad_contrato" and "sin_reconocer" in crit:
        parts.append(f"sin_reconocer={len(crit['sin_reconocer'])}")
    if name == "G7_memoria_oom":
        parts.append("configuraciones=" + json.dumps({k: c["estado"] for k, c in crit.get("configuraciones", {}).items()},
                                                     ensure_ascii=False))
        integ = crit.get("integridad_smokes_originales", {})
        if not integ.get("ok", True):
            parts.append(f"integridad={json.dumps(integ, ensure_ascii=False)}")
    if "motivo" in crit:
        parts.append(f"motivo={crit['motivo']}")
    return f"{name} FALLA" + (f": {'; '.join(parts)}" if parts else "")


def parity_matches_report(report_rel: str | None) -> tuple[bool, str]:
    """Recalcula la paridad y la compara con el informe que usa G3."""
    from evaluation import contract_parity
    if not report_rel:
        return False, "no hay informe de paridad"
    report = json.loads((ROOT / report_rel).read_text(encoding="utf-8"))
    live = contract_parity.run()
    a = {k: v["estado"] for k, v in report.items()}
    b = {k: v["estado"] for k, v in live.items()}
    if a != b:
        diff = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
        return False, f"el informe de paridad {report_rel} no coincide con el recálculo actual en {len(diff)} claves"
    return True, "coincide con el recálculo"


def fingerprint(gate_mod, result: dict) -> dict:
    files = [gate_mod.GRID, gate_mod.EVAL_PLAN, str(gate_mod.ACKS.relative_to(ROOT)),
             "configs/g7_memory_policy_v2.yaml", "configs/business_approvals_v2.0.json",
             "audits/training_v20/g7_smoke_snapshot_v1.json", str(gate_mod.BASELINE.relative_to(ROOT)),
             "data/candidates/dev_v2_pilot/certification_ledger.jsonl",
             "data/candidates/dev_v2_pilot/frozen_piloto_manifest.json"]
    lock = gate_mod.current_lock()
    if lock:
        files.append(str(lock.relative_to(ROOT)))
    rep = result["criterios"].get("G3_paridad_contrato", {}).get("informe")
    if rep:
        files.append(rep)
    return {f: _sha(ROOT / f) for f in files}


def check(config_path: str, seed: int) -> dict:
    """Lanza FullTrainingRefused si el entrenamiento completo no está autorizado AHORA."""
    from training import training_gate_v20 as gate
    motivos = []
    grid = yaml.safe_load((ROOT / gate.GRID).read_text(encoding="utf-8"))
    try:
        rel = str((ROOT / config_path).resolve().relative_to(ROOT.resolve())).replace("\\", "/")
    except ValueError:
        rel = None
    if rel not in set(grid["configuraciones"].values()):
        motivos.append(f"configuración {config_path} fuera de la rejilla congelada {sorted(grid['configuraciones'])}")
    if seed not in grid["semillas"]:
        motivos.append(f"semilla {seed} fuera de las semillas fijadas {grid['semillas']}")

    result = gate.evaluate()  # en vivo; nunca se lee un gate_*.json anterior
    for name, crit in result["criterios"].items():
        if not crit.get("ok"):
            motivos.append(describe(name, crit))
    g3 = result["criterios"].get("G3_paridad_contrato", {})
    if g3.get("ok"):
        same, why = parity_matches_report(g3.get("informe"))
        if not same:
            motivos.append(f"G3_paridad_contrato FALLA: {why}")
    if not result.get("autorizado") and not motivos:
        motivos.append("la compuerta no autoriza el entrenamiento")
    if motivos:
        raise FullTrainingRefused(motivos)
    return {"autorizado": True, "evaluada_en_vivo_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "fecha_evaluacion_compuerta": result.get("fecha_utc"),
            "criterios": {k: bool(v.get("ok")) for k, v in result["criterios"].items()},
            "configuracion": rel, "semilla": seed, "huella_sha256": fingerprint(gate, result)}
