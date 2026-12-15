#!/usr/bin/env python3
"""Flujo de certificación del benchmark dev_v2 (máquina de estados con ledger encadenado por hashes).

CANDIDATO → VALIDACION_AUTOMATICA → REVISION_CIEGA → ADJUDICACION → GOLD_APROBADO → CONGELADO

  ./venvQLoRA/bin/python src/benchmarks/certification.py --step status      # avanza lo que las evidencias permiten
  ./venvQLoRA/bin/python src/benchmarks/certification.py --step freeze --batch piloto

Ninguna transición se apoya en la palabra del autor: cada puerta lee evidencias en disco. Las aprobaciones de negocio
solo se leen de configs/business_approvals_v2.0.json; las revisiones solo de revisiones importadas.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

STATES = ["CANDIDATO", "VALIDACION_AUTOMATICA", "REVISION_CIEGA", "ADJUDICACION", "GOLD_APROBADO", "CONGELADO"]
PILOT = ROOT / "data/candidates/dev_v2_pilot"
LEDGER = PILOT / "certification_ledger.jsonl"
REVIEWS = PILOT / "reviews"
ADJUD = PILOT / "adjudications.jsonl"
APPROVALS = ROOT / "configs/business_approvals_v2.0.json"
S56 = ROOT / "audits/v2.0_phase5/pilot_validator_s56_v1_run2.json"
HINTS = ROOT / "audits/v2.0_phase5/sql_hints_audit.json"
LEAK = ROOT / "audits/v2.0_phase6/split_audit.json"


# --------------------------------------------------------------------------- ledger

def _h(entry: dict) -> str:
    return hashlib.sha256(json.dumps(entry, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def read_ledger(path: Path = LEDGER) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def verify_chain(entries: list[dict]) -> bool:
    prev = "GENESIS"
    for e in entries:
        body = {k: v for k, v in e.items() if k != "hash"}
        if e.get("prev_hash") != prev or _h(body) != e.get("hash"):
            return False
        prev = e["hash"]
    return True


def append(entry: dict, path: Path = LEDGER) -> dict:
    entries = read_ledger(path)
    if not verify_chain(entries):
        raise RuntimeError("Ledger corrupto: no se añade nada")
    body = {**entry, "ts": entry.get("ts") or datetime.now(timezone.utc).isoformat(),
            "prev_hash": entries[-1]["hash"] if entries else "GENESIS"}
    body["hash"] = _h(body)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(body, ensure_ascii=False) + "\n")
    return body


def current_state(entries: list[dict], case_id: str) -> str:
    st = "CANDIDATO"
    for e in entries:
        if e.get("caso") == case_id and e.get("evento") == "TRANSICION":
            st = e["a"]
    return st


# --------------------------------------------------------------------------- puertas (funciones puras)

def required_policies(req: dict, sql: str) -> list[str]:
    out = ["BENCH-S5-S6"]
    if req.get("limit") is not None:
        out.append("P-ORD-2b")
    if req.get("comparison"):
        out.append("P-COMP")
    if "COALESCE" in sql.upper():
        out.append("P-NULL")
    if set(req.get("dimensions") or []) & {"customer", "supplier", "sales_invoice", "purchase_invoice", "journal_entry"}:
        out.append("P-DIM")
    return out


def gate_auto(case_id: str, ev: dict) -> list[str]:
    errs = []
    s = ev["s56"].get(case_id) or {}
    if not s.get("acepta_s56"):
        errs.append("validador S5/S6 no acepta")
    if (s.get("reglas") or {}).get("R2") is not True:
        errs.append("aserciones independientes no correctas")
    if ev["hints"].get(case_id) != "ACEPTABLE":
        errs.append("pistas SQL")
    if not ev["leak_ok"]:
        errs.append("fuga detectada frente a TRAIN/diagnóstico")
    return errs


def gate_review(case_id: str, reviews: list[dict], author: str) -> list[str]:
    ok = [r for r in reviews if r.get("caso") == case_id and r.get("revisor_humano_independiente")
          and r.get("revisor") and r.get("revisor") != author]
    return [] if ok else ["sin revisión ciega de un humano independiente importada"]


def gate_adjudication(case_id: str, reviews: list[dict], adjudications: list[dict], author: str) -> list[str]:
    rel = [r for r in reviews if r.get("caso") == case_id and r.get("revisor_humano_independiente")]
    discrepancies = {d for r in rel for d in r.get("discrepancias", [])}
    resolved = {a["discrepancia"] for a in adjudications if a.get("caso") == case_id and a.get("adjudicador")
                and a.get("adjudicador") != author and a.get("resolucion")}
    pending = discrepancies - resolved
    return [f"discrepancias sin resolver: {sorted(pending)}"] if pending else []


def gate_gold(case_id: str, req: dict, sql: str, approved: set) -> list[str]:
    missing = [p for p in required_policies(req, sql) if p not in approved]
    return [f"contrato depende de políticas no aprobadas: {missing}"] if missing else []


def advance(case_id: str, ctx: dict, entries: list[dict], write=True) -> tuple[str, list[str]]:
    st = current_state(entries, case_id)
    gates = {"CANDIDATO": lambda: gate_auto(case_id, ctx["ev"]),
             "VALIDACION_AUTOMATICA": lambda: gate_review(case_id, ctx["reviews"], ctx["author"]),
             "REVISION_CIEGA": lambda: gate_adjudication(case_id, ctx["reviews"], ctx["adjudications"], ctx["author"]),
             "ADJUDICACION": lambda: gate_gold(case_id, ctx["req"][case_id], ctx["sql"][case_id], ctx["approved"])}
    while st in gates:
        errs = gates[st]()
        if errs:
            return st, errs
        nxt = STATES[STATES.index(st) + 1]
        if write:
            entries.append(append({"evento": "TRANSICION", "caso": case_id, "de": st, "a": nxt,
                                   "evidencia": ctx["evidence_hashes"]}))
        st = nxt
    return st, []


# --------------------------------------------------------------------------- contexto desde disco

def load_context():
    from benchmarks.dev_v2_pilot.cases_phase5 import AUTHOR, CASES
    s56 = json.loads(S56.read_text(encoding="utf-8"))["casos"]
    hints = {c["id"]: c["veredicto"] for c in json.loads(HINTS.read_text(encoding="utf-8"))["piloto_dev_v2"]["casos"]}
    leak = json.loads(LEAK.read_text(encoding="utf-8"))
    reviews = []
    if REVIEWS.exists():
        for p in sorted(REVIEWS.glob("*.json")):
            reviews.extend(json.loads(p.read_text(encoding="utf-8")).get("resultados", []))
    adj = [json.loads(l) for l in ADJUD.read_text(encoding="utf-8").splitlines()] if ADJUD.exists() else []
    approved = {a["politica"] for a in json.loads(APPROVALS.read_text(encoding="utf-8"))["aprobaciones"]
                if a.get("aprobado_por") and a.get("fecha")}
    ev_hashes = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in (S56, HINTS, LEAK, APPROVALS)}
    return {"author": AUTHOR, "ev": {"s56": s56, "hints": hints, "leak_ok": leak["veredicto"].startswith("DEV separado")},
            "reviews": reviews, "adjudications": adj, "approved": approved,
            "req": {c["id"]: c["request"] for c in CASES}, "sql": {c["id"]: c["sql"] for c in CASES},
            "evidence_hashes": ev_hashes, "ids": [c["id"] for c in CASES]}


def status():
    ctx = load_context()
    entries = read_ledger()
    if not verify_chain(entries):
        raise SystemExit("Ledger corrupto")
    out = {}
    for cid in ctx["ids"]:
        st, why = advance(cid, ctx, entries)
        out[cid] = {"estado": st, "bloqueado_por": why}
        print(cid, st, "|", "; ".join(why))
    return out


def freeze(batch: str):
    ctx = load_context()
    entries = read_ledger()
    states = {cid: current_state(entries, cid) for cid in ctx["ids"]}
    not_ready = {k: v for k, v in states.items() if v != "GOLD_APROBADO"}
    if not_ready:
        raise SystemExit(f"No se congela '{batch}': {len(not_ready)} casos no están en GOLD_APROBADO")
    man = {"lote": batch, "casos": {cid: hashlib.sha256((ctx["sql"][cid] + json.dumps(ctx["req"][cid], sort_keys=True))
                                                          .encode()).hexdigest() for cid in ctx["ids"]},
           "ledger_head": entries[-1]["hash"]}
    p = PILOT / f"frozen_{batch}_manifest.json"
    with p.open("x", encoding="utf-8") as fh:
        json.dump(man, fh, indent=2)
    for cid in ctx["ids"]:
        append({"evento": "TRANSICION", "caso": cid, "de": "GOLD_APROBADO", "a": "CONGELADO", "manifest": str(p)})


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--step", choices=("status", "freeze"), required=True)
    p.add_argument("--batch", default="piloto")
    a = p.parse_args()
    status() if a.step == "status" else freeze(a.batch)


if __name__ == "__main__":
    main()
