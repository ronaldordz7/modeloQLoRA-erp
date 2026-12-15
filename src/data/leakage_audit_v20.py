#!/usr/bin/env python3
"""Auditoría de fugas e independencia: entrenamiento histórico (H), candidatos v2.0 (C), piloto dev_v2 (P)
y validación histórica (V, solo firmas).

Niveles: SQL exacto, SQL normalizado (AST), esqueleto (literales/alias), firma de solicitud
(subject, intent, métricas, condiciones), firma de plantilla (sin subject: intent, métricas, dimensiones,
condiciones, concepto/grano temporal, campos de filtro) y patrón estructural (tablas/columnas enmascaradas;
informativo).

Procedencia de V: data/raw/xiyansql_v1.6.3/splits/validation_7_frozen.jsonl se lee en memoria solo para calcular
hashes de firmas; el reporte no contiene contenido de la validación. El test congelado no se abre nunca.
"""
from __future__ import annotations

import glob
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import sqlglot  # noqa: E402
from sqlglot import exp  # noqa: E402

from data.audit_contract_sql_consistency import parse_prompt  # noqa: E402
from data.audit_structural_proposals_v20 import skeleton  # noqa: E402

FORBIDDEN = ("test_7_frozen", "legacy_test_7_frozen", "test_xiyansql")
OUT = ROOT / "audits/v2.0_phase4/leakage_audit.json"


def _h(x) -> str:
    return hashlib.sha256(json.dumps(x, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _read(path: Path) -> list:
    if any(t in path.name for t in FORBIDDEN):
        raise RuntimeError(f"Prohibido: {path}")
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def pattern(sql: str) -> str:
    ast = sqlglot.parse_one(sql, read="postgres")
    for lit in list(ast.find_all(exp.Literal)):
        lit.replace(exp.Placeholder())
    for c in ast.find_all(exp.Column):
        c.set("this", exp.to_identifier("c"))
        c.set("table", None)
    for t in ast.find_all(exp.Table):
        t.set("this", exp.to_identifier("t"))
        t.set("alias", None)
    for a in list(ast.find_all(exp.Alias)):
        a.set("alias", exp.to_identifier("a"))
    for cte in ast.find_all(exp.CTE):
        cte.set("alias", exp.TableAlias(this=exp.to_identifier("w")))
    return ast.sql(dialect="postgres")


def keys(req: dict, sql: str) -> dict:
    t = req.get("time") or {}
    try:
        norm = sqlglot.parse_one(sql, read="postgres").sql(dialect="postgres", normalize=True)
        sk, pat = skeleton(sql), pattern(sql)
    except Exception:  # noqa: BLE001
        norm, sk, pat = sql, sql, sql
    return {"sql_exacto": _h(sql.strip()), "sql_normalizado": _h(norm), "esqueleto": _h(sk),
            "firma_solicitud": _h([req.get("subject"), req.get("intent"), sorted(req.get("metrics") or []),
                                   sorted(req.get("conditions") or [])]),
            "firma_plantilla": _h([req.get("intent"), sorted(req.get("metrics") or []),
                                   sorted(req.get("dimensions") or []), sorted(req.get("conditions") or []),
                                   t.get("concept"), t.get("grain"),
                                   sorted(f.get("field") for f in req.get("filters") or [])]),
            "patron_estructural": _h(pat)}


def collect():
    sets = defaultdict(list)
    files = [Path(p) for p in sorted(glob.glob(str(ROOT / "data/processed/*/train_xiyansql.jsonl")))
             if "v2.0_safe_base_400" not in p] + [ROOT / "data/processed/train_xiyansql.jsonl"]
    for f in files:
        for r in _read(f):
            sets["H"].append((r["id"], keys(parse_prompt(r["messages"][0]["content"])[0], r["messages"][1]["content"])))
    for r in _read(ROOT / "data/raw/xiyansql_v1.6.3/splits/train_100.jsonl"):
        sets["H"].append((r["id"], keys(r["request"], r["sql"])))
    staging_req = {}
    for r in _read(ROOT / "data/processed/v2.0_safe_base_400/train_xiyansql.jsonl"):
        staging_req[r["id"]] = parse_prompt(r["messages"][0]["content"])[0]
        sets["C"].append((r["id"], keys(staging_req[r["id"]], r["messages"][1]["content"])))
    for r in _read(ROOT / "data/candidates/v2.0_structural_review/proposed_20.jsonl"):
        sets["C"].append((r["id"], keys(parse_prompt(r["messages"][0]["content"])[0], r["messages"][1]["content"])))
    for r in _read(ROOT / "data/candidates/v2.0_phase4/resolutions_400.jsonl"):
        if r["sql_candidato"] or r["request_candidato"]:
            req = r["request_candidato"] or staging_req[r["id"]]
            sets["C"].append((r["id"] + "::fase4", keys(req, r["sql_candidato"] or r["sql_original"])))
    for r in _read(ROOT / "data/candidates/dev_v2_pilot/pilot_20.jsonl"):
        sets["P"].append((r["id"], keys(r["request"], r["sql"])))
    for r in _read(ROOT / "data/raw/xiyansql_v1.6.3/splits/validation_7_frozen.jsonl"):
        sets["V"].append(("V#", keys(r["request"], r["sql"])))  # sin IDs ni contenido
    return sets, [str(f.relative_to(ROOT)) for f in files]


def overlap(a, b, level):
    idx = defaultdict(list)
    for i, k in b:
        idx[k[level]].append(i)
    return sorted({i for i, k in a if k[level] in idx})


def main():
    if OUT.exists():
        raise SystemExit("Reporte existente: no se sobrescribe")
    sets, files = collect()
    levels = ["sql_exacto", "sql_normalizado", "esqueleto", "firma_solicitud", "firma_plantilla", "patron_estructural"]
    rep = {"procedencia": {"H": files + ["data/raw/xiyansql_v1.6.3/splits/train_100.jsonl"],
                           "C": ["staging v2.0 (400)", "propuestas estructurales (20)", "candidatos Fase 4"],
                           "P": ["data/candidates/dev_v2_pilot/pilot_20.jsonl"],
                           "V": "validation_7_frozen.jsonl: solo hashes de firmas en memoria; test no abierto"},
           "tamanos": {k: len(v) for k, v in sets.items()}, "solapamientos": {}}
    for x, y in (("P", "H"), ("P", "C"), ("P", "V"), ("C", "V"), ("H", "V")):
        rep["solapamientos"][f"{x}-{y}"] = {lv: (overlap(sets[x], sets[y], lv) if x != "C" or lv != "patron_estructural"
                                                 else len(overlap(sets[x], sets[y], lv))) for lv in levels}
        if x in ("C", "H"):  # no listar IDs internos masivos
            rep["solapamientos"][f"{x}-{y}"] = {lv: (len(v) if isinstance(v, list) else v)
                                               for lv, v in rep["solapamientos"][f"{x}-{y}"].items()}
    pv = rep["solapamientos"]["P-V"]
    ph, pc = rep["solapamientos"]["P-H"], rep["solapamientos"]["P-C"]
    strict = ["sql_exacto", "sql_normalizado", "esqueleto", "firma_solicitud", "firma_plantilla"]
    rep["veredicto_piloto"] = {"independiente_estricto": all(not ph[lv] and not pc[lv] and not pv[lv] for lv in strict),
                               "patron_estructural_compartido": {"H": ph["patron_estructural"],
                                                                 "C": pc["patron_estructural"],
                                                                 "V": pv["patron_estructural"]}}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("x", encoding="utf-8") as fh:
        json.dump(rep, fh, ensure_ascii=False, indent=2)
    print(json.dumps({k: rep[k] for k in ("tamanos", "solapamientos", "veredicto_piloto")}, ensure_ascii=False,
                     indent=1))


if __name__ == "__main__":
    main()
