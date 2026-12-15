#!/usr/bin/env python3
"""Importa y compara revisiones ciegas externas del piloto dev_v2 (PostgreSQL LOCAL aislado).

  XIYAN_LOCAL_PG_DSN=... ./venvQLoRA/bin/python src/benchmarks/dev_v2_pilot/review_import.py --submission R.jsonl

Envío (una línea por caso; ver plantilla en blind_package_v1/*/paquete.json):
  {"id", "revisor", "revisor_humano_independiente", "declaracion_independencia", "sql",
   "escenarios": [{"nombre", "proposito", "datos": {tabla: [fila]}, "esperado": {"columnas": [...], "filas": [...]},
                   "ordenado": bool}], "casos_limite": [...], "interpretacion": "...", "ambiguedades_contrato": [...]}

Comparaciones: (a) SQL revisor vs Gold en escenarios genéricos, fixtures del autor y escenarios del revisor;
(b) Gold vs esperados del revisor; (c) escenarios del revisor no vacíos; (d) protocolo HAVING (BDEV2-0001/0009):
cada mutante del HAVING debe distinguirse con escenarios del revisor. Nunca certifica; registra en el ledger.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import sys
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

import sqlglot  # noqa: E402

from benchmarks.dev_v2_pilot.cases_phase5 import AUTHOR, CASES  # noqa: E402

PILOT = ROOT / "data/candidates/dev_v2_pilot"
REQUIRED = {"id", "revisor", "revisor_humano_independiente", "sql", "escenarios"}


def validate_submission(sub: dict, ids: set, tables: dict) -> list[str]:
    errs = []
    missing = REQUIRED - set(sub)
    if missing:
        errs.append(f"faltan campos {sorted(missing)}")
    if sub.get("id") not in ids:
        errs.append("id desconocido")
    if not sub.get("revisor") or sub.get("revisor") == AUTHOR:
        errs.append("revisor ausente o igual al autor")
    if sub.get("revisor_humano_independiente") and "no he visto" not in (sub.get("declaracion_independencia") or "").lower():
        errs.append("falta declaración de independencia")
    for k, sc in enumerate(sub.get("escenarios") or []):
        for t, rows in (sc.get("datos") or {}).items():
            if t not in tables:
                errs.append(f"escenario {k}: tabla desconocida {t}")
                continue
            for r in rows:
                bad = set(r) - set(tables[t].columns)
                if bad:
                    errs.append(f"escenario {k}: columnas desconocidas {sorted(bad)} en {t}")
        if "esperado" not in sc:
            errs.append(f"escenario {k}: sin resultado esperado")
    return errs


def typed_rows(tables, datos: dict) -> dict:
    out = {}
    for t, rows in datos.items():
        cols = tables[t].columns
        conv = []
        for r in rows:
            n = {}
            for c, v in r.items():
                k = cols[c].kind
                if v is None:
                    n[c] = None
                elif k == "date":
                    n[c] = date.fromisoformat(str(v)[:10])
                elif k == "timestamp":
                    n[c] = datetime.fromisoformat(str(v))
                elif k == "num":
                    n[c] = Decimal(str(v))
                elif k == "int":
                    n[c] = int(v)
                else:
                    n[c] = v
            conv.append(n)
        out[t] = conv
    return out


def loose(v):
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float, Decimal)):
        d = Decimal(str(v))
        return str(d.normalize()) if d != 0 else "0"
    if isinstance(v, (date, datetime)):
        return v.isoformat().replace("T00:00:00", "")
    s = str(v)
    if re.fullmatch(r"-?\d+(\.\d+)?", s):
        return loose(Decimal(s))
    return s.replace("T00:00:00", "").replace(" 00:00:00", "")


def same_result(cols_a, rows_a, cols_b, rows_b, ordered: bool) -> bool:
    if list(cols_a) != list(cols_b):
        return False
    a = [tuple(loose(v) for v in r) for r in rows_a]
    b = [tuple(loose(v) for v in r) for r in rows_b]
    return a == b if ordered else sorted(a, key=str) == sorted(b, key=str)


def discrepancies(generic_state, author_ok: list, rev: list, n_having: int, n_killed: int) -> list[str]:
    """Regla pura. Genéricos sin filas (INCONCLUSO) no son discrepancia: solo NO_EQUIVALENTE o error."""
    out = []
    if generic_state in ("NO_EQUIVALENTE", "ERROR_EJECUCION") or not all(author_ok) or \
            not all(x["sql_coincide"] for x in rev):
        out.append("SQL_REVISOR_DIFIERE_DEL_GOLD")
    if not all(x["gold_coincide_con_esperado_revisor"] for x in rev):
        out.append("GOLD_DIFIERE_DE_ESPERADO_REVISOR")
    if not any(x["filas_gold"] for x in rev):
        out.append("ESCENARIOS_REVISOR_SIN_FILAS")
    if n_having and n_killed < n_having:
        out.append("MUTANTES_HAVING_NO_DISTINGUIDOS")
    return out


def having_mutants(sql: str, schema_text: str) -> list[str]:
    from data.validate_benchmark_dev_v2_s56 import typed_mutants
    base = sqlglot.parse_one(sql, read="postgres")
    gh = [h.sql() for h in base.find_all(sqlglot.exp.Having)]
    out = []
    for m in typed_mutants(sql, schema_text):
        mh = [h.sql() for h in sqlglot.parse_one(m["sql"], read="postgres").find_all(sqlglot.exp.Having)]
        if mh != gh:
            out.append(m["sql"])
    return out


def compare(path: Path):
    import psycopg
    from benchmarks.certification import append
    from benchmarks.dev_v2_pilot.review_kit import decide
    from benchmarks.dev_v2_pilot.run_pilot import union_schema
    from evaluation.pg_equivalence.assertions import fill_rows, load
    from evaluation.pg_equivalence.runner import _query, assert_local_dsn, run_detailed
    from evaluation.pg_equivalence.schema import to_ddl
    dsn = os.environ.get("XIYAN_LOCAL_PG_DSN", "")
    assert_local_dsn(dsn)
    subs = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    by_id = {c["id"]: c for c in CASES}
    recs = {json.loads(l)["id"]: json.loads(l) for l in (PILOT / "pilot_20.jsonl").read_text(encoding="utf-8").splitlines()}
    tables, fks = union_schema()
    results = []
    valid = [s for s in subs if not validate_submission(s, set(by_id), tables)]
    for s in subs:
        e = validate_submission(s, set(by_id), tables)
        if e:
            results.append({"caso": s.get("id"), "revisor": s.get("revisor"), "estado": "ENVIO_INVALIDO", "errores": e})
    generic = run_detailed([{"id": s["id"], "tipo_cambio": "NINGUNO", "sql_original": by_id[s["id"]]["sql"],
                             "sql_propuesto": s["sql"], "schema_text": recs[s["id"]]["db_schema"], "order_keys": []}
                            for s in valid], dsn) if valid else {}
    schema = f"xiyan_eq_{secrets.token_hex(4)}"
    with psycopg.connect(dsn, autocommit=True) as conn:
        try:
            for st in to_ddl(tables, fks, schema):
                conn.execute(st)
            for s in valid:
                c = by_id[s["id"]]
                disc, ordered = [], c["ordered"]

                def run(sql, data):
                    load(conn, schema, tables, fks, fill_rows(tables, fks, data))
                    return _query(conn, schema, sql)
                author_ok = []
                for fx in c["fixtures"]:
                    g = run(c["sql"], fx)
                    try:
                        r = run(s["sql"], fx)
                        author_ok.append(same_result(*g, *r, ordered))
                    except psycopg.Error:
                        author_ok.append(False)
                rev = []
                hm = having_mutants(c["sql"], recs[s["id"]]["db_schema"])
                killed = set()
                for k, sc in enumerate(s["escenarios"]):
                    data = typed_rows(tables, sc.get("datos") or {})
                    g = run(c["sql"], data)
                    try:
                        r = run(s["sql"], data)
                        sql_eq = same_result(*g, *r, ordered)
                    except psycopg.Error:
                        sql_eq = False
                    exp_ = sc.get("esperado") or {}
                    gold_vs_exp = same_result(g[0], g[1], exp_.get("columnas", []), exp_.get("filas", []),
                                              bool(sc.get("ordenado")))
                    rev.append({"escenario": sc.get("nombre", k), "filas_gold": len(g[1]), "sql_coincide": sql_eq,
                                "gold_coincide_con_esperado_revisor": gold_vs_exp})
                    for i, m in enumerate(hm):
                        try:
                            mm = run(m, data)
                            if not same_result(*g, *mm, ordered):
                                killed.add(i)
                        except psycopg.Error:
                            killed.add(i)
                gen = generic.get(s["id"], {}).get("estado")
                disc = discrepancies(gen, author_ok, rev, len(hm), len(killed))
                state = decide(s, not disc, None)
                if disc and state != "PENDIENTE_REVISION_INDEPENDIENTE":
                    state = "DISCREPANCIA_A_ADJUDICAR"
                results.append({"caso": s["id"], "revisor": s["revisor"],
                                "revisor_humano_independiente": bool(s["revisor_humano_independiente"]),
                                "comparacion_genericos": gen, "fixtures_autor": author_ok, "escenarios_revisor": rev,
                                "mutantes_having": f"{len(killed)}/{len(hm)}" if hm else "N/A",
                                "discrepancias": disc, "estado": state, "certificado": False})
        finally:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = PILOT / "reviews" / f"import_{ts}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("x", encoding="utf-8") as fh:
        json.dump({"envio": str(path), "resultados": results}, fh, ensure_ascii=False, indent=2, default=str)
    for r in results:
        append({"evento": "REVISION_IMPORTADA", "caso": r["caso"], "revisor": r.get("revisor"),
                "independiente": r.get("revisor_humano_independiente", False), "estado": r["estado"],
                "archivo": str(out.relative_to(ROOT))})
        print(r["caso"], r["estado"], "| discrepancias:", r.get("discrepancias", r.get("errores")),
              "| HAVING:", r.get("mutantes_having"))
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--submission", type=Path, required=True)
    compare(p.parse_args().submission)


if __name__ == "__main__":
    main()
