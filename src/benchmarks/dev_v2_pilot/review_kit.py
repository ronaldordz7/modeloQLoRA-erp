#!/usr/bin/env python3
"""Kit de revisión independiente del piloto dev_v2.

  --step sheets                      fichas ciegas (sin SQL Gold ni resultados esperados) + plantilla de envío
  --step compare --submission F.jsonl  compara la interpretación del revisor con el Gold (PostgreSQL LOCAL)

Formato de envío (una línea por caso):
  {"id": "BDEV2-0001", "revisor": "...", "revisor_humano_independiente": true|false,
   "sql": "...", "esperados": {"0": [[...], ...], "1": [...]}, "notas": "..."}

Estados: PENDIENTE_REVISION_INDEPENDIENTE (por defecto; también si el envío no es de un humano independiente),
REVISADO_SIN_DISCREPANCIAS_PENDIENTE_FIRMA, DISCREPANCIA_A_ADJUDICAR. Ningún estado equivale a certificado.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from benchmarks.dev_v2_pilot.cases_phase5 import AUTHOR, CASES  # noqa: E402  (incluye fixtures de Fase 5)

PILOT = ROOT / "data/candidates/dev_v2_pilot"
REVIEW = PILOT / "review"
CRITERIA = ["Contrato: 12 claves; comparison según P-COMP; métricas y condiciones del catálogo",
            "Proyección: identidad de cada dimensión (obligatorio + predeterminado) + métricas solicitadas, sin extras",
            "ORDER BY solo si order_by no está vacío; con LIMIT, desempate por PK de la entidad ordenada (P-ORD-2b)",
            "Período semiabierto [start, end_exclusive) sobre la columna temporal del concepto",
            "NULL no es cero; COALESCE(SUM(x),0) solo si la evidencia lo pide y x es NOT NULL",
            "Derive su propio SQL y sus resultados esperados para cada fixture SIN consultar el SQL Gold"]


def _table(rows):
    if not rows:
        return "_(vacía)_\n"
    cols = list(rows[0])
    out = "| " + " | ".join(cols) + " |\n|" + "---|" * len(cols) + "\n"
    for r in rows:
        out += "| " + " | ".join("NULL" if r[c] is None else str(r[c]) for c in cols) + " |\n"
    return out


def sheets():
    if REVIEW.exists():
        raise SystemExit("Fichas existentes: no se sobrescriben")
    recs = {json.loads(l)["id"]: json.loads(l) for l in (PILOT / "pilot_20.jsonl").read_text(encoding="utf-8").splitlines()}
    REVIEW.mkdir(parents=True)
    status, template = {}, []
    for c in CASES:
        r = recs[c["id"]]
        md = [f"# Ficha de revisión {c['id']} ({c['family_id']})", "",
              "**No consulte el SQL Gold ni los resultados esperados del autor.** Autor del caso: " + AUTHOR, "",
              "## Solicitud (contrato)", "```json", json.dumps(c["request"], ensure_ascii=False, indent=2), "```", "",
              "## Esquema (M-Schema)", "```", r["db_schema"], "```", "", "## Evidencia", r["evidence"], "",
              "## Criterios de aceptación"] + [f"- {x}" for x in CRITERIA] + ["", "## Fixtures dirigidos (datos)"]
        for k, fx in enumerate(c["fixtures"]):
            md.append(f"### Fixture {k}")
            for t, rows in fx.items():
                md += [f"**{t}**", "", _table(rows)]
        md += ["## Respuesta del revisor", "- SQL propuesto:", "- Columnas y filas esperadas por fixture:",
               "- Interpretación del contrato y discrepancias detectadas:"]
        (REVIEW / f"{c['id']}.md").write_text("\n".join(md), encoding="utf-8")
        status[c["id"]] = {"estado": "PENDIENTE_REVISION_INDEPENDIENTE", "autor": AUTHOR, "revisor": None,
                           "certificado": False}
        template.append({"id": c["id"], "revisor": "", "revisor_humano_independiente": False, "sql": "",
                         "esperados": {str(k): [] for k in range(len(c["fixtures"]))}, "notas": ""})
    with (REVIEW / "review_status.json").open("x", encoding="utf-8") as fh:
        json.dump(status, fh, ensure_ascii=False, indent=2)
    with (REVIEW / "submission_template.jsonl").open("x", encoding="utf-8") as fh:
        for t in template:
            fh.write(json.dumps(t, ensure_ascii=False) + "\n")
    print(f"{len(CASES)} fichas en {REVIEW.relative_to(ROOT)} | estado inicial: PENDIENTE_REVISION_INDEPENDIENTE")


def decide(sub: dict, sql_agree: bool, expected_agree: bool | None) -> str:
    """Regla de estado (pura): nunca certifica; sin humano independiente no sale de PENDIENTE."""
    if not sub.get("revisor_humano_independiente") or not sub.get("revisor") or sub.get("revisor") == AUTHOR:
        return "PENDIENTE_REVISION_INDEPENDIENTE"
    if sql_agree and expected_agree is not False:
        return "REVISADO_SIN_DISCREPANCIAS_PENDIENTE_FIRMA"
    return "DISCREPANCIA_A_ADJUDICAR"


def compare(submission: Path, out: Path):
    import psycopg
    from benchmarks.dev_v2_pilot.run_pilot import union_schema
    from evaluation.pg_equivalence.assertions import fill_rows, load, same_sequence
    from evaluation.pg_equivalence.compare import multiset
    from evaluation.pg_equivalence.runner import _query, assert_local_dsn, run_detailed
    from evaluation.pg_equivalence.schema import to_ddl
    dsn = os.environ.get("XIYAN_LOCAL_PG_DSN", "")
    assert_local_dsn(dsn)
    if out.exists():
        raise SystemExit("Comparación existente")
    subs = [json.loads(l) for l in submission.read_text(encoding="utf-8").splitlines() if l.strip()]
    by_id = {c["id"]: c for c in CASES}
    recs = {json.loads(l)["id"]: json.loads(l) for l in (PILOT / "pilot_20.jsonl").read_text(encoding="utf-8").splitlines()}
    plan = [{"id": s["id"], "tipo_cambio": "NINGUNO", "sql_original": recs[s["id"]]["sql"], "sql_propuesto": s["sql"],
             "schema_text": recs[s["id"]]["db_schema"], "order_keys": []} for s in subs if s.get("sql")]
    generic = run_detailed(plan, dsn) if plan else {}
    tables, fks = union_schema()
    schema = f"xiyan_eq_{secrets.token_hex(4)}"
    res = {}
    with psycopg.connect(dsn, autocommit=True) as conn:
        try:
            for st in to_ddl(tables, fks, schema):
                conn.execute(st)
            for s in subs:
                c = by_id[s["id"]]
                fx_eq, exp_eq = [], []
                for k, fx in enumerate(c["fixtures"]):
                    load(conn, schema, tables, fks, fill_rows(tables, fks, fx))
                    g = _query(conn, schema, c["sql"])
                    try:
                        m = _query(conn, schema, s["sql"])
                        same = g[0] == m[0] and (same_sequence(g[1], m[1]) if c["ordered"]
                                                 else multiset(g[1]) == multiset(m[1]))
                    except psycopg.Error as e:
                        same = False
                        m = (None, f"error {e.sqlstate}")
                    fx_eq.append(same)
                    rev_exp = s.get("esperados", {}).get(str(k))
                    if rev_exp:
                        exp_eq.append(multiset([tuple(x) for x in rev_exp]) == multiset(c["expected"](fx)))
                gen = generic.get(s["id"], {}).get("estado")
                sql_agree = all(fx_eq) and gen == "EQUIVALENTE_EN_ESCENARIOS"
                expected_agree = all(exp_eq) if exp_eq else None
                res[s["id"]] = {"revisor": s.get("revisor"), "humano_independiente": bool(s.get("revisor_humano_independiente")),
                                "sql_coincide_fixtures": fx_eq, "sql_coincide_genericos": gen,
                                "esperados_coinciden": expected_agree, "estado": decide(s, sql_agree, expected_agree),
                                "certificado": False}
        finally:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
    with out.open("x", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=2)
    for i, v in res.items():
        print(i, v["estado"], "| fixtures:", v["sql_coincide_fixtures"], "| genéricos:", v["sql_coincide_genericos"],
              "| esperados:", v["esperados_coinciden"])


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--step", choices=("sheets", "compare"), required=True)
    p.add_argument("--submission", type=Path)
    p.add_argument("--out", type=Path)
    a = p.parse_args()
    if a.step == "sheets":
        sheets()
    else:
        compare(a.submission, a.out or (REVIEW / f"comparison_{a.submission.stem}.json"))


if __name__ == "__main__":
    main()
