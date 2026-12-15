#!/usr/bin/env python3
"""Construye el piloto dev_v2 (20 candidatos) y ejecuta sus aserciones dirigidas en PostgreSQL LOCAL.

  ./venvQLoRA/bin/python src/benchmarks/dev_v2_pilot/run_pilot.py --step build
  XIYAN_LOCAL_PG_DSN=... ./venvQLoRA/bin/python src/benchmarks/dev_v2_pilot/run_pilot.py --step assert

Salida en data/candidates/dev_v2_pilot/ (fuera de data/benchmarks/ y de data/processed/). Ningún caso queda
certificado: la revisión independiente está pendiente.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from benchmarks.dev_v2_pilot.cases import AUTHOR, CASES, REVIEWER  # noqa: E402

OUT = ROOT / "data/candidates/dev_v2_pilot"
PROMPT = ("你是一名PostgreSQL专家，现在需要阅读并理解下面的〖数据库schema〗描述，以及可能用到的〖参考信息〗，并运用PostgreSQL"
          "知识生成sql语句回答〖用户问题〗。\n〖用户问题〗\n{q}\n\n〖数据库schema〗\n{s}\n\n〖参考信息〗\n{e}\n\n〖用户问题〗\n{q}\n\n```sql")


def union_schema():
    from data.audit_contract_sql_consistency import STAGING, read_jsonl
    from evaluation.pg_equivalence.schema import merge_schemas
    return merge_schemas(r["messages"][0]["content"] for r in read_jsonl(STAGING))


def mschema(tables, fks, names) -> str:
    out = ["〖DB_ID〗 los_betos", "〖Schema〗"]
    for n in names:
        cols = []
        for c in tables[n].columns.values():
            flags = (", Primary Key" if c.pk else "") + (", Nullable" if c.nullable else "")
            cols.append(f"({c.name}:{c.raw_type}{flags})")
        out += [f"# Table: {n}", "[", ",\n".join(cols), "]"]
    fk = sorted(f"{a}.{b}={c}.{d}" for a, b, c, d in fks if a in names and c in names and a != c)
    if fk:
        out += ["〖Foreign keys〗"] + fk
    return "\n".join(out)


def build():
    if OUT.exists():
        raise SystemExit("data/candidates/dev_v2_pilot ya existe: no se sobrescribe")
    tables, fks = union_schema()
    OUT.mkdir(parents=True)
    recs, fixtures = [], {}
    for c in CASES:
        schema = mschema(tables, fks, c["tables"])
        q = json.dumps(c["request"], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        recs.append({"id": c["id"], "family_id": c["family_id"], "request": c["request"], "evidence": c["evidence"],
                     "db_schema": schema, "sql": c["sql"], "annotator": AUTHOR, "reviewer": REVIEWER,
                     "estado": "CANDIDATO_NO_CERTIFICADO", "prompt": PROMPT.format(q=q, s=schema, e=c["evidence"]),
                     "sha256_sql": hashlib.sha256(c["sql"].encode()).hexdigest()})
        fixtures[c["id"]] = [{"fixture": fx, "expected_cols": c["expected_cols"], "expected": c["expected"](fx),
                              "ordered": c["ordered"]} for fx in c["fixtures"]]
    with (OUT / "pilot_20.jsonl").open("x", encoding="utf-8") as fh:
        for r in recs:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    with (OUT / "pilot_20_fixtures.json").open("x", encoding="utf-8") as fh:
        json.dump(fixtures, fh, ensure_ascii=False, indent=1, default=str)
    print(f"{len(recs)} candidatos escritos en {OUT.relative_to(ROOT)}")


def assert_pg():
    import psycopg
    from evaluation.pg_equivalence.assertions import check_expected, fill_rows, load
    from evaluation.pg_equivalence.runner import _query, assert_local_dsn
    from evaluation.pg_equivalence.schema import to_ddl
    dsn = os.environ.get("XIYAN_LOCAL_PG_DSN", "")
    assert_local_dsn(dsn)
    tables, fks = union_schema()
    schema = f"xiyan_eq_{secrets.token_hex(4)}"
    res = {}
    with psycopg.connect(dsn, autocommit=True) as conn:
        try:
            for s in to_ddl(tables, fks, schema):
                conn.execute(s)
            for c in CASES:
                out = []
                for k, fx in enumerate(c["fixtures"]):
                    load(conn, schema, tables, fks, fill_rows(tables, fks, fx))
                    try:
                        cols, rows = _query(conn, schema, c["sql"])
                        out.append({"fixture": k, **check_expected(cols, rows, c["expected_cols"], c["expected"](fx),
                                                                   c["ordered"])})
                    except psycopg.Error as e:
                        out.append({"fixture": k, "ok": False, "error": e.sqlstate})
                res[c["id"]] = {"ok": all(x["ok"] for x in out), "fixtures": out}
        finally:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
    with (OUT / "pilot_20_assertions.json").open("x", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=1)
    print("aserciones OK:", sum(v["ok"] for v in res.values()), "/", len(res))
    for i, v in res.items():
        if not v["ok"]:
            print("  FALLO", i, v["fixtures"])


def mutants_pg():
    """Mutantes del validador evaluados en escenarios genéricos y en los fixtures dirigidos de cada caso."""
    import psycopg
    from data.validate_benchmark_dev_v2 import mutants
    from evaluation.pg_equivalence.assertions import fill_rows, load, same_sequence
    from evaluation.pg_equivalence.compare import multiset
    from evaluation.pg_equivalence.runner import _query, assert_local_dsn, run_detailed
    from evaluation.pg_equivalence.schema import to_ddl
    dsn = os.environ.get("XIYAN_LOCAL_PG_DSN", "")
    assert_local_dsn(dsn)
    tables, fks = union_schema()
    recs = {json.loads(l)["id"]: json.loads(l) for l in (OUT / "pilot_20.jsonl").read_text(encoding="utf-8").splitlines()}
    plan, muts, equiv = [], {}, {}
    for c in CASES:
        equiv[c["id"]] = {}
        muts[c["id"]] = mutants(c["sql"], schema_text=recs[c["id"]]["db_schema"], report=equiv[c["id"]])
        for i, m in enumerate(muts[c["id"]]):
            plan.append({"id": f"{c['id']}::mut{i}", "tipo_cambio": "SEMANTICA", "sql_original": c["sql"],
                         "sql_propuesto": m, "schema_text": recs[c["id"]]["db_schema"], "order_keys": []})
    generic = run_detailed(plan, dsn)
    schema = f"xiyan_eq_{secrets.token_hex(4)}"
    out = {}
    with psycopg.connect(dsn, autocommit=True) as conn:
        try:
            for s in to_ddl(tables, fks, schema):
                conn.execute(s)
            for c in CASES:
                rows = []
                for i, m in enumerate(muts[c["id"]]):
                    killed_t = False
                    for fx in c["fixtures"]:
                        load(conn, schema, tables, fks, fill_rows(tables, fks, fx))
                        g = _query(conn, schema, c["sql"])
                        try:
                            mm = _query(conn, schema, m)
                        except psycopg.Error:
                            killed_t = True
                            break
                        same = same_sequence(g[1], mm[1]) if c["ordered"] else multiset(g[1]) == multiset(mm[1])
                        if not same or g[0] != mm[0]:
                            killed_t = True
                            break
                    killed_g = generic[f"{c['id']}::mut{i}"]["estado"] in ("NO_EQUIVALENTE", "ERROR_EJECUCION")
                    rows.append({"mutante": i, "sql": m, "distinguido_generico": killed_g,
                                 "distinguido_fixture": killed_t, "distinguido": killed_g or killed_t})
                k = sum(r["distinguido"] for r in rows)
                out[c["id"]] = {"distinguidos": k, "total": len(rows), "tasa": round(k / len(rows), 3) if rows else None,
                                "equivalentes_por_restriccion_omitidos":
                                    equiv[c["id"]].get("equivalentes_por_restriccion", 0),
                                "mutantes": rows}
        finally:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
    with (OUT / "pilot_20_mutants.json").open("x", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    tot = sum(v["total"] for v in out.values())
    kil = sum(v["distinguidos"] for v in out.values())
    print(f"mutantes distinguidos: {kil}/{tot}")
    for i, v in out.items():
        print(i, f"{v['distinguidos']}/{v['total']}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--step", choices=("build", "assert", "mutants"), required=True)
    {"build": build, "assert": assert_pg, "mutants": mutants_pg}[p.parse_args().step]()


if __name__ == "__main__":
    main()
