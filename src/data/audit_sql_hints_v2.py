#!/usr/bin/env python3
"""Auditoría de pistas SQL artificiales en evidencias y solicitudes (insensible a mayúsculas).

Clasificación por mención:
  PISTA_ESTRUCTURAL        instrucción o término que revela la forma SQL esperada (use a CTE, group by, join...).
  PISTA_CON_JUSTIFICACION  término estructural acompañado de una necesidad funcional en la misma frase
                           (p. ej. evitar multiplicación de filas): requiere revisión humana, no rechazo automático.
  MENCION_FUNCIONAL        necesidad funcional expresada sin vocabulario SQL (agregar por separado, contar una vez).
  MENCION_SEMANTICA        semántica de datos/negocio (NULL no es cero, devolver 0, desempate por identificador).
Las referencias tabla.columna se ignoran: son mapeo de esquema, no forma SQL.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

STRUCTURAL = [
    ("cte", r"\b(ctes?|common table expressions?|with[- ]clauses?)\b"),
    ("subconsulta", r"\b(sub-?quer(y|ies)|subconsultas?|nested select)\b"),
    ("join", r"\b((left|right|inner|outer|cross|full|self)[- ])?joins?\b"),
    ("group_by", r"\bgroup(ed)?\s+by\b"),
    ("order_by", r"\border(ed)?\s+by\b"),
    ("having", r"\bhaving\b"),
    ("coalesce", r"\b(coalesce|nullif|ifnull)\b"),
    ("exists", r"\bnot\s+exists\b|\bexists\s*\("),
    ("union", r"\bunion(\s+all)?\b"),
    ("window", r"\b(window functions?|partition\s+by|row_number|over\s*\()"),
    ("select_kw", r"\bselect\b|\bdistinct\s+on\b|\bcount\s*\(\s*distinct\b"),
    ("instruccion", r"\buse\s+(an?\s+)?(cte|join|subquery|union|window|case\s+when|left\s+join|self[- ]join)\b"),
]
FUNCTIONAL = [r"\bavoid (any )?(row |cartesian )?multiplication\b", r"\b(aggregated?|computed|summed) "
              r"(independently|separately)\b", r"\b(counts?|listed|reported) once\b", r"\bbefore grouping\b",
              r"\bown date column\b"]
SEMANTIC = [r"\bnull\b", r"\b(return|returns|report|reports)\s+(0|zero)\b", r"\bnot (be )?(treated|interpreted|labell?ed) "
            r"as zero\b", r"\bties?\b.*\bbroken\b", r"\bregardless\b", r"\bzero or below\b"]


def _strip_schema_refs(text: str) -> str:
    return re.sub(r"\b[a-z_]+\.[a-z_]+\b", " ", text)


def scan(text: str) -> list[dict]:
    hits = []
    clean = _strip_schema_refs(text or "")
    for sent in re.split(r"(?<=[.;])\s+", clean):
        func = any(re.search(p, sent, re.I) for p in FUNCTIONAL)
        found = False
        for name, pat in STRUCTURAL:
            for m in re.finditer(pat, sent, re.I):
                found = True
                hits.append({"categoria": "PISTA_CON_JUSTIFICACION" if func else "PISTA_ESTRUCTURAL",
                             "termino": name, "fragmento": m.group(0)})
        if func and not found:
            hits.append({"categoria": "MENCION_FUNCIONAL", "termino": "funcional",
                         "fragmento": next(re.search(p, sent, re.I).group(0) for p in FUNCTIONAL
                                           if re.search(p, sent, re.I))})
        for p in SEMANTIC:
            m = re.search(p, sent, re.I)
            if m:
                hits.append({"categoria": "MENCION_SEMANTICA", "termino": "semantica", "fragmento": m.group(0)})
    return hits


def scan_request(req: dict) -> list[dict]:
    vals = []

    def walk(x):
        if isinstance(x, dict):
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str):
            vals.append(x.replace("_", " "))
    walk(req)
    return [h for v in vals for h in scan(v) if h["categoria"].startswith("PISTA")]


def verdict(hits) -> str:
    cats = {h["categoria"] for h in hits}
    if "PISTA_ESTRUCTURAL" in cats:
        return "RECHAZAR_O_REESCRIBIR"
    if "PISTA_CON_JUSTIFICACION" in cats:
        return "REVISION_HUMANA"
    return "ACEPTABLE"


def main():
    sys.path.insert(0, str(ROOT / "src"))
    from data.audit_contract_sql_consistency import parse_prompt
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, default=ROOT / "audits/v2.0_phase5/sql_hints_audit.json")
    a = p.parse_args()
    if a.out.exists():
        raise SystemExit("Reporte existente")
    sets = {"piloto_dev_v2": [(r["id"], r["evidence"], r["request"]) for r in map(json.loads, (
        ROOT / "data/candidates/dev_v2_pilot/pilot_20.jsonl").read_text(encoding="utf-8").splitlines())],
            "propuestas_20_(control_positivo)": [], "gold_100_(calibracion)": []}
    for r in map(json.loads, (ROOT / "data/candidates/v2.0_structural_review/proposed_20.jsonl").read_text(
            encoding="utf-8").splitlines()):
        q, ev, *_ = parse_prompt(r["messages"][0]["content"])
        sets["propuestas_20_(control_positivo)"].append((r["id"], ev, q))
    for r in map(json.loads, (ROOT / "data/raw/xiyansql_v1.6.3/splits/train_100.jsonl").read_text(
            encoding="utf-8").splitlines()):
        sets["gold_100_(calibracion)"].append((r["id"], r["evidence"], r["request"]))
    rep = {}
    for name, rows in sets.items():
        cases = []
        for i, ev, q in rows:
            h = scan(ev) + scan_request(q)
            cases.append({"id": i, "veredicto": verdict(h), "menciones": h})
        rep[name] = {"veredictos": dict(Counter(c["veredicto"] for c in cases)),
                     "terminos_estructurales": dict(Counter(m["termino"] for c in cases for m in c["menciones"]
                                                            if m["categoria"].startswith("PISTA"))),
                     "casos": cases}
        print(name, rep[name]["veredictos"], rep[name]["terminos_estructurales"])
    a.out.parent.mkdir(parents=True, exist_ok=True)
    with a.out.open("x", encoding="utf-8") as fh:
        json.dump(rep, fh, ensure_ascii=False, indent=2)
    for c in rep["piloto_dev_v2"]["casos"]:
        if c["menciones"]:
            print(" ", c["id"], c["veredicto"], [(m["categoria"], m["fragmento"]) for m in c["menciones"]])


if __name__ == "__main__":
    main()
