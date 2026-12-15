#!/usr/bin/env python3
"""Validador dev_v2 — criterios S5/S6 v1 (configs/benchmark_dev_v2_criteria_s56_v1.json).

Combina escenarios genéricos con fixtures dirigidos bajo reglas R1-R7 congeladas. Conserva el validador anterior
(validate_benchmark_dev_v2.py) y sus resultados. Requiere PostgreSQL LOCAL aislado (XIYAN_LOCAL_PG_DSN).

  XIYAN_LOCAL_PG_DSN=... ./venvQLoRA/bin/python src/data/validate_benchmark_dev_v2_s56.py \
      --cases data/candidates/dev_v2_pilot/pilot_20.jsonl --fixtures-module benchmarks.dev_v2_pilot.cases
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import secrets
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import sqlglot  # noqa: E402
from sqlglot import exp  # noqa: E402

from data.validate_benchmark_dev_v2 import _join_equivalent_by_constraint  # noqa: E402
from data.validate_benchmark_dev_v2 import arg, top_select  # noqa: E402

CRITERIA = ROOT / "configs/benchmark_dev_v2_criteria_s56_v1.json"
OUT = ROOT / "audits/v2.0_phase5/pilot_validator_s56_v1.json"


# --------------------------------------------------------------------------- mutantes tipificados

def typed_mutants(sql: str, schema_text: str) -> list[dict]:
    from evaluation.pg_equivalence.schema import parse_mschema
    tables, fks = parse_mschema(schema_text)
    base = sqlglot.parse_one(sql, read="postgres")
    seen, out = {base.sql(dialect="postgres")}, []

    def emit(cat, ast, equiv=None):
        s = ast.sql(dialect="postgres")
        if s not in seen:
            seen.add(s)
            out.append({"categoria": cat, "sql": s, "equivalente_probado": equiv})

    swaps = {exp.GTE: exp.GT, exp.GT: exp.GTE, exp.LT: exp.LTE, exp.LTE: exp.LT}
    for i, n in enumerate(list(base.find_all(*swaps))):
        m = base.copy()
        t = list(m.find_all(*swaps))[i]
        t.replace(swaps[type(t)](this=t.this.copy(), expression=t.expression.copy()))
        emit("BORDE", m)
    for sel_i, sel in enumerate(list(base.find_all(exp.Select))):
        for key in ("where", "having"):
            cl = arg(sel, key)
            if cl is None:
                continue
            parts = []

            def flat(n):
                if isinstance(n, exp.And):
                    flat(n.this)
                    flat(n.expression)
                else:
                    parts.append(n)
            flat(cl.this)
            for j in range(len(parts)):
                m = base.copy()
                ms = list(m.find_all(exp.Select))[sel_i]
                rest = [p.copy() for k, p in enumerate(parts) if k != j]
                if rest:
                    cond = rest[0]
                    for r in rest[1:]:
                        cond = exp.And(this=cond, expression=r)
                    arg(ms, key).set("this", cond)
                else:
                    ms.set(key if key in ms.args else key + "_", None)
                emit("PREDICADO", m)
    for i, j in enumerate(list(base.find_all(exp.Join))):
        if j.args.get("on") is None:
            continue
        m = base.copy()
        jj = list(m.find_all(exp.Join))[i]
        jj.set("side", None if (jj.args.get("side") or "").upper() == "LEFT" else "LEFT")
        eq = "FK_NOT_NULL_JOIN" if _join_equivalent_by_constraint(j, j.find_ancestor(exp.Select), tables, fks) else None
        emit("JOIN", m, eq)
    for i, _ in enumerate(list(base.find_all(exp.Coalesce))):
        m = base.copy()
        c = list(m.find_all(exp.Coalesce))[i]
        c.replace(c.this.copy())
        emit("NULL", m)
    for i, n in enumerate(list(base.find_all(exp.Is))):
        m = base.copy()
        t = list(m.find_all(exp.Is))[i]
        if isinstance(t.parent, exp.Not):
            t.parent.replace(t.copy())
        else:
            t.replace(exp.Not(this=t.copy()))
        emit("NULL", m)
    for i, n in enumerate(list(base.find_all(exp.Exists))):
        m = base.copy()
        t = list(m.find_all(exp.Exists))[i]
        if isinstance(t.parent, exp.Not):
            t.parent.replace(t.copy())
        else:
            t.replace(exp.Not(this=t.copy()))
        emit("EXISTS", m)
    for i, _ in enumerate(list(base.find_all(exp.Sum))):
        m = base.copy()
        s = list(m.find_all(exp.Sum))[i]
        s.replace(exp.Avg(this=s.this.copy()))
        emit("AGREGADO", m)
    for i, c in enumerate(list(base.find_all(exp.Count))):
        if isinstance(c.this, exp.Distinct):
            m = base.copy()
            cc = list(m.find_all(exp.Count))[i]
            cc.set("this", cc.this.expressions[0].copy())
            emit("AGREGADO", m)
    sel = top_select(base)
    if arg(sel, "order") is not None:
        m = base.copy()
        k = arg(top_select(m), "order").expressions[0]
        k.set("desc", not bool(k.args.get("desc")))
        emit("ORDEN", m)
    lim = arg(sel, "limit")
    if lim is not None:
        m = base.copy()
        ml = arg(top_select(m), "limit")
        val = ml.args.get("expression")
        if isinstance(val, exp.Literal):
            ml.set("expression", exp.Literal.number(int(val.this) + 1))
            emit("LIMIT", m)
    return out


# --------------------------------------------------------------------------- R1

def r1_time_boundaries(request: dict, fixtures: list[dict]) -> dict:
    t = request.get("time")
    if not t:
        return {"aplica": False, "ok": True}
    s, e = date.fromisoformat(t["start"]), date.fromisoformat(t["end_exclusive"])
    vals = set()
    for fx in fixtures:
        for rows in fx.values():
            for r in rows:
                for v in r.values():
                    if isinstance(v, datetime):
                        if v.time() == datetime.min.time():
                            vals.add(v.date())
                    elif isinstance(v, date):
                        vals.add(v)
    return {"aplica": True, "inicio_presente": s in vals, "fin_exclusivo_presente": e in vals,
            "ok": s in vals and e in vals}


# --------------------------------------------------------------------------- ejecución

def run(cases_path: Path, fixtures_module: str):
    import psycopg
    from benchmarks.dev_v2_pilot.run_pilot import union_schema
    from evaluation.pg_equivalence.assertions import check_expected, fill_rows, load, same_sequence
    from evaluation.pg_equivalence.compare import multiset
    from evaluation.pg_equivalence.runner import _query, assert_local_dsn, run_detailed
    from evaluation.pg_equivalence.schema import to_ddl

    crit = json.loads(CRITERIA.read_text(encoding="utf-8"))
    th = crit["umbrales"]
    dsn = os.environ.get("XIYAN_LOCAL_PG_DSN", "")
    assert_local_dsn(dsn)
    recs = [json.loads(l) for l in cases_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    mod = importlib.import_module(fixtures_module)
    by_id = {c["id"]: c for c in mod.CASES}
    tables, fks = union_schema()
    muts = {r["id"]: typed_mutants(r["sql"], r["db_schema"]) for r in recs}
    plan = [{"id": f"{r['id']}::gold", "tipo_cambio": "NINGUNO", "sql_original": r["sql"], "sql_propuesto": r["sql"],
             "schema_text": r["db_schema"], "order_keys": []} for r in recs]
    for r in recs:
        for i, m in enumerate(muts[r["id"]]):
            plan.append({"id": f"{r['id']}::m{i}", "tipo_cambio": "SEMANTICA", "sql_original": r["sql"],
                         "sql_propuesto": m["sql"], "schema_text": r["db_schema"], "order_keys": []})
    generic = run_detailed(plan, dsn)
    schema = f"xiyan_eq_{secrets.token_hex(4)}"
    report = {"criterios": crit["version"], "criterios_sha256": hashlib.sha256(CRITERIA.read_bytes()).hexdigest(),
              "casos": {}}
    with psycopg.connect(dsn, autocommit=True) as conn:
        try:
            for s in to_ddl(tables, fks, schema):
                conn.execute(s)
            for r in recs:
                c = by_id[r["id"]]
                targeted, gold_fx = [], []
                for fx in c["fixtures"]:
                    load(conn, schema, tables, fks, fill_rows(tables, fks, fx))
                    cols, rows = _query(conn, schema, r["sql"])
                    gold_fx.append((cols, rows))
                    targeted.append(check_expected(cols, rows, c["expected_cols"], c["expected"](fx), c["ordered"]))
                mres = []
                for i, m in enumerate(muts[r["id"]]):
                    killed_t = False
                    for k, fx in enumerate(c["fixtures"]):
                        load(conn, schema, tables, fks, fill_rows(tables, fks, fx))
                        try:
                            mc, mr = _query(conn, schema, m["sql"])
                        except psycopg.Error:
                            killed_t = True
                            break
                        g = gold_fx[k]
                        same = (same_sequence(g[1], mr) if c["ordered"] else multiset(g[1]) == multiset(mr)) and \
                            g[0] == mc
                        if not same:
                            killed_t = True
                            break
                    gk = generic[f"{r['id']}::m{i}"]["estado"] in ("NO_EQUIVALENTE", "ERROR_EJECUCION")
                    mres.append({**{k: v for k, v in m.items() if k != "sql"}, "distinguido_generico": gk,
                                 "distinguido_dirigido": killed_t, "distinguido": gk or killed_t})
                gen_non_empty = len(generic[f"{r['id']}::gold"]["escenarios_con_filas"])
                tgt_non_empty = sum(1 for t in targeted if t["n"] > 0)

                def rate(cat=None):
                    pool = [x for x in mres if (cat is None or x["categoria"] == cat) and not (
                        x["equivalente_probado"] in crit["equivalencias_admitidas"])]
                    return (sum(x["distinguido"] for x in pool) / len(pool)) if pool else 1.0, len(pool)
                rb, nb = rate("BORDE")
                rp, npred = rate("PREDICADO")
                rg, ng = rate()
                r1 = r1_time_boundaries(c["request"], c["fixtures"])
                rules = {
                    "R1": r1["ok"],
                    "R2": all(t["ok"] for t in targeted),
                    "R3": gen_non_empty + tgt_non_empty >= th["min_escenarios_no_vacios"] and
                    tgt_non_empty >= th["min_dirigidos_no_vacios"],
                    "R4": rb >= th["tasa_borde_min"],
                    "R5": rp >= th["tasa_predicado_min"] and rg >= th["tasa_global_min"],
                    "R6": True,
                }
                report["casos"][r["id"]] = {
                    "acepta_s56": all(rules.values()), "reglas": rules, "r1": r1,
                    "escenarios_no_vacios": {"genericos": gen_non_empty, "dirigidos": tgt_non_empty},
                    "mutantes": {"total": len(mres), "equivalentes_probados": sum(
                        1 for x in mres if x["equivalente_probado"]), "borde": f"{rb:.2f} ({nb})",
                        "predicado": f"{rp:.2f} ({npred})", "global": f"{rg:.2f} ({ng})"},
                    "supervivientes_no_equivalentes": [x for x in mres if not x["distinguido"] and
                                                       not x["equivalente_probado"]],
                    "revision_independiente": "PENDIENTE_REVISION_INDEPENDIENTE", "certificado": False}
        finally:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
    report["aceptados_s56"] = sum(v["acepta_s56"] for v in report["casos"].values())
    report["certificados"] = 0
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cases", type=Path, required=True)
    p.add_argument("--fixtures-module", required=True)
    p.add_argument("--out", type=Path, default=OUT)
    a = p.parse_args()
    if a.out.exists():
        raise SystemExit("Reporte existente: no se sobrescribe")
    rep = run(a.cases, a.fixtures_module)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    with a.out.open("x", encoding="utf-8") as fh:
        json.dump(rep, fh, ensure_ascii=False, indent=2, default=str)
    print("aceptados S5/S6 v1:", rep["aceptados_s56"], "/", len(rep["casos"]), "| certificados: 0")
    for i, v in rep["casos"].items():
        print(i, "OK" if v["acepta_s56"] else "FALLA", v["reglas"], v["mutantes"], v["escenarios_no_vacios"],
              [(x["categoria"]) for x in v["supervivientes_no_equivalentes"]])


if __name__ == "__main__":
    main()
