#!/usr/bin/env python3
"""Validador de aceptación del benchmark de desarrollo dev_v2 (configs/benchmark_dev_v2_blueprint.json).

Entrada: JSONL con registros
  {"id": "BDEV2-0001", "family_id": "...", "request": {...}, "evidence": "...", "db_schema": "<M-Schema>",
   "sql": "...", "annotator": "...", "reviewer": "...", "sql_second_annotation": "... (opcional)"}

  ./venvQLoRA/bin/python src/data/validate_benchmark_dev_v2.py --cases <jsonl>            # comprobaciones offline
  XIYAN_LOCAL_PG_DSN=... ./venvQLoRA/bin/python src/data/validate_benchmark_dev_v2.py --cases <jsonl> --with-pg

No lee el test congelado. De la validación histórica solo calcula firmas para EXCLUIR coincidencias.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import sqlglot  # noqa: E402
from sqlglot import exp  # noqa: E402

from data.audit_contract_sql_consistency import (  # noqa: E402
    CORRECTO, Case, arg, audit_case, load_catalogs, load_staging, parse_prompt, parse_schema, read_jsonl,
    top_select,
)
from data.audit_structural_proposals_v20 import skeleton  # noqa: E402
from data.phase3_review_v20 import order_is_deterministic, validate_comparison  # noqa: E402

BLUEPRINT = ROOT / "configs/benchmark_dev_v2_blueprint.json"
VALIDATION_RAW = ROOT / "data/raw/xiyansql_v1.6.3/splits/validation_7_frozen.jsonl"
PROPOSALS = ROOT / "data/candidates/v2.0_structural_review/proposed_20.jsonl"
CONTRACT_KEYS = {"comparison", "conditions", "dimensions", "domain", "filters", "group_by", "intent", "limit",
                 "metrics", "order_by", "subject", "time"}
SQL_HINT = re.compile(r"\b(CTE|JOIN|COALESCE|GROUP BY|ORDER BY|HAVING|subquer\w*|subconsulta|"
                      r"common table expression)\b", re.I)
SQL_HINT_UPPER = re.compile(r"\bWITH\b")  # palabra clave SQL; 'with' en prosa no es pista
FIN_TABLES = {"journal_entry", "journal_entry_detail", "accounting_account", "sales_payment", "purchase_payment"}
COM_TABLES = {"sales_invoice", "sales_order", "order_item", "purchase_invoice", "purchase_order_item", "customer",
              "supplier", "dish"}


def signature(req: dict) -> tuple:
    return (req.get("subject"), req.get("intent"), tuple(sorted(req.get("metrics") or [])),
            tuple(sorted(req.get("conditions") or [])))


def structure_tags(sql: str, req: dict) -> set:
    ast = sqlglot.parse_one(sql, read="postgres")
    sel = top_select(ast)
    tables = {t.name for t in ast.find_all(exp.Table)}
    tags = {"PROYECCION"}
    if ast.find(exp.Join):
        tags.add("JOIN")
    left_is_null = any(j.args.get("side", "").upper() == "LEFT" for j in ast.find_all(exp.Join)) and any(
        isinstance(i.expression, exp.Null) and not isinstance(i.parent, exp.Not) for i in ast.find_all(exp.Is))
    not_exists = any(isinstance(e.parent, exp.Not) for e in ast.find_all(exp.Exists))
    if left_is_null or not_exists:
        tags.add("ANTI_JOIN")
    w = arg(ast, "with")
    if w is not None and len(w.expressions) >= 1:
        tags.add("CTE_MULTIETAPA")
    if ast.find(exp.Group):
        tags.add("GROUP_BY")
    if ast.find(exp.Having):
        tags.add("HAVING")
    if req.get("domain") == "cross_domain" or req.get("comparison"):
        tags.add("CROSS_SOURCE")
    if ast.find(exp.Is) or ast.find(exp.Coalesce) or ast.find(exp.Nullif):
        tags.add("NULL_COND")
    if arg(sel, "order") is not None and arg(sel, "limit") is not None:
        tags.add("ORDER_LIMIT")
    if req.get("time"):
        tags.add("TEMPORAL")
    if tables & FIN_TABLES:
        tags.add("FINANCIERO")
    if tables & COM_TABLES:
        tags.add("COMERCIAL")
    return tags


def _join_equivalent_by_constraint(join, sel, tables, fks) -> bool:
    """INNER<->LEFT es equivalente si el ON es hijo.fk = padre.id con fk NOT NULL y FK declarada."""
    on = join.args.get("on")
    if not isinstance(on, exp.EQ) or not all(isinstance(x, exp.Column) for x in (on.this, on.expression)):
        return False
    amap = {}
    for src in [arg(sel, "from").this] + [j.this for j in arg(sel, "joins") or []]:
        if isinstance(src, exp.Table):
            amap[src.alias_or_name] = src.name
    right = join.this.alias_or_name if isinstance(join.this, exp.Table) else None
    for child, parent in ((on.this, on.expression), (on.expression, on.this)):
        ct, pt = amap.get(child.table), amap.get(parent.table)
        if parent.table == right and parent.name == "id" and ct and pt and (ct, child.name, pt, "id") in fks:
            col = tables.get(ct).columns.get(child.name) if ct in tables else None
            if col is not None and not col.nullable:
                return True
    return False


def mutants(sql: str, limit: int = 8, schema_text: str | None = None, report: dict | None = None) -> list[str]:
    """Mutantes simples para medir el poder discriminante de los escenarios (estilo test suite).
    Con schema_text se omiten mutantes de JOIN demostrablemente equivalentes por restricciones (FK NOT NULL)."""
    base = sqlglot.parse_one(sql, read="postgres")
    out = []
    tables, fks = ({}, set())
    if schema_text:
        from evaluation.pg_equivalence.schema import parse_mschema
        tables, fks = parse_mschema(schema_text)

    def emit(ast):
        s = ast.sql(dialect="postgres")
        if s not in out and s != base.sql(dialect="postgres"):
            out.append(s)

    swaps = {exp.GTE: exp.GT, exp.GT: exp.GTE, exp.LT: exp.LTE, exp.LTE: exp.LT}
    for i, node in enumerate(list(base.find_all(*swaps))):
        m = base.copy()
        target = list(m.find_all(*swaps))[i]
        target.replace(swaps[type(target)](this=target.this.copy(), expression=target.expression.copy()))
        emit(m)
    for i, j in enumerate(list(base.find_all(exp.Join))):
        if j.args.get("on") is None:
            continue  # CROSS JOIN: la mutación de lado no tiene sentido
        owner = j.find_ancestor(exp.Select)
        if schema_text and _join_equivalent_by_constraint(j, owner, tables, fks):
            if report is not None:
                report["equivalentes_por_restriccion"] = report.get("equivalentes_por_restriccion", 0) + 1
            continue
        m = base.copy()
        jj = list(m.find_all(exp.Join))[i]
        jj.set("side", None if (jj.args.get("side") or "").upper() == "LEFT" else "LEFT")
        emit(m)
    for i, _ in enumerate(list(base.find_all(exp.Coalesce))):
        m = base.copy()
        c = list(m.find_all(exp.Coalesce))[i]
        c.replace(c.this.copy())
        emit(m)
    sel = top_select(base)
    where = arg(sel, "where")
    if where is not None and isinstance(where.this, exp.And):
        for side in ("this", "expression"):
            m = base.copy()
            wm = arg(top_select(m), "where")
            wm.set("this", getattr(wm.this, side).copy())
            emit(m)
    order = arg(sel, "order")
    if order is not None:
        m = base.copy()
        k = arg(top_select(m), "order").expressions[0]
        k.set("desc", not bool(k.args.get("desc")))
        emit(m)
    for i, _ in enumerate(list(base.find_all(exp.Sum))):
        m = base.copy()
        s = list(m.find_all(exp.Sum))[i]
        s.replace(exp.Avg(this=s.this.copy()))
        emit(m)
    return out[:limit]


def reference_sets():
    cat = load_catalogs()
    sk, sig = set(), set()
    for c in load_staging():
        sk.add(skeleton(c.sql))
        sig.add(signature(c.request))
    for r in read_jsonl(PROPOSALS):
        req, *_ = parse_prompt(r["messages"][0]["content"])
        sk.add(skeleton(r["messages"][1]["content"]))
        sig.add(signature(req))
    # Validación histórica: solo firmas para excluir (archivo crudo, sin imprimir contenido).
    for line in VALIDATION_RAW.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            sk.add(skeleton(r["sql"]))
            sig.add(signature(r["request"]))
    return cat, sk, sig


def check_case(rec: dict, cat, ref_sk: set, ref_sig: set, comp_types: set, audit_fn=None,
               identity_fn=None) -> dict:
    errs, req, sql = [], rec.get("request") or {}, rec.get("sql", "")
    if not re.fullmatch(r"BDEV2-\d{4}", rec.get("id", "")):
        errs.append("ID: formato BDEV2-NNNN")
    fam = rec.get("family_id", "")
    if not fam or fam.startswith(("LB-GOLD", "LB-V")):
        errs.append("ID: family_id ausente o derivado de familias existentes")
    if not rec.get("annotator") or rec.get("annotator") == rec.get("reviewer"):
        errs.append("ID: anotador y revisor deben existir y ser distintos")
    if set(req) != CONTRACT_KEYS:
        errs.append(f"C1: claves del contrato {sorted(set(req) ^ CONTRACT_KEYS)}")
    schema = parse_schema(rec.get("db_schema", ""))
    errs += [f"C1: {e}" for e in validate_comparison(req, schema, cat, comp_types)]
    for m in req.get("metrics") or []:
        if (cat.metrics.get(m) or {}).get("status") != "enabled":
            errs.append(f"C2: métrica no habilitada {m}")
    for c in req.get("conditions") or []:
        if req.get("subject") not in (cat.conditions.get(c) or {}).get("contexts", {}):
            errs.append(f"C3: condición sin definición para el sujeto: {c}")
    if req.get("limit") is not None and not req.get("order_by"):
        errs.append("C5: limit sin order_by")
    if SQL_HINT.search(rec.get("evidence", "")) or SQL_HINT_UPPER.search(rec.get("evidence", "")):
        errs.append("C6: evidence con pista SQL")
    try:
        stmts = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
        ok_sql = len(stmts) == 1 and isinstance(stmts[0], exp.Select)
    except Exception:  # noqa: BLE001
        ok_sql = False
    if not ok_sql:
        errs.append("S1: SQL no es un SELECT único analizable")
        return {"id": rec.get("id"), "errores": errs, "tags": []}
    case = Case(rec["id"], "bench", fam, "bench", req, rec.get("evidence", ""), schema, sql)
    for f in (audit_fn(case) if audit_fn else audit_case(case, cat)):
        if f.clasificacion != CORRECTO:
            errs.append(f"S2: {f.rule} {f.clasificacion}: {f.causa}")
    if identity_fn:
        for d, f in identity_fn(case):
            errs.append(f"S2: falta campo de identidad {f} de la dimensión {d}")
    if arg(top_select(sqlglot.parse_one(sql, read="postgres")), "limit") is not None and not order_is_deterministic(case):
        errs.append("S3: LIMIT sin desempate por PK")
    if skeleton(sql) in ref_sk:
        errs.append("NOVEDAD: esqueleto SQL ya presente en entrenamiento/propuestas/validación")
    if signature(req) in ref_sig:
        errs.append("NOVEDAD: firma de solicitud ya presente en entrenamiento/propuestas/validación")
    return {"id": rec["id"], "errores": errs, "tags": sorted(structure_tags(sql, req))}


def scale_quotas(quotas: dict, total: int, target: int) -> dict:
    """Largest remainder: conserva la proporción del blueprint para un piloto de tamaño `target`."""
    raw = {k: v * target / total for k, v in quotas.items()}
    out = {k: int(v) for k, v in raw.items()}
    for k in sorted(raw, key=lambda k: raw[k] - int(raw[k]), reverse=True)[: target - sum(out.values())]:
        out[k] += 1
    return out


def quota_report(records: list[dict], results: list[dict], blueprint: dict, target: int | None = None) -> dict:
    dom = Counter((r.get("request") or {}).get("domain") for r in records)
    intent = Counter((r.get("request") or {}).get("intent") for r in records)
    tags = Counter(t for x in results for t in x["tags"])
    fam = Counter(r.get("family_id") for r in records)
    total = blueprint["target_size"]
    tgt = target or total
    qd = scale_quotas(blueprint["quotas"]["domain"], total, tgt)
    qi = scale_quotas(blueprint["quotas"]["intent"], total, tgt)
    qs = {k: max(1, round(v * tgt / total)) for k, v in blueprint["structure_minimums"].items() if not k.startswith("_")}
    rep = {"tamano": len(records), "objetivo": tgt,
           "dominio": {k: (dom.get(k, 0), v) for k, v in qd.items()},
           "intent": {k: (intent.get(k, 0), v) for k, v in qi.items()},
           "estructura": {k: (tags.get(k, 0), v) for k, v in qs.items()},
           "familias_repetidas": [f for f, n in fam.items() if n > blueprint["max_cases_per_family"]]}
    rep["cumple_cuotas"] = (all(a == b for a, b in rep["dominio"].values()) and
                            all(a == b for a, b in rep["intent"].values()) and
                            all(a >= b for a, b in rep["estructura"].values()) and not rep["familias_repetidas"])
    return rep


def pg_checks(records: list[dict], dsn: str) -> dict:
    from evaluation.pg_equivalence.runner import assert_local_dsn, run_detailed
    assert_local_dsn(dsn)
    plan = []
    for r in records:
        plan.append({"id": f"{r['id']}::gold", "tipo_cambio": "NINGUNO", "sql_original": r["sql"],
                     "sql_propuesto": r["sql"], "schema_text": r["db_schema"], "order_keys": []})
        if r.get("sql_second_annotation"):
            plan.append({"id": f"{r['id']}::second", "tipo_cambio": "ESTILO", "sql_original": r["sql"],
                         "sql_propuesto": r["sql_second_annotation"], "schema_text": r["db_schema"], "order_keys": []})
        for i, m in enumerate(mutants(r["sql"], schema_text=r["db_schema"])):
            plan.append({"id": f"{r['id']}::mut{i}", "tipo_cambio": "SEMANTICA", "sql_original": r["sql"],
                         "sql_propuesto": m, "schema_text": r["db_schema"], "order_keys": []})
    res = run_detailed(plan, dsn)
    out = {}
    for r in records:
        g = res[f"{r['id']}::gold"]
        muts = [v for k, v in res.items() if k.startswith(f"{r['id']}::mut")]
        killed = sum(1 for v in muts if v["estado"] == "NO_EQUIVALENTE")
        errs = []
        if g["errores"]:
            errs.append(f"S4: errores {g['errores']}")
        if len(g["escenarios_con_filas"]) < 3:
            errs.append(f"S5: filas solo en {len(g['escenarios_con_filas'])} escenario(s)")
        if muts and killed / len(muts) < 0.8:
            errs.append(f"S6: mutantes distinguidos {killed}/{len(muts)}")
        sec = res.get(f"{r['id']}::second")
        if sec and sec["estado"] != "EQUIVALENTE_EN_ESCENARIOS":
            errs.append(f"S7: segunda anotación {sec['estado']}")
        out[r["id"]] = {"errores": errs, "mutantes": f"{killed}/{len(muts)}"}
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cases", type=Path, required=True)
    p.add_argument("--with-pg", action="store_true")
    p.add_argument("--policy", choices=("phase3", "phase4"), default="phase3",
                   help="phase4: catálogo candidato (identificadores P-DIM, P-ORD-2b, P-ORD-4)")
    p.add_argument("--target", type=int, help="tamaño objetivo para escalar cuotas (piloto)")
    a = p.parse_args()
    blueprint = json.loads(BLUEPRINT.read_text(encoding="utf-8"))
    records = [json.loads(l) for l in a.cases.read_text(encoding="utf-8").splitlines() if l.strip()]
    cat, ref_sk, ref_sig = reference_sets()
    pol = json.loads((ROOT / "configs/request_contract_v1.1_policies_draft.json").read_text(encoding="utf-8"))
    comp_types = set(pol["comparison_by_subject"].values())
    audit_fn = identity_fn = None
    if a.policy == "phase4":
        from data.phase4_v20 import audit4, load_catalogs_phase4, missing_identity
        cat, _, order_keys = load_catalogs_phase4()
        audit_fn = lambda c: audit4(c, cat, order_keys)  # noqa: E731
        identity_fn = lambda c: missing_identity(c, cat)  # noqa: E731
    results = [check_case(r, cat, ref_sk, ref_sig, comp_types, audit_fn, identity_fn) for r in records]
    if a.with_pg:
        pg = pg_checks(records, os.environ.get("XIYAN_LOCAL_PG_DSN", ""))
        for x in results:
            x["errores"] += pg[x["id"]]["errores"]
            x["mutantes"] = pg[x["id"]]["mutantes"]
    report = {"casos": results, "aceptados": sum(not x["errores"] for x in results),
              "politica": a.policy, "cuotas": quota_report(records, results, blueprint, a.target)}
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
