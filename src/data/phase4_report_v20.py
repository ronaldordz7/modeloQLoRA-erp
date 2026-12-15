#!/usr/bin/env python3
"""Informe de Fase 4: casos difíciles por ID y cobertura estructural Fase 3 -> Fase 4 (sin SQL ni datos)."""
from __future__ import annotations

import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import sqlglot  # noqa: E402
from sqlglot import exp  # noqa: E402

from data.audit_contract_sql_consistency import load_gold  # noqa: E402

A = ROOT / "audits/v2.0_phase4"
TIPO = {"ORDEN_PRESENTACION": "presentación", "ESQUEMA_AMPLIACION": "esquema (ampliación)",
        "RENOMBRADO": "esquema (renombrado)", "DESEMPATE_PK": "SEMÁNTICA (filas en empates)"}


def feats(sql, req):
    t = sqlglot.parse_one(sql, read="postgres")
    f = set()
    if t.find(exp.With):
        f.add("CTE")
    if t.find(exp.Having):
        f.add("HAVING")
    if t.find(exp.Limit):
        f.add("RANKING_LIMIT")
    if req.get("intent") == "comparison":
        f.add("COMPARACION")
    if t.find(exp.Coalesce) or t.find(exp.Is):
        f.add("NULL")
    if req.get("domain") == "cross_domain":
        f.add("CROSS_DOMAIN")
    return f


def main():
    out_csv = A / "hard_cases_phase4.csv"
    if out_csv.exists():
        raise SystemExit("Informe existente")
    res = {json.loads(l)["id"]: json.loads(l) for l in
           (ROOT / "data/candidates/v2.0_phase4/resolutions_400.jsonl").read_text(encoding="utf-8").splitlines()}
    cls4 = {r["id"]: r for r in csv.DictReader((A / "classification_400_phase4.csv").open(encoding="utf-8"))}
    cls3 = {r["id"]: r for r in csv.DictReader((ROOT / "audits/v2.0_phase3/classification_400.csv").open(encoding="utf-8"))}
    pg = json.loads((A / "pg_results_phase4.json").read_text(encoding="utf-8"))
    rows = []
    cov = defaultdict(Counter)
    for c in load_gold():
        f = feats(c.sql, c.request)
        if c.id in ("LB-GOLD-0040", "LB-GOLD-0089", "LB-GOLD-0093", "LB-GOLD-0094", "LB-GOLD-0095"):
            f.add("FILA_VS_TOTAL")
        g3, g4 = cls3[c.id]["grupo"], cls4[c.id]["grupo"]
        for x in f:
            cov[x][("F3", g3[:2] if g3[0] in "12" else "3")] += 1
            cov[x][("F4", g4[:2] if g4[0] in "12" else g4[:2])] += 1
        if not f:
            continue
        r = res[c.id]
        probs = "; ".join(f"{i['policy']}:{i['motivo'][:70]}" for i in r["items"] if i["estado"] != "APROBADA") or \
            "solo políticas aprobadas"
        corr = "; ".join(f"{i['policy']}→{i['accion']}" for i in r["items"] if i["accion"]) or "ninguna"
        tipos = sorted({TIPO.get(p["tipo"], p["tipo"]) for p in r["pasos"]}) + (["contrato"] if r["request_candidato"]
                                                                                else [])
        tests = []
        for k, v in pg["pasos"].items():
            if k.split("::")[0] == c.id:
                tests.append(f"{k.split('::')[1]}={v['estado']}")
        for k, v in pg["desempate_pk"].items():
            if k.split("::")[0] == c.id:
                ok = all(x["candidato_determinista"] and x["mismos_valores_de_orden"] for x in v.values())
                tests.append("P-ORD-2b=" + ("DETERMINISTA, DIFIERE SOLO EN EMPATES" if ok else "FALLO"))
        rows.append({"id": c.id, "rasgos": ",".join(sorted(f)), "problema": probs, "correccion_candidata": corr,
                     "tipo_de_cambio": ", ".join(tipos) or "ninguno",
                     "prueba": " | ".join(tests) or "sin cambio SQL (contrato o conforme)",
                     "grupo_fase3": g3, "grupo_fase4": g4, "aprobacion_negocio": cls4[c.id]["aprobacion_negocio"]})
    with out_csv.open("x", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    cov_out = {k: {f"{a}|{b}": n for (a, b), n in sorted(v.items())} for k, v in sorted(cov.items())}
    with (A / "coverage_phase3_vs_phase4.json").open("x", encoding="utf-8") as fh:
        json.dump(cov_out, fh, ensure_ascii=False, indent=2)
    print(f"{len(rows)} casos difíciles -> {out_csv.relative_to(ROOT)}")
    print(json.dumps(cov_out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
