#!/usr/bin/env python3
"""XiYanSQL v2.0 — Fase 4: políticas candidatas, resolución de casos difíciles y pruebas en PostgreSQL aislado.

  --step candidates   resuelve los 400 registros con el catálogo candidato (offline, sin BD)
  --step pg           pruebas funcionales/equivalencia en PostgreSQL LOCAL (XIYAN_LOCAL_PG_DSN)
  --step classify     clasificación provisional de los 400 registros

Estados de cada ítem: APROBADA (P-ORD-1/P-ORD-2 aprobadas), PROPUESTA (decisión técnica propuesta, pendiente
de aprobación de negocio), BLOQUEADA (requiere una decisión de negocio genuina que no existe).
Ningún resultado sobre fixtures sintéticos constituye validación de negocio.
No modifica Gold, staging, validación ni test; no escribe datasets de entrenamiento.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import sqlglot  # noqa: E402
from sqlglot import exp  # noqa: E402

from data.audit_contract_sql_consistency import (  # noqa: E402
    AMBIGUO, ERROR, POLICIES, REVISION, STAGING, Case, Catalogs, arg, audit_case, cte_map, load_catalogs,
    load_staging, read_jsonl, resolve_expr, scope_tables, top_select,
)
from data.build_v20_reviewed_proposal import rebuild_prompt  # noqa: E402
from data.canonicalize_v20 import _key_provably_not_null, norm, output_override, sha  # noqa: E402
from data.phase3_review_v20 import (  # noqa: E402
    LINE_METRICS, METRIC_CASES, _split_top_commas, _top_level_positions, ast_order_transform, minimal_order_edit,
    order_is_deterministic, validate_comparison,
)

PH3_POL = ROOT / "configs/canonical_policies_v2.0_phase3.json"
PH3_EQ = ROOT / "audits/v2.0_phase3/equivalence_results_20261107T151935Z.json"
OUT_AUDIT = ROOT / "audits/v2.0_phase4"
OUT_DATA = ROOT / "data/candidates/v2.0_phase4"
APROBADA, PROPUESTA, BLOQUEADA = "APROBADA", "PROPUESTA", "BLOQUEADA"


# --------------------------------------------------------------------------- catálogo candidato

def load_catalogs_phase4():
    cat = load_catalogs()
    tiers = json.loads(PH3_POL.read_text(encoding="utf-8"))["policies"]["P-DIM"]["tiers"]
    identity = dict(cat.identity)
    for d, t in tiers.items():
        identity[d] = t["obligatorio"] + t["predeterminado"] + t.get("predeterminado_recomendado", [])
    metrics = dict(cat.metrics)
    for m, v in LINE_METRICS.items():
        metrics[m] = {**v, "id": m, "status": "enabled", "propuesta_fase4": True}
    order_keys = {d: (t["predeterminado"] or t["obligatorio"])[0] for d, t in tiers.items()}
    return Catalogs(metrics, cat.conditions, identity, cat.scalar_dims, cat.special_dims, cat.time_concepts), tiers, \
        order_keys


def audit4(case: Case, cat4, order_keys) -> list:
    """Auditoría con las políticas candidatas: elimina hallazgos que las propuestas resuelven por diseño."""
    ast = sqlglot.parse_one(case.sql, read="postgres")
    sel = top_select(ast)
    has_limit = arg(sel, "limit") is not None
    out = []
    for f in audit_case(case, cat4):
        if f.rule == "R04_ORDER_DESEMPATE" and has_limit and order_is_deterministic(case):
            order = arg(sel, "order")
            n = len(case.request.get("order_by") or [])
            extra = order.expressions[n:]
            if all(any(s.endswith(".id") for s in resolve_expr(k.this, sel, cte_map(ast), case.schema))
                   for k in extra):
                continue  # P-ORD-2b: desempate por PK con LIMIT
        if f.rule == "R02_ORDER_NO_COINCIDE" and "no define la columna de orden" in f.causa:
            if order_key_conforms(case, cat4, order_keys):
                continue  # P-ORD-4: clave derivada del catálogo por dimensión
        out.append(f)
    return out


def order_key_conforms(case: Case, cat4, order_keys) -> bool:
    ast = sqlglot.parse_one(case.sql, read="postgres")
    sel = top_select(ast)
    order = arg(sel, "order")
    if order is None:
        return False
    for i, ob in enumerate(case.request.get("order_by") or []):
        d = ob.get("field")
        if d in order_keys and i < len(order.expressions):
            srcs = resolve_expr(order.expressions[i].this, sel, cte_map(ast), case.schema)
            if srcs != {order_keys[d]}:
                return False
    return True


def missing_identity(case: Case, cat4) -> list[tuple[str, str]]:
    if output_override(case.id):
        return []
    ast = sqlglot.parse_one(case.sql, read="postgres")
    sel = top_select(ast)
    srcs = set()
    for p in sel.expressions:
        srcs |= resolve_expr(p, sel, cte_map(ast), case.schema)
    out = []
    for d in case.request.get("dimensions") or []:
        if d in cat4.special_dims or d in cat4.scalar_dims:
            continue
        for f in cat4.identity.get(d, []):
            if f not in srcs:
                out.append((d, f))
    return out


# --------------------------------------------------------------------------- ediciones textuales mínimas

def _main_select_span(s: str):
    sels = _top_level_positions(s, "SELECT")
    if not sels:
        return None
    start = sels[-1] + len("SELECT")
    m = re.match(r"\s+DISTINCT\b", s[start:], re.I)
    if m:
        start += m.end()
    froms = [p for p in _top_level_positions(s, "FROM") if p > start]
    return (start, froms[0]) if froms else None


def edit_add_columns(sql: str, additions: list[tuple[str, str, str | None]], identity_cols=None) -> str:
    """additions: (alias_tabla, columna, alias_salida|None). Se insertan tras el último campo de identidad
    existente de esa tabla (o tras su primer ítem; o al final)."""
    s = sql.strip().rstrip(";")
    span = _main_select_span(s)
    items = _split_top_commas(s[span[0]:span[1]])
    identity_cols = identity_cols or {}
    for t_alias, col, out_alias in additions:
        text = f"{t_alias}.{col}" + (f" AS {out_alias}" if out_alias else "")
        ids = identity_cols.get(t_alias, set())
        pos = None
        for i, it in enumerate(items):
            m = re.match(rf"^\s*{re.escape(t_alias)}\.(\w+)\b", it)
            if m and m.group(1) in ids:
                pos = i + 1
        if pos is None:
            pos = next((i + 1 for i, it in enumerate(items) if re.search(rf"\b{re.escape(t_alias)}\.", it)),
                       len(items))
        items.insert(pos, text)
    return s[:span[0]] + " " + ", ".join(items) + " " + s[span[1]:] + ";"


def edit_alias(sql: str, renames: dict[str, str]) -> str:
    """renames: {texto_item_original: alias_nuevo}; solo ítems sin alias o con alias distinto."""
    s = sql.strip().rstrip(";")
    span = _main_select_span(s)
    items = _split_top_commas(s[span[0]:span[1]])
    new = []
    for it in items:
        base = re.sub(r"\s+AS\s+\w+$", "", it, flags=re.I).strip()
        new.append(f"{base} AS {renames[base]}" if base in renames else it)
    return s[:span[0]] + " " + ", ".join(new) + " " + s[span[1]:] + ";"


def edit_pk_tiebreak(sql: str, n_keep: int, pk_expr: str) -> str | None:
    s = sql.strip().rstrip(";")
    obs = _top_level_positions(s, "ORDER BY")
    lims = _top_level_positions(s, "LIMIT")
    if not obs or not lims or lims[-1] < obs[-1]:
        return None
    keys = _split_top_commas(s[obs[-1] + len("ORDER BY"):lims[-1]])
    keys = keys[:max(1, n_keep)] + [f"{pk_expr} ASC"]
    return s[:obs[-1]] + "ORDER BY " + ", ".join(keys) + " " + s[lims[-1]:] + ";"


def edit_remove_nulls(sql: str) -> str | None:
    s = sql.strip().rstrip(";")
    obs = _top_level_positions(s, "ORDER BY")
    if not obs:
        return None
    tail = re.sub(r"\s+NULLS\s+(FIRST|LAST)\b", "", s[obs[-1]:], flags=re.I)
    return s[:obs[-1]] + tail + ";"


def _norm_no_nulls(sql: str) -> str:
    return re.sub(r" NULLS (FIRST|LAST)", "", norm(sqlglot.parse_one(sql, read="postgres")))


# --------------------------------------------------------------------------- resolución por registro

@dataclass
class Item:
    policy: str
    estado: str
    motivo: str
    accion: str = ""


@dataclass
class Resolution:
    id: str
    items: list = field(default_factory=list)
    steps: list = field(default_factory=list)       # (tipo, descripcion, sql_anterior, sql_nuevo)
    request_candidato: dict | None = None
    contract_changes: list = field(default_factory=list)
    ast_ok: bool = True

    @property
    def sql_final(self):
        return self.steps[-1][3] if self.steps else None


def derive_comparison(req: dict, cat) -> dict | None:
    pol = json.loads(POLICIES.read_text(encoding="utf-8"))
    ctype = pol["comparison_by_subject"].get(req.get("subject"))
    src_to_metric = {m["source"]: mid for mid, m in cat.metrics.items() if isinstance(m.get("source"), str)}
    metrics = req.get("metrics") or []
    computed = [m for m in metrics if (cat.metrics.get(m) or {}).get("aggregation") == "computed"]
    ops = []
    for m in computed:
        for s in re.findall(r"[a-z_]+\.[a-z_]+", cat.metrics[m]["source"]):
            if src_to_metric.get(s) in metrics:
                ops.append(src_to_metric[s])
    ops = list(dict.fromkeys(ops)) if computed else list(metrics)
    return {"metrics": ops, "type": ctype} if ctype and len(ops) >= 2 else None


def resolve(case: Case, cat4, order_keys, nullable: dict) -> Resolution:
    res = Resolution(case.id)
    req = json.loads(json.dumps(case.request))
    ast = sqlglot.parse_one(case.sql, read="postgres")
    sel = top_select(ast)
    tables = scope_tables(sel)
    has_limit = arg(sel, "limit") is not None
    intent = req.get("intent")
    n_req = len(req.get("order_by") or [])
    root = case.id.split("-TMP-")[0]
    fs = audit_case(case, cat4)
    rules = defaultdict(list)
    for f in fs:
        rules[f.rule].append(f)
    cur = case.sql.strip()

    def step(tipo, desc, new_sql, check):
        nonlocal cur
        if new_sql is None or not check(new_sql):
            res.ast_ok = False
            res.items.append(Item("TECNICO", BLOQUEADA, f"Edición mínima no verificable: {desc}"))
            return
        res.steps.append((tipo, desc, cur, new_sql))
        cur = new_sql

    # ---- P-ORD-1 / P-ORD-2 (aprobadas) y excepciones
    if rules.get("R01_ORDER_NO_SOLICITADO") and not has_limit and intent != "timeseries":
        res.items.append(Item("P-ORD-1", APROBADA, "ORDER BY no solicitado", "eliminar (edición mínima)"))
        step("ORDEN_PRESENTACION", "P-ORD-1", minimal_order_edit(cur, 0),
             lambda s: norm(sqlglot.parse_one(s, read="postgres")) == norm(ast_order_transform(cur, 0)))
    elif rules.get("R01_ORDER_NO_SOLICITADO") and intent == "timeseries":
        key = arg(sel, "order").expressions[0]
        field_name = (req.get("dimensions") or [None])[0]
        req["order_by"] = [{"direction": "desc" if key.args.get("desc") else "asc", "field": field_name}]
        res.contract_changes.append({"campo": "order_by", "despues": req["order_by"], "politica": "P-ORD-1"})
        res.items.append(Item("P-ORD-1", PROPUESTA, "Serie temporal con order_by=[]", "declarar orden cronológico"))
    if rules.get("R04_ORDER_DESEMPATE") and not has_limit:
        res.items.append(Item("P-ORD-2", APROBADA, "Desempate no solicitado sin LIMIT", "truncar (edición mínima)"))
        step("ORDEN_PRESENTACION", "P-ORD-2", minimal_order_edit(cur, n_req),
             lambda s: norm(sqlglot.parse_one(s, read="postgres")) == norm(ast_order_transform(cur, n_req)))
    if rules.get("R05_NULLS_ORDER"):
        if all(_key_provably_not_null(k.this, sel) for k in arg(sel, "order").expressions[:1]):
            res.items.append(Item("P-ORD-3", PROPUESTA, "NULLS sin efecto demostrable", "eliminar NULLS"))
            step("ORDEN_PRESENTACION", "P-ORD-3", edit_remove_nulls(cur),
                 lambda s: _norm_no_nulls(s) == _norm_no_nulls(cur))
        else:
            res.items.append(Item("P-ORD-3", BLOQUEADA, "NULLS con clave posiblemente nula"))
    # ---- contrato: campo de orden inexistente (0051/0057) y LIMIT con order_by=[] (0068)
    for f in rules.get("R02_ORDER_NO_COINCIDE", []):
        if "no es métrica, dimensión ni campo conocido" in f.causa:
            for i, ob in enumerate(req["order_by"]):
                k = arg(sel, "order").expressions[i].this
                alias = next((p.alias_or_name for p in sel.expressions
                              if p.alias_or_name in req["metrics"] and (
                                  (isinstance(k, exp.Column) and not k.table and k.name == p.alias_or_name)
                                  or norm(p.this if isinstance(p, exp.Alias) else p) == norm(k))), None)
                if ob["field"] not in req["metrics"] and alias:
                    res.contract_changes.append({"campo": f"order_by[{i}].field", "antes": ob["field"],
                                                 "despues": alias, "politica": "CFIX"})
                    ob["field"] = alias
            res.items.append(Item("CFIX", PROPUESTA, "order_by con campo inexistente", "corregir el campo"))
        elif "no define la columna de orden" in f.causa:
            st = PROPUESTA if order_key_conforms(case, cat4, order_keys) else BLOQUEADA
            res.items.append(Item("P-ORD-4", st, "Orden por dimensión de entidad",
                                  "clave del catálogo por dimensión" if st == PROPUESTA else "sin clave válida"))
    if has_limit and not req.get("order_by") and arg(sel, "order") is not None:
        k = arg(sel, "order").expressions[0]
        alias = k.this.name if isinstance(k.this, exp.Column) and not k.this.table else None
        if alias in (req.get("metrics") or []):
            req["order_by"] = [{"direction": "desc" if k.args.get("desc") else "asc", "field": alias}]
            res.contract_changes.append({"campo": "order_by", "despues": req["order_by"], "politica": "P-ORD-1"})
            res.items.append(Item("P-ORD-1", PROPUESTA, "Ranking con LIMIT y order_by=[]", "declarar order_by"))
        else:
            res.items.append(Item("P-ORD-1", BLOQUEADA, "LIMIT sin orden derivable"))
    # ---- P-COMP
    for f in rules.get("R18_CONTRATO", []):
        if "comparison=null" in f.causa:
            comp = derive_comparison(req, cat4)
            if comp:
                req["comparison"] = comp
                res.contract_changes.append({"campo": "comparison", "despues": comp, "politica": "P-COMP"})
                res.items.append(Item("P-COMP", PROPUESTA, "comparison=null", f"tipo {comp['type']}"))
            else:
                res.items.append(Item("P-COMP", BLOQUEADA, "Sin tipo de comparación en el catálogo"))
        else:
            res.items.append(Item("P-MET", BLOQUEADA, f.causa))
    # ---- P-METRIC (5 casos revisados) / otros
    metric_case = root in METRIC_CASES
    if metric_case and (rules.get("R07_METRICA_NO_PROYECTADA") or rules.get("R09_AGREGACION")):
        mapping = {"total_debit": "line_debit", "total_credit": "line_credit"}
        req["metrics"] = [mapping.get(m, m) for m in req["metrics"]]
        for flt in req.get("filters") or []:
            if flt.get("field") in ("debit", "credit"):
                flt["field"] = "line_" + flt["field"]
        if req.get("subject") == "accounting_account":
            req["subject"] = "journal_entry_detail"
            res.contract_changes.append({"campo": "subject", "despues": "journal_entry_detail", "politica": "P-METRIC"})
        res.contract_changes.append({"campo": "metrics", "despues": req["metrics"], "politica": "P-METRIC"})
        res.items.append(Item("P-METRIC", PROPUESTA, "Métrica agregada devuelta por línea", "line_debit/line_credit"))
        renames = {}
        for p in top_select(sqlglot.parse_one(cur, read="postgres")).expressions:
            src = resolve_expr(p, sel, cte_map(ast), case.schema)
            inner = p.this if isinstance(p, exp.Alias) else p
            if src == {"journal_entry_detail.debit"}:
                renames[inner.sql(dialect="postgres")] = "line_debit"
            elif src == {"journal_entry_detail.credit"}:
                renames[inner.sql(dialect="postgres")] = "line_credit"
        new = edit_alias(cur, renames)

        def chk(s, before=cur):
            a = top_select(sqlglot.parse_one(before, read="postgres"))
            b = top_select(sqlglot.parse_one(s, read="postgres"))
            return [norm(x.this if isinstance(x, exp.Alias) else x) for x in a.expressions] == \
                [norm(x.this if isinstance(x, exp.Alias) else x) for x in b.expressions] and \
                {"line_debit", "line_credit"} <= {x.alias_or_name for x in b.expressions}
        step("RENOMBRADO", "P-METRIC alias", new, chk)
    else:
        for f in rules.get("R07_METRICA_NO_PROYECTADA", []) + rules.get("R09_AGREGACION", []):
            if f.clasificacion in (AMBIGUO, REVISION):
                res.items.append(Item("P-METRIC", BLOQUEADA, f.causa))
    # ---- P-NULL
    for f in rules.get("R10_COALESCE", []):
        if f.clasificacion == ERROR:
            res.items.append(Item("P-NULL", BLOQUEADA, f.causa))
            continue
        cols = set()
        for c in ast.find_all(exp.Coalesce):
            for agg in c.find_all(exp.AggFunc):
                cols |= resolve_expr(agg, sel, cte_map(ast), case.schema)
            for col in c.find_all(exp.Column):
                cols |= resolve_expr(col, sel, cte_map(ast), case.schema)
        nn = cols and all(nullable.get(s) is False for s in cols)
        res.items.append(Item("P-NULL", PROPUESTA if nn else BLOQUEADA, f.causa,
                              "suma de importes NOT NULL: 0 = sin movimientos" if nn else "columna anulable o no resuelta"))
    # ---- P-DIM opcionales / P-ATTR
    for f in rules.get("R08_COLUMNA_NO_JUSTIFICADA", []):
        if f.clasificacion == AMBIGUO and f.naturaleza == "PROYECCION":
            res.items.append(Item("P-DIM-OPC", BLOQUEADA, f.causa, "decidir conservación de atributos opcionales"))
        elif f.clasificacion == AMBIGUO and "identidad del sujeto" in f.causa:
            pass
        elif f.clasificacion in (AMBIGUO, REVISION):
            res.items.append(Item("P-ATTR", BLOQUEADA, f.causa))
    # ---- P-DIM: identificadores faltantes
    miss = missing_identity(Case(**{**case.__dict__, "sql": cur}), cat4)
    if miss:
        cur_sel = top_select(sqlglot.parse_one(cur, read="postgres"))
        cur_tables = scope_tables(cur_sel)
        group = arg(cur_sel, "group")
        names = {p.alias_or_name for p in cur_sel.expressions}
        adds, blocked = [], []
        scalar_agg = group is None and any(p.find(exp.AggFunc) for p in cur_sel.expressions)
        id_cols = defaultdict(set)
        for d, f in miss:
            t, c = f.split(".")
            alias = next((a for a, tt in cur_tables.items() if tt == t), None)
            pk_grouped = group is None or any(isinstance(g, exp.Column) and g.name == "id" and
                                               cur_tables.get(g.table) == t for g in group.expressions)
            if alias is None or not pk_grouped or scalar_agg or cur_sel.args.get("distinct"):
                blocked.append(f)
                continue
            out_alias = f"{t}_{c}" if c in names else None
            names.add(out_alias or c)
            adds.append((alias, c, out_alias))
            id_cols[alias] |= {x.split(".")[1] for x in cat4.identity.get(d, [])}
        if blocked:
            why = "agregado escalar: añadir identidad exige GROUP BY (cambio semántico)" if scalar_agg else \
                "tabla fuera del SELECT externo o sin PK agrupada"
            res.items.append(Item("P-DIM", BLOQUEADA, f"Identidad no añadible ({why}): {blocked}"))
        if adds:
            res.items.append(Item("P-DIM", PROPUESTA, f"Faltan {len(adds)} campo(s) de identidad",
                                  ", ".join(f"{a}.{c}" for a, c, _ in adds)))
            new = edit_add_columns(cur, adds, id_cols)

            def chk(s, before=cur, adds=adds):
                a = [norm(x) for x in top_select(sqlglot.parse_one(before, read="postgres")).expressions]
                b = [norm(x) for x in top_select(sqlglot.parse_one(s, read="postgres")).expressions]
                it = iter(b)
                rest_a = sqlglot.parse_one(before, read="postgres")
                rest_b = sqlglot.parse_one(s, read="postgres")
                top_select(rest_a).set("expressions", [])
                top_select(rest_b).set("expressions", [])
                return all(any(x == y for y in it) for x in a) and len(b) == len(a) + len(adds) and \
                    norm(rest_a) == norm(rest_b)
            step("ESQUEMA_AMPLIACION", "P-DIM identidad", new, chk)
    # ---- P-ORD-2b: rankings con LIMIT no deterministas
    if has_limit and not order_is_deterministic(case):
        dims = req.get("dimensions") or []
        table = (cat4.identity.get(dims[0]) or [None])[0].split(".")[0] if dims and cat4.identity.get(dims[0]) else None
        cur_tables = scope_tables(top_select(sqlglot.parse_one(cur, read="postgres")))
        alias = next((a for a, t in cur_tables.items() if t == table), None)
        if alias:
            n_keep = len(req.get("order_by") or [])
            new = edit_pk_tiebreak(cur, n_keep, f"{alias}.id")

            def chk(s, before=cur, n_keep=n_keep, alias=alias):
                exp_ast = sqlglot.parse_one(before, read="postgres")
                o = arg(top_select(exp_ast), "order")
                o.set("expressions", o.expressions[:max(1, n_keep)] +
                      [exp.Ordered(this=exp.column("id", table=alias), desc=False)])
                return norm(sqlglot.parse_one(s, read="postgres")) == norm(exp_ast)
            res.items.append(Item("P-ORD-2b", PROPUESTA, "LIMIT sin desempate por PK", f"desempate {alias}.id"))
            step("DESEMPATE_PK", "P-ORD-2b", new, chk)
        else:
            res.items.append(Item("P-ORD-2b", BLOQUEADA, "No se identifica la entidad ordenada"))
    # ---- verificación del contrato candidato con la auditoría candidata
    if req != case.request:
        res.request_candidato = req
        after = audit4(Case(**{**case.__dict__, "request": req, "sql": cur}), cat4, order_keys)
        rest = [f for f in after if f.clasificacion in (ERROR,)]
        if rest:
            res.items.append(Item("TECNICO", BLOQUEADA, "El contrato candidato introduce errores: "
                                  + "; ".join(f.causa for f in rest)))
    return res


def nullable_map(prompt: str) -> dict:
    from evaluation.pg_equivalence.schema import parse_mschema
    tables, _ = parse_mschema(prompt)
    return {f"{t}.{c}": col.nullable for t, tb in tables.items() for c, col in tb.columns.items()}


# --------------------------------------------------------------------------- pasos

def step_candidates():
    if OUT_DATA.exists() or OUT_AUDIT.exists():
        raise SystemExit("Salidas de Fase 4 existentes: no se sobrescriben")
    cat4, tiers, order_keys = load_catalogs_phase4()
    staging = load_staging()
    raw = {r["id"]: r for r in read_jsonl(STAGING)}
    out, plan = [], []
    for c in staging:
        prompt = raw[c.id]["messages"][0]["content"]
        r = resolve(c, cat4, order_keys, nullable_map(prompt))
        rec = {"id": c.id, "familia": c.family, "items": [i.__dict__ for i in r.items],
               "pasos": [{"tipo": t, "descripcion": d, "sha_antes": sha(a), "sha_despues": sha(b)}
                         for t, d, a, b in r.steps],
               "sql_original": c.sql.strip(), "sql_candidato": r.sql_final,
               "request_candidato": r.request_candidato, "cambios_contrato": r.contract_changes,
               "prompt_candidato": rebuild_prompt(prompt, c.request, r.request_candidato)
               if r.request_candidato else None, "ast_ok": r.ast_ok}
        out.append(rec)
        for i, (t, d, a, b) in enumerate(r.steps):
            plan.append({"id": f"{c.id}::{i}:{d}", "tipo_cambio": t, "sql_original": a, "sql_propuesto": b,
                         "order_keys": [], "schema_text": prompt,
                         "order_fields": [o["field"] for o in (r.request_candidato or c.request).get("order_by") or []]})
    OUT_AUDIT.mkdir(parents=True)
    OUT_DATA.mkdir(parents=True)
    _dump(OUT_DATA / "resolutions_400.jsonl", out)
    _dump(OUT_DATA / "step_plan.jsonl", plan)
    cnt = Counter((i["policy"], i["estado"]) for r in out for i in r["items"])
    print("ítems por política/estado:", dict(sorted(cnt.items())))
    print("pasos:", Counter(p["tipo_cambio"] for p in plan), "| AST no verificable:",
          [r["id"] for r in out if not r["ast_ok"]])


def step_pg():
    """Pasos encadenados en PostgreSQL local + aserciones de saldo + determinismo P-ORD-2b."""
    import psycopg
    from evaluation.pg_equivalence.assertions import (
        check_expected, fill_rows, key_values, load, same_sequence,
    )
    from evaluation.pg_equivalence.runner import _query, assert_local_dsn, run_detailed
    from evaluation.pg_equivalence.scenarios import generate, harvest_literals
    from evaluation.pg_equivalence.schema import merge_schemas, to_ddl
    dsn = os.environ.get("XIYAN_LOCAL_PG_DSN", "")
    assert_local_dsn(dsn)
    plan = [json.loads(l) for l in (OUT_DATA / "step_plan.jsonl").read_text(encoding="utf-8").splitlines()]
    normal = [p for p in plan if p["tipo_cambio"] != "DESEMPATE_PK"]
    pk = [p for p in plan if p["tipo_cambio"] == "DESEMPATE_PK"]
    results = {"pasos": run_detailed(normal, dsn) if normal else {}}
    # determinismo y "diferencias solo en empates"
    raw = read_jsonl(STAGING)
    tables, fks = merge_schemas(r["messages"][0]["content"] for r in raw)
    lits, dates = harvest_literals([r["messages"][1]["content"] for r in raw])
    det = {}
    import secrets
    schema = f"xiyan_eq_{secrets.token_hex(4)}"
    with psycopg.connect(dsn, autocommit=True) as conn:
        try:
            for stmt in to_ddl(tables, fks, schema):
                conn.execute(stmt)
            for sc in ("ties", "dense", "base"):
                data = generate(tables, fks, sc, lits, dates)
                for p in pk:
                    seqs = {}
                    for rev in (False, True):
                        load(conn, schema, tables, fks, data, reverse=rev)
                        seqs[rev] = (_query(conn, schema, p["sql_original"]), _query(conn, schema, p["sql_propuesto"]))
                    (oc, o1), (nc, n1) = seqs[False]
                    (_, o2), (_, n2) = seqs[True]
                    d = det.setdefault(p["id"], {})
                    d[sc] = {"candidato_determinista": same_sequence(n1, n2),
                             "original_estable_al_invertir": same_sequence(o1, o2),
                             "mismos_valores_de_orden": key_values(oc, o1, p["order_fields"]) ==
                             key_values(nc, n1, p["order_fields"]),
                             "filas_identicas": same_sequence(o1, n1), "n": len(n1)}
            # aserciones independientes para saldo_cuenta
            saldo = {}
            for r in raw:
                if not r["id"].startswith("LB-V183-SALDO"):
                    continue
                req = json.loads(re.findall(r"〖用户问题〗\n(\{[^\n]+\})", r["messages"][0]["content"])[-1])
                fx, expected = saldo_fixture(req)
                load(conn, schema, tables, fks, fill_rows(tables, fks, fx))
                cols, rows = _query(conn, schema, r["messages"][1]["content"])
                saldo[r["id"]] = check_expected(cols, rows, ["account_code", "account_type", "total_debit",
                                                             "total_credit"], expected, ordered=False)
        finally:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
    results["desempate_pk"] = det
    results["saldo_aserciones"] = saldo
    _json(OUT_AUDIT / "pg_results_phase4.json", results)
    print("pasos:", Counter(v["estado"] for v in results["pasos"].values()))
    print("P-ORD-2b candidato determinista en todos los escenarios:",
          sum(all(x["candidato_determinista"] for x in v.values()) for v in det.values()), "/", len(det))
    print("saldo OK:", sum(v["ok"] for v in saldo.values()), "/", len(saldo))


def saldo_fixture(req: dict):
    """Fixture dirigido para saldo_cuenta y resultado esperado calculado en Python (independiente del SQL)."""
    from datetime import date, timedelta
    from decimal import Decimal as D
    code = next(f["value"] for f in req["filters"] if f["field"] == "account_code")
    start = date.fromisoformat(req["time"]["start"])
    end = date.fromisoformat(req["time"]["end_exclusive"])
    accounts = [{"id": 1, "code": str(code), "name": "Cuenta objetivo", "type": "ACTIVO", "active": True},
                {"id": 2, "code": "ZZ99", "name": "Otra cuenta", "type": "PASIVO", "active": True}]
    entries = [{"id": 1, "entry_date": start, "status": True, "code": "E1", "book": "B", "description": "d"},
               {"id": 2, "entry_date": end - timedelta(days=1), "status": True, "code": "E2", "book": "B",
                "description": "d"},
               {"id": 3, "entry_date": end, "status": True, "code": "E3", "book": "B", "description": "d"},
               {"id": 4, "entry_date": start - timedelta(days=1), "status": True, "code": "E4", "book": "B",
                "description": "d"}]
    lines = [(1, 1, D("100.00"), D("0.00")), (1, 2, D("0.00"), D("100.00")), (2, 1, D("25.50"), D("10.00")),
             (3, 1, D("999.00"), D("0.00")), (4, 1, D("0.00"), D("777.00")), (2, 1, D("0.00"), D("0.00"))]
    details = [{"id": i, "entry_id": e, "account_id": a, "debit": dr, "credit": cr}
               for i, (e, a, dr, cr) in enumerate(lines, 1)]
    inside = {e["id"] for e in entries if start <= e["entry_date"] < end}
    sel = [d for d in details if d["account_id"] == 1 and d["entry_id"] in inside]
    expected = [(str(code), "ACTIVO", sum(d["debit"] for d in sel), sum(d["credit"] for d in sel))]
    return {"accounting_account": accounts, "journal_entry": entries, "journal_entry_detail": details}, expected


def step_classify():
    res = [json.loads(l) for l in (OUT_DATA / "resolutions_400.jsonl").read_text(encoding="utf-8").splitlines()]
    pg = json.loads((OUT_AUDIT / "pg_results_phase4.json").read_text(encoding="utf-8"))
    eq3 = json.loads(PH3_EQ.read_text(encoding="utf-8"))
    rows, groups = [], defaultdict(list)
    for r in res:
        states = {i["estado"] for i in r["items"]}
        step_ids = [k for k in list(pg["pasos"]) + list(pg["desempate_pk"]) if k.split("::")[0] == r["id"]]
        tests_ok = True
        detail = []
        for k in step_ids:
            if k in pg["pasos"]:
                st = pg["pasos"][k]["estado"]
                detail.append(f"{k.split('::')[1]}={st}")
                tests_ok &= st == "EQUIVALENTE_EN_ESCENARIOS"
            else:
                d = pg["desempate_pk"][k]
                ok = all(x["candidato_determinista"] and x["mismos_valores_de_orden"] for x in d.values())
                detail.append(f"{k.split('::')[1]}={'DETERMINISTA_DIF_SOLO_EMPATES' if ok else 'FALLO'}")
                tests_ok &= ok
        saldo = pg["saldo_aserciones"].get(r["id"])
        rows_seen = len((eq3.get(r["id"]) or {}).get("escenarios_con_filas", []))
        if BLOQUEADA in states:
            g = "3B_BLOQUEADO_DECISION_NEGOCIO"
        elif not r["ast_ok"] or not tests_ok:
            g = "3C_PRUEBA_FALLIDA_O_INCOMPLETA"
        elif PROPUESTA in states:
            g = "3A_CANDIDATO_POLITICA_PROPUESTA_PROBADO"
        elif APROBADA in states:
            g = "2_TRANSFORMACION_APROBADA_EQUIVALENTE"
        elif rows_seen or (saldo and saldo["ok"]):
            g = "1_VERIFICADO_SIN_CAMBIOS"
        else:
            g = "3C_PRUEBA_FALLIDA_O_INCOMPLETA"
        rows.append({"id": r["id"], "grupo": g,
                     "politicas": ";".join(sorted({f"{i['policy']}:{i['estado']}" for i in r["items"]})),
                     "pruebas": " | ".join(detail) + (f" | saldo_assert={'OK' if saldo['ok'] else 'FALLO'}"
                                                      if saldo else ""),
                     "cambia_contrato": "SI" if r["request_candidato"] else "NO",
                     "sha256_sql_original": sha(r["sql_original"]),
                     "sha256_sql_candidato": sha(r["sql_candidato"]) if r["sql_candidato"] else "",
                     "aprobacion_negocio": "NO_OTORGADA" if PROPUESTA in states or BLOQUEADA in states else "N/A"})
        groups[g].append(r)
    out = OUT_AUDIT / "classification_400_phase4.csv"
    with out.open("x", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    for g, recs in groups.items():
        _dump(OUT_DATA / f"group_{g}.jsonl", recs)
    summ = Counter(r["grupo"] for r in rows)
    origin = Counter((("saldo" if r["id"].startswith("LB-V183") else "variante" if "-TMP-" in r["id"] else "gold"),
                      r["grupo"]) for r in rows)
    manifest = {"version": "v2.0_phase4_provisional", "no_es_dataset_de_entrenamiento": True,
                "aprobaciones_de_negocio_otorgadas": [], "grupos": dict(summ),
                "por_origen": {f"{a}|{b}": n for (a, b), n in sorted(origin.items())},
                "entradas_sha256": {str(p.relative_to(ROOT)): _fhash(p) for p in (STAGING, PH3_POL, PH3_EQ)},
                "salidas_sha256": {str(p.relative_to(ROOT)): _fhash(p) for p in
                                   sorted(list(OUT_DATA.glob("*.jsonl")) + list(OUT_AUDIT.glob("*")))}}
    _json(OUT_DATA / "manifest_phase4.json", manifest)
    print(json.dumps({"grupos": dict(summ), "por_origen": manifest["por_origen"]}, ensure_ascii=False, indent=1))


def _fhash(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _dump(path: Path, rows):
    with path.open("x", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")


def _json(path: Path, obj):
    with path.open("x", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2, default=str)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--step", choices=("candidates", "pg", "classify"), required=True)
    a = p.parse_args()
    {"candidates": step_candidates, "pg": step_pg, "classify": step_classify}[a.step]()


if __name__ == "__main__":
    main()
