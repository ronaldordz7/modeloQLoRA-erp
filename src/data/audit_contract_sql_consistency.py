#!/usr/bin/env python3
"""Auditoría de consistencia contrato JSON <-> SQL Gold (XiYanSQL v2.0, fase 1).

Solo lectura sobre datasets: no modifica Gold, staging, adaptadores ni métricas.
No lee validation/test congelados, no conecta a PostgreSQL ni al ERP.

Fuentes de reglas (todas dentro del proyecto):
- request (contrato v1.0) y evidence (〖参考信息〗) de cada caso.
- data/raw/xiyansql_v1.6.3/rules/metrics_catalog_v0.3.json
- configs/condition_catalog_v1.1_draft.json
- configs/request_contract_v1.1_policies_draft.json (principio de proyección
  aprobado por el usuario; columnas por dimensión pendientes de revisión).

Clasificación por hallazgo y por caso (el caso toma el hallazgo más grave):
  ERROR_CONFIRMADO > REQUIERE_REVISION > CONTRATO_AMBIGUO > CORRECTO
Naturaleza del hallazgo:
  SEMANTICA   cambia filas o valores del resultado.
  PROYECCION  cambia columnas devueltas frente a una regla aprobada.
  CONTRATO    el contrato no define la conducta, o es internamente incompleto.
  ESTILO      diferencia sintáctica equivalente (no cambia el resultado).

Los reportes no incluyen SQL, valores de filtros, importes ni credenciales.
El archivo de correcciones sugeridas sí contiene SQL (necesario para aplicarlo)
y se guarda junto a los candidatos de datos, nunca sobre los originales.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import sqlglot
from sqlglot import exp

AUDITOR_VERSION = "1.1"  # 1.1: columnas justificadas por order_by vía time_concepts (P-ATTR)
ROOT = Path(__file__).resolve().parents[2]
RAW_GOLD = ROOT / "data/raw/xiyansql_v1.6.3/splits/train_100.jsonl"
STAGING = ROOT / "data/processed/v2.0_safe_base_400/train_xiyansql.jsonl"
PROVENANCE = ROOT / "audits/v2.0/provenance_400.csv"
METRICS_CATALOG = ROOT / "data/raw/xiyansql_v1.6.3/rules/metrics_catalog_v0.3.json"
CONDITION_CATALOG = ROOT / "configs/condition_catalog_v1.1_draft.json"
POLICIES = ROOT / "configs/request_contract_v1.1_policies_draft.json"
OUT_AUDIT = ROOT / "audits/v2.0_consistency"
OUT_FIXES = ROOT / "data/candidates/v2.0_consistency_fixes"
FORBIDDEN_INPUTS = ("test_7_frozen", "legacy_test_7_frozen", "test_xiyansql", "validation_7_frozen",
                    "validation_xiyansql")

CORRECTO = "CORRECTO"
ERROR = "ERROR_CONFIRMADO"
AMBIGUO = "CONTRATO_AMBIGUO"
REVISION = "REQUIERE_REVISION"
SEVERITY = {CORRECTO: 0, AMBIGUO: 1, REVISION: 2, ERROR: 3}

# Políticas referenciadas por los hallazgos (estado según la documentación del proyecto).
POLICY_TEXT = {
    "P-PROJ-1": "Principio de proyección: identidad/descripción de cada dimensión explícita + métricas "
                "(APROBADO por el usuario; columnas concretas pendientes de revisión de negocio).",
    "P-ORD-1": "Significado de order_by: [] (sin ORDER BY / orden libre). NO definido en el contrato v1.0.",
    "P-ORD-2": "Desempates de ORDER BY no solicitados. NO definido en el contrato v1.0.",
    "P-NULL-1": "COALESCE solo si la métrica o las reglas del caso lo exigen (doc. contrato v1.1 §3.3, propuesta).",
    "P-TIME-1": "Intervalo semiabierto [start, end_exclusive) sobre la columna temporal del concepto.",
    "P-COND-1": "Condiciones resueltas por definiciones confiables (condition_catalog, pendiente de aprobación).",
    "P-MET-1": "Métricas según metrics_catalog v0.3 (fuente, agregación, estado).",
    "P-SQL-1": "SQL válido en PostgreSQL (sin alias reservados).",
    "P-STY-1": "Guía de estilo canónica (alias con AS, literales). Aún no definida.",
}

PG_RESERVED = {
    # Palabras reservadas y type_func_name de PostgreSQL: no válidas como alias de tabla/CTE.
    "all", "analyse", "analyze", "and", "any", "array", "as", "asc", "asymmetric", "both", "case",
    "cast", "check", "collate", "column", "constraint", "create", "current_catalog", "current_date",
    "current_role", "current_time", "current_timestamp", "current_user", "default", "deferrable",
    "desc", "distinct", "do", "else", "end", "except", "false", "fetch", "for", "foreign", "from",
    "grant", "group", "having", "in", "initially", "intersect", "into", "lateral", "leading", "limit",
    "localtime", "localtimestamp", "not", "null", "offset", "on", "only", "or", "order", "placing",
    "primary", "references", "returning", "select", "session_user", "some", "symmetric",
    "system_user", "table", "then", "to", "trailing", "true", "union", "unique", "user", "using",
    "variadic", "when", "where", "window", "with",
    "authorization", "binary", "collation", "concurrently", "cross", "current_schema", "freeze",
    "full", "ilike", "inner", "is", "isnull", "join", "left", "like", "natural", "notnull", "outer",
    "overlaps", "right", "similar", "tablesample", "verbose",
}

EV_ZERO = re.compile(r"(\b(return|returns|as|contribute|contributes|treat|treated as|use)\s+(0|zero)\b"
                     r"|\b(0|zero) when no\b|coalesce)", re.I)
EV_NO_ZERO = re.compile(r"(not (be )?(interpreted|treated|labell?ed|counted) as zero|do not label it as zero"
                        r"|null is not interpreted as zero|not equivalent to zero|no equivale a cero)", re.I)
EV_ORDER = re.compile(r"(order(ed)? by|\bsort(ed|ing)?\b|ascending|descending|chronolog|newest|oldest"
                      r"|tie[- ]?break)", re.I)
EV_NULLS = re.compile(r"nulls (first|last)|null values? (first|last|at the end)", re.I)
EV_INCLUDE = re.compile(r"\b(include|includes|including|return|returns|show|display|output|outputs)\b([^.]*)",
                        re.I)
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")
AGG_CLASS = {"SUM": exp.Sum, "COUNT": exp.Count, "AVG": exp.Avg}

# Condiciones del catálogo con predicado verificable mecánicamente (fragmentos normalizados, sin calificador).
CONDITION_PATTERNS = {
    "low_stock": [["current_stock <= minimum_stock", "minimum_stock >= current_stock"]],
    "positive_low_stock": [["current_stock <= minimum_stock", "minimum_stock >= current_stock"],
                           ["current_stock > 0", "0 < current_stock"]],
    "out_of_stock": [["current_stock <= 0", "0 >= current_stock"]],
    "quantity_received_not_recorded": [["quantity_received is null"]],
    "quantity_received_recorded": [["not quantity_received is null", "quantity_received is not null"]],
    "unit_cost_recorded": [["not unit_cost is null", "unit_cost is not null"]],
    "purchase_movement": [["movement_type = 'purchase'"]],
    "adjustment_movement": [["movement_type = 'adjustment'"]],
}


# --------------------------------------------------------------------------- modelos

@dataclass
class Case:
    id: str
    dataset: str
    family: str
    origin: str
    request: dict
    evidence: str
    schema: dict  # tabla -> {columna: tipo}
    sql: str


@dataclass
class Finding:
    rule: str
    clasificacion: str
    naturaleza: str
    causa: str
    correccion: str
    justificacion: str
    politica: str
    meta: dict = field(default_factory=dict)


@dataclass
class Catalogs:
    metrics: dict
    conditions: dict
    identity: dict
    scalar_dims: dict
    special_dims: dict
    time_concepts: dict


def load_catalogs() -> Catalogs:
    metrics = {m["id"]: m for m in json.loads(METRICS_CATALOG.read_text(encoding="utf-8"))}
    conditions = json.loads(CONDITION_CATALOG.read_text(encoding="utf-8"))["conditions"]
    pol = json.loads(POLICIES.read_text(encoding="utf-8"))
    pd = pol["projection_defaults"]
    return Catalogs(metrics, conditions, pd["entity_identity_fields"], pd["scalar_dimension_column"],
                    pd["special_dimensions"], pol["time_concepts"])


# --------------------------------------------------------------------------- utilidades SQL

def arg(node, key):
    if node is None:
        return None
    value = node.args.get(key)
    return value if value is not None else node.args.get(key + "_")


def parse_schema(text: str) -> dict:
    schema = {}
    for name, body in re.findall(r"# Table: (\w+)\s*\n\[(.*?)\n\]", text, re.S):
        cols = {}
        for line in body.splitlines():
            m = re.match(r"\s*\((\w+):([^,)]+(?:\([^)]*\))?)", line)
            if m:
                cols[m.group(1)] = m.group(2).strip().upper()
        schema[name] = cols
    return schema


def top_select(ast):
    if isinstance(ast, exp.Select):
        return ast
    return ast.find(exp.Select)


def cte_map(ast) -> dict:
    out = {}
    w = arg(ast, "with")
    if w is not None:
        for cte in w.expressions:
            out[cte.alias_or_name] = cte.this
    return out


def scope_tables(select) -> dict:
    """alias -> nombre de tabla/CTE en el FROM/JOIN directo del SELECT."""
    out = {}
    sources = []
    f = arg(select, "from")
    if f is not None:
        sources.append(f.this)
    for j in arg(select, "joins") or []:
        sources.append(j.this)
    for s in sources:
        if isinstance(s, exp.Table):
            out[s.alias_or_name] = s.name
        elif isinstance(s, exp.Subquery):
            out[s.alias_or_name] = "<subquery>"
    return out


def resolve_column(col: exp.Column, select, ctes, schema, depth=0) -> set:
    """Fuentes físicas 'tabla.columna' de una columna (atraviesa CTE hasta 3 niveles)."""
    tables = scope_tables(select)
    alias = col.table
    if alias:
        target = tables.get(alias, alias)
    else:
        candidates = [t for t in tables.values() if t in ctes or col.name in schema.get(t, {})]
        if len(set(tables.values())) == 1:
            candidates = list(tables.values())
        if len(set(candidates)) != 1:
            return {f"?.{col.name}"}
        target = candidates[0]
    if target in ctes and depth < 3:
        inner = ctes[target]
        inner_sel = top_select(inner)
        for proj in inner_sel.expressions:
            if proj.alias_or_name == col.name:
                return resolve_expr(proj, inner_sel, ctes, schema, depth + 1)
        return {f"{target}.{col.name}"}
    return {f"{target}.{col.name}"}


def resolve_expr(node, select, ctes, schema, depth=0) -> set:
    out = set()
    cols = [node] if isinstance(node, exp.Column) else list(node.find_all(exp.Column))
    for c in cols:
        out |= resolve_column(c, select, ctes, schema, depth)
    return out


def expr_chain(node, select, ctes, depth=0) -> list:
    """Expresión y, si referencia una columna de CTE, la expresión origen (para buscar SUM/COALESCE)."""
    chain = [node]
    if depth >= 3:
        return chain
    tables = scope_tables(select)
    for c in node.find_all(exp.Column):
        target = tables.get(c.table, c.table) if c.table else None
        if target is None and len(set(tables.values())) == 1:
            target = next(iter(tables.values()))
        if target in ctes:
            inner_sel = top_select(ctes[target])
            for proj in inner_sel.expressions:
                if proj.alias_or_name == c.name:
                    chain += expr_chain(proj, inner_sel, ctes, depth + 1)
    return chain


def unqualified(node) -> str:
    n = node.copy()
    for c in n.find_all(exp.Column):
        c.set("table", None)
    return re.sub(r"\s+", " ", n.sql(dialect="postgres").lower())


def literal_text(node):
    if isinstance(node, exp.Literal):
        return node.this
    if isinstance(node, exp.Cast) and isinstance(node.this, exp.Literal):
        return node.this.this
    return None


def literal_kind(node):
    if isinstance(node, exp.Cast):
        return node.to.this.name if hasattr(node.to.this, "name") else str(node.to.this)
    return None


def and_parts(node):
    if isinstance(node, exp.And):
        return and_parts(node.this) + and_parts(node.expression)
    if isinstance(node, exp.Paren):
        return and_parts(node.this)
    return [node]


def predicates(ast) -> list:
    out = []
    for sel in ast.find_all(exp.Select):
        for key in ("where", "having"):
            c = arg(sel, key)
            if c is not None:
                out += and_parts(c.this)
        for j in arg(sel, "joins") or []:
            on = j.args.get("on")
            if on is not None:
                out += and_parts(on)
    return out


def global_alias_map(ast) -> dict:
    m = {}
    for sel in ast.find_all(exp.Select):
        for a, t in scope_tables(sel).items():
            if a in m and m[a] != t:
                m[a] = None  # alias ambiguo entre scopes
            else:
                m.setdefault(a, t)
    return m


# --------------------------------------------------------------------------- reglas

def audit_case(case: Case, cat: Catalogs) -> list[Finding]:
    F: list[Finding] = []
    req = case.request or {}
    ev = case.evidence or ""
    sql = case.sql.strip()

    def add(rule, clas, nat, causa, corr, just, pol, **meta):
        F.append(Finding(rule, clas, nat, causa, corr, just, pol, meta))

    try:
        stmts = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
        if len(stmts) != 1:
            raise ValueError(f"{len(stmts)} sentencias")
        ast = stmts[0]
    except Exception as e:  # noqa: BLE001 - cualquier fallo de parseo es hallazgo
        add("R19_PARSE", ERROR, "SEMANTICA", f"SQL no parseable en PostgreSQL ({type(e).__name__})",
            "Corregir la sintaxis", "Un Gold no ejecutable no puede ser objetivo de entrenamiento", "P-SQL-1")
        return F

    sel = top_select(ast)
    ctes = cte_map(ast)
    metrics = list(req.get("metrics") or [])
    dims = list(req.get("dimensions") or [])
    group_req = list(req.get("group_by") or [])
    order_req = list(req.get("order_by") or [])
    limit_req = req.get("limit")
    intent = req.get("intent")
    subject = req.get("subject")
    order = arg(sel, "order")
    keys = list(order.expressions) if order is not None else []
    limit_node = arg(sel, "limit")
    limit_sql = None
    if limit_node is not None:
        lit = limit_node.args.get("expression") or limit_node.this
        limit_sql = literal_text(lit)
    projections = list(sel.expressions)
    aliases = [p.alias_or_name for p in projections]
    proj_by_alias = {p.alias_or_name: p for p in projections}

    # ---- R15 alias reservados (tabla/CTE)
    for node in ast.find_all(exp.TableAlias):
        ident = node.this
        name = ident.name if isinstance(ident, exp.Identifier) else str(node.name)
        quoted = isinstance(ident, exp.Identifier) and ident.args.get("quoted")
        if name.lower() in PG_RESERVED and not quoted:
            add("R15_ALIAS_RESERVADO", ERROR, "SEMANTICA",
                f"Alias de tabla/CTE '{name}' es palabra reservada de PostgreSQL",
                "Renombrar el alias (p. ej. sufijo '_t')", "PostgreSQL rechaza la consulta (SQLSTATE 42601)",
                "P-SQL-1", alias=name)

    # ---- R18 contrato interno / catálogo
    for m in metrics:
        info = cat.metrics.get(m)
        if info is None:
            add("R18_CONTRATO", AMBIGUO, "CONTRATO", f"Métrica '{m}' no está en metrics_catalog v0.3",
                "Catalogar la métrica (fuente, agregación, estado) o reemplazarla",
                "Sin definición confiable no se puede verificar el SQL", "P-MET-1", metric=m)
        elif info.get("status") == "blocked":
            add("R18_CONTRATO", ERROR, "CONTRATO", f"Métrica '{m}' está bloqueada en el catálogo",
                "Excluir el caso o desbloquear la métrica formalmente", "El catálogo prohíbe su uso", "P-MET-1")
        elif info.get("status") == "limited" and intent not in ("list", "detail"):
            add("R18_CONTRATO", REVISION, "CONTRATO", f"Métrica '{m}' tiene uso limitado",
                "Confirmar que el uso está permitido", f"blocked_for={info.get('blocked_for')}", "P-MET-1")
    known_dims = set(cat.identity) | set(cat.scalar_dims) | set(cat.special_dims)
    for d in dims:
        if d not in known_dims:
            add("R18_CONTRATO", AMBIGUO, "CONTRATO", f"Dimensión '{d}' sin proyección por defecto catalogada",
                "Catalogar sus campos de identidad", "El principio aprobado bloquea dimensiones no catalogadas",
                "P-PROJ-1", dimension=d)
    if intent == "ranking" and limit_req is None:
        add("R18_CONTRATO", AMBIGUO, "CONTRATO", "intent=ranking sin limit",
            "Definir limit o cambiar intent", "Un ranking sin límite equivale a una lista ordenada", "P-ORD-1")
    if intent == "comparison" and not req.get("comparison"):
        add("R18_CONTRATO", AMBIGUO, "CONTRATO", "intent=comparison con comparison=null",
            "Declarar la relación de comparación (v1.1 §3.5)",
            "No inferir la comparación desde los alias del SQL Gold", "P-MET-1")

    # ---- R06 LIMIT
    if limit_req is not None and limit_sql is None:
        add("R06_LIMIT", ERROR, "SEMANTICA", f"limit={limit_req} solicitado pero el SQL no tiene LIMIT",
            f"Añadir LIMIT {limit_req}", "El contrato fija el número de filas", "P-ORD-1")
    elif limit_req is None and limit_sql is not None:
        add("R06_LIMIT", ERROR, "SEMANTICA", "LIMIT presente sin limit en el contrato",
            "Eliminar LIMIT", "Trunca el resultado sin que el contrato lo pida", "P-ORD-1")
    elif limit_req is not None and str(limit_req) != str(limit_sql):
        add("R06_LIMIT", ERROR, "SEMANTICA", "LIMIT distinto del solicitado",
            f"Usar LIMIT {limit_req}", "El contrato fija el número de filas", "P-ORD-1")

    # ---- R01-R05 ORDER BY
    ev_order = bool(EV_ORDER.search(ev))
    has_limit = limit_sql is not None
    if not order_req and keys:
        if ev_order:
            add("R01_ORDER_NO_SOLICITADO", CORRECTO, "CONTRATO",
                "ORDER BY con order_by=[] pero la evidencia menciona un orden",
                "Ninguna; trasladar el orden al campo order_by", "La evidencia del caso lo justifica", "P-ORD-1")
        elif has_limit:
            add("R01_ORDER_NO_SOLICITADO", AMBIGUO, "CONTRATO",
                "ORDER BY + LIMIT con order_by=[]: el orden decide qué filas se devuelven",
                "Declarar el orden en order_by", "Sin orden declarado el resultado no es determinista", "P-ORD-1")
        else:
            add("R01_ORDER_NO_SOLICITADO", AMBIGUO, "CONTRATO",
                "ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar",
                "Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY",
                "No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición", "P-ORD-1")
    if order_req and not keys:
        add("R03_ORDER_AUSENTE", ERROR, "SEMANTICA", "order_by solicitado pero el SQL no ordena",
            "Añadir ORDER BY según order_by", "El contrato pide un orden explícito", "P-ORD-1")
    if order_req and keys:
        for i, want in enumerate(order_req):
            if i >= len(keys):
                add("R02_ORDER_NO_COINCIDE", ERROR, "SEMANTICA",
                    f"Falta la clave de orden '{want.get('field')}'", "Añadir la clave solicitada",
                    "El contrato fija las claves de orden", "P-ORD-1")
                break
            key = keys[i]
            wf = want.get("field")
            desc = bool(key.args.get("desc"))
            want_desc = str(want.get("direction", "asc")).lower() == "desc"
            declared = (set(metrics) | set(dims) | set(group_req) | set(proj_by_alias) | set(cat.time_concepts)
                        | set(cat.metrics))
            if wf in dims or wf in group_req:
                dim_fields = set(cat.identity.get(wf, []))
                srcs = resolve_expr(key.this, sel, ctes, case.schema)
                single = set()
                if wf in cat.scalar_dims:
                    col = cat.scalar_dims[wf]
                    single |= {f"{t}.{col}" for t in case.schema if col in case.schema[t]}
                if wf in cat.special_dims:
                    single |= set(cat.special_dims[wf].get("required_source_fields", []))
                key_is_alias = isinstance(key.this, exp.Column) and not key.this.table and key.this.name == wf
                if key_is_alias or (single and srcs and srcs <= single):
                    pass  # dimensión de columna única: orden exactamente definido
                elif dim_fields and srcs & dim_fields:
                    add("R02_ORDER_NO_COINCIDE", AMBIGUO, "CONTRATO",
                        f"Orden por la dimensión '{wf}': el contrato no define la columna de orden",
                        "Definir la columna canónica de orden por dimensión",
                        "La columna elegida pertenece a la identidad de la dimensión", "P-ORD-1")
                else:
                    add("R02_ORDER_NO_COINCIDE", REVISION, "CONTRATO",
                        f"Orden por la dimensión '{wf}' con una clave fuera de su identidad",
                        "Revisar manualmente", "No se pudo vincular la clave a la dimensión", "P-ORD-1")
                if desc != want_desc:
                    add("R02_ORDER_NO_COINCIDE", ERROR, "SEMANTICA", f"Dirección de orden distinta para '{wf}'",
                        f"Usar {'DESC' if want_desc else 'ASC'}", "El contrato fija la dirección", "P-ORD-1")
                continue
            if wf not in declared:
                add("R02_ORDER_NO_COINCIDE", AMBIGUO, "CONTRATO",
                    f"order_by usa '{wf}', que no es métrica, dimensión ni campo conocido del contrato",
                    "Corregir el campo de orden en la solicitud",
                    "Inconsistencia interna del contrato; el SQL no puede derivarse de forma única", "P-ORD-1")
                continue
            ok_field = order_key_matches(key.this, wf, proj_by_alias, sel, ctes, case.schema, cat)
            if ok_field is False:
                add("R02_ORDER_NO_COINCIDE", ERROR, "SEMANTICA",
                    f"Clave de orden {i + 1} no corresponde a '{want.get('field')}'",
                    "Ordenar por el campo solicitado", "El contrato fija las claves de orden", "P-ORD-1")
            elif ok_field is None:
                add("R02_ORDER_NO_COINCIDE", REVISION, "CONTRATO",
                    f"No se pudo resolver automáticamente el campo de orden '{want.get('field')}'",
                    "Revisar manualmente", "Campo de orden sin correspondencia estática", "P-ORD-1")
            if ok_field is not False and desc != want_desc:
                add("R02_ORDER_NO_COINCIDE", ERROR, "SEMANTICA",
                    f"Dirección de orden distinta para '{want.get('field')}'",
                    f"Usar {'DESC' if want_desc else 'ASC'}", "El contrato fija la dirección", "P-ORD-1")
        if len(keys) > len(order_req):
            add("R04_ORDER_DESEMPATE", AMBIGUO, "CONTRATO",
                f"{len(keys) - len(order_req)} clave(s) de desempate no solicitadas"
                + (" (con LIMIT: afectan qué filas se devuelven en empates)" if has_limit else ""),
                "Definir política P-ORD-2; si es 'sin desempates', eliminarlas",
                "El contrato v1.0 no regula desempates", "P-ORD-2")
    if keys and re.search(r"\bNULLS\s+(FIRST|LAST)\b", sql, re.I) and not EV_NULLS.search(ev):
        add("R05_NULLS_ORDER", AMBIGUO, "CONTRATO", "NULLS FIRST/LAST explícito sin regla en contrato/evidencia",
            "Definir política de nulos en el orden", "Solo cambia la posición de filas con NULL", "P-ORD-1")

    # ---- R07 / R09 / R10 métricas
    scalar = arg(sel, "group") is None and not dims
    ev_zero = bool(EV_ZERO.search(ev)) and not EV_NO_ZERO.search(ev)
    ev_no_zero = bool(EV_NO_ZERO.search(ev))
    cond_zero = any("COALESCE" in json.dumps(cat.conditions.get(c, {})) for c in req.get("conditions") or [])
    projected_sources = {p.alias_or_name: resolve_expr(p, sel, ctes, case.schema) for p in projections}
    all_sources = set().union(*projected_sources.values()) if projected_sources else set()
    for m in metrics:
        info = cat.metrics.get(m) or {}
        src = info.get("source") if re.fullmatch(r"\w+\.\w+", str(info.get("source", ""))) else None
        agg = info.get("aggregation")
        if m not in proj_by_alias:
            if src and src in all_sources and intent in ("list", "detail"):
                add("R07_METRICA_NO_PROYECTADA", AMBIGUO, "CONTRATO",
                    f"'{m}' (agregada en el catálogo) pedida en un listado; el SQL devuelve la columna fila a fila",
                    "Decidir: renombrar la métrica a una de línea o agregar por entidad",
                    "intent=list con métrica agregada es contradictorio en el contrato", "P-MET-1", metric=m)
            else:
                add("R07_METRICA_NO_PROYECTADA", ERROR, "PROYECCION",
                    f"Métrica '{m}' no aparece como columna de salida",
                    f"Proyectar la métrica con alias '{m}'", "Toda métrica solicitada es salida obligatoria",
                    "P-PROJ-1", metric=m)
            continue
        chain = expr_chain(proj_by_alias[m], sel, ctes)
        found = {type(n) for e in chain for n in e.find_all(exp.AggFunc)}
        has_coalesce = any(e.find(exp.Coalesce) is not None for e in chain)
        per_entity = per_entity_value(proj_by_alias[m], sel, ctes, case.schema)
        if agg in AGG_CLASS and not (not found and per_entity):
            want = AGG_CLASS[agg]
            if found and want not in found:
                add("R09_AGREGACION", ERROR, "SEMANTICA",
                    f"'{m}' usa {sorted(c.__name__.upper() for c in found)} y el catálogo define {agg}",
                    f"Usar {agg}", "Contradice la definición de la métrica", "P-MET-1", metric=m)
            elif not found and intent not in ("list", "detail"):
                add("R09_AGREGACION", REVISION, "SEMANTICA",
                    f"'{m}' sin agregación visible en una solicitud {intent}",
                    f"Verificar que se aplique {agg}", "El catálogo define una agregación", "P-MET-1", metric=m)
            elif not found and intent in ("list", "detail"):
                add("R09_AGREGACION", AMBIGUO, "CONTRATO",
                    f"'{m}' (agregación {agg}) devuelta fila a fila en un listado",
                    "Aclarar si la métrica es de línea o agregada", "Contrato contradictorio", "P-MET-1", metric=m)
        if src:
            srcs = projected_sources.get(m, set())
            phys = {s for s in srcs if not s.startswith("?.")}
            if phys and src not in phys:
                add("R09_AGREGACION", REVISION, "SEMANTICA",
                    f"'{m}' no usa la fuente del catálogo ({src})", "Verificar la fuente",
                    "Fuente distinta de la definición", "P-MET-1", metric=m)
        if agg in ("SUM", "AVG"):
            if ev_no_zero and has_coalesce:
                add("R10_COALESCE", ERROR, "SEMANTICA",
                    f"COALESCE en '{m}' aunque la evidencia prohíbe tratar NULL como cero",
                    "Eliminar COALESCE", "Cambia NULL por 0 en contra de la regla del caso", "P-NULL-1", metric=m)
            elif ev_zero and scalar and not has_coalesce:
                add("R10_COALESCE", ERROR, "SEMANTICA",
                    f"La evidencia exige 0 sin filas y '{m}' no usa COALESCE",
                    f"COALESCE(..., 0) AS {m}", "Sin filas devolvería NULL", "P-NULL-1", metric=m)
            elif has_coalesce and not (ev_zero or cond_zero):
                add("R10_COALESCE", AMBIGUO, "CONTRATO",
                    f"COALESCE en '{m}' sin regla que lo exija ni lo prohíba",
                    "Definir result_rules.null_by_metric (v1.1); si no es 'zero_when_no_rows', quitar COALESCE",
                    "Sin filas relacionadas cambia NULL por 0; la política de nulos no está definida", "P-NULL-1",
                    metric=m)

    # ---- R08 columnas no justificadas
    for p in projections:
        a = p.alias_or_name
        if a in metrics:
            continue
        verdict = justify_projection(p, a, req, ev, sel, ctes, case.schema, cat, projected_sources.get(a, set()))
        if verdict is None:
            continue
        clas, nat, causa, corr, just = verdict
        add("R08_COLUMNA_NO_JUSTIFICADA", clas, nat, causa, corr, just, "P-PROJ-1", column=a)

    # ---- R11 GROUP BY
    any_group = any(arg(s, "group") is not None for s in ast.find_all(exp.Select))
    if group_req and not any_group:
        add("R11_GROUP_BY", ERROR, "SEMANTICA", "group_by solicitado y el SQL no agrupa",
            "Agrupar por las dimensiones", "El contrato pide agregación por grupo", "P-PROJ-1")
    if not group_req and not dims and arg(sel, "group") is not None:
        add("R11_GROUP_BY", REVISION, "SEMANTICA", "GROUP BY externo sin group_by ni dimensiones",
            "Verificar la granularidad", "Puede devolver varias filas donde se espera una", "P-PROJ-1")

    # ---- R12 tiempo, R13 filtros, R14 condiciones, R17 estilo de literales
    check_time(case, ast, req, ev, cat, add)
    check_filters(ast, req, add)
    check_conditions(ast, req, subject, cat, add)

    # ---- R16 estilo: alias de tabla sin AS
    if re.search(r"\b(FROM|JOIN)\s+[A-Za-z_]\w*\s+(?!(AS|ON|WHERE|JOIN|LEFT|RIGHT|INNER|CROSS|FULL|GROUP|ORDER"
                 r"|LIMIT|USING|NATURAL|HAVING|UNION|WINDOW)\b)[A-Za-z_]\w*", sql, re.I):
        add("R16_ESTILO_ALIAS", CORRECTO, "ESTILO", "Alias de tabla sin AS",
            "Normalizar a 'tabla AS alias' cuando se apruebe la guía de estilo",
            "Sintaxis equivalente en PostgreSQL", "P-STY-1")
    return F


def per_entity_value(proj, sel, ctes, schema) -> bool:
    """True si la columna sin agregar pertenece a una tabla cuya PK está en el GROUP BY (valor por entidad)."""
    group = arg(sel, "group")
    if group is None:
        return False
    tables = scope_tables(sel)
    pk_tables = {tables.get(g.table, g.table) for g in group.expressions
                 if isinstance(g, exp.Column) and g.name == "id" and g.table}
    srcs = resolve_expr(proj, sel, ctes, schema)
    return bool(srcs) and all(s.split(".")[0] in pk_tables for s in srcs)


def order_key_matches(key, field, proj_by_alias, sel, ctes, schema, cat):
    """True/False si se puede decidir; None si no hay resolución estática."""
    if field is None:
        return None
    key_u = unqualified(key)
    if isinstance(key, exp.Column) and (key.name == field):
        return True
    if field in proj_by_alias:
        proj = proj_by_alias[field]
        inner = proj.this if isinstance(proj, exp.Alias) else proj
        if unqualified(inner) == key_u or key_u == field.lower():
            return True
    concept = cat.time_concepts.get(field)
    srcs = resolve_expr(key, sel, ctes, schema)
    if concept and concept in srcs:
        return True
    info = cat.metrics.get(field) or {}
    if info.get("source") and info["source"] in srcs:
        return True
    # alias de salida que apunta a la misma columna (p. ej. account_code -> accounting_account.code)
    for a, proj in proj_by_alias.items():
        if a == field and resolve_expr(proj, sel, ctes, schema) & srcs:
            return True
    if isinstance(key, exp.Column) and key.name in proj_by_alias and key.name != field:
        return False
    if isinstance(key, exp.Column):
        return False if not srcs or all(not s.startswith("?.") for s in srcs) else None
    return None


def include_columns(ev: str) -> set:
    out = set()
    for _, clause in EV_INCLUDE.findall(ev):
        out |= set(re.findall(r"[a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)?", clause.lower()))
    return out


def justify_projection(p, a, req, ev, sel, ctes, schema, cat, sources):
    """None si la columna está justificada; si no, (clasificación, naturaleza, causa, corrección, justificación)."""
    dims = list(req.get("dimensions") or [])
    group_req = [g for g in req.get("group_by") or []]
    intent = req.get("intent")
    subject = req.get("subject")
    phys = {s for s in sources if not s.startswith("?.")}
    if a in dims or a in group_req:
        return None
    allowed = set()
    dim_tables = set()
    for d in dims + group_req:
        for f in cat.identity.get(d, []):
            allowed.add(f)
            dim_tables.add(f.split(".")[0])
        if d in cat.scalar_dims:
            col = cat.scalar_dims[d]
            allowed |= {f"{t}.{col}" for t in schema if col in schema[t]}
        spec = cat.special_dims.get(d)
        if spec:
            allowed |= set(spec.get("required_source_fields", []))
            allowed |= set(spec.get("output_fields", []))
    if phys and phys <= allowed:
        return None
    metric_sources = {(cat.metrics.get(m) or {}).get("source") for m in req.get("metrics") or []}
    if phys and phys <= metric_sources:
        return None  # forma por fila de una métrica solicitada: la evalúa R07
    inc = include_columns(ev)
    if a in inc or any(s in inc or s.split(".")[1] in inc for s in phys):
        return None
    time = req.get("time") or {}
    concept_col = cat.time_concepts.get(time.get("concept"))
    if (intent == "timeseries" or time.get("grain")) and concept_col and concept_col in phys:
        return None
    # columnas de orden solicitadas que deben ser visibles
    if any(o.get("field") == a for o in req.get("order_by") or []):
        return None
    # Campo solicitado en order_by que el catálogo temporal asigna a esta columna (P-ATTR).
    order_cols = {cat.time_concepts.get(o.get("field")) for o in req.get("order_by") or []}
    if phys and phys <= order_cols:
        return None
    if not phys:
        return (REVISION, "PROYECCION", f"Columna '{a}' sin fuente física resoluble",
                "Revisar manualmente", "No se pudo resolver estáticamente")
    tables = {s.split(".")[0] for s in phys}
    subject_ids = set(cat.identity.get(subject, []))
    if not dims and intent in ("list", "detail"):
        return (AMBIGUO, "CONTRATO", f"Columna '{a}' en un listado sin dimensiones explícitas",
                "Declarar dimensions/output_fields en el contrato",
                "El principio aprobado no cubre listados sin dimensiones")
    if intent in ("list", "detail") and phys <= subject_ids:
        return (AMBIGUO, "CONTRATO", f"Columna '{a}' es identidad del sujeto '{subject}'",
                "Decidir si los listados incluyen la identidad del sujeto",
                "El principio aprobado solo cubre dimensiones explícitas")
    if tables & dim_tables:
        return (AMBIGUO, "PROYECCION",
                f"Columna '{a}' es atributo adicional de una dimensión (fuera de los campos por defecto)",
                "Eliminarla, o añadirla a los campos por defecto de la dimensión",
                "Columnas por dimensión pendientes de revisión de negocio")
    subject_table = subject if subject in schema else None
    # Tabla de granularidad de un listado: el sujeto, o la tabla origen de las métricas pedidas fila a fila.
    grain_tables = {subject_table} | {s.split(".")[0] for s in metric_sources if s}
    grain_tables |= {f.split(".")[0] for f in subject_ids}
    if intent in ("list", "detail") and tables <= grain_tables:
        return (REVISION, "PROYECCION", f"Columna '{a}' es atributo del sujeto '{subject}' (no de una dimensión)",
                "Decidir si el principio de proyección se extiende al sujeto; si no, eliminarla",
                "El principio aprobado cubre dimensiones y métricas, no atributos del sujeto")
    return (ERROR, "PROYECCION", f"Columna '{a}' no la justifican métricas, dimensiones, sujeto ni evidencia",
            "Eliminar la columna de la salida", "Viola el principio de proyección aprobado")


def check_time(case, ast, req, ev, cat, add):
    time = req.get("time")
    comps = [n for n in ast.find_all(exp.GTE, exp.GT, exp.LT, exp.LTE, exp.EQ)]
    alias_map = global_alias_map(ast)
    dated = []
    for c in comps:
        for col_side, lit_side, flipped in ((c.this, c.expression, False), (c.expression, c.this, True)):
            lit = literal_text(lit_side)
            if lit and DATE_RE.match(lit) and isinstance(col_side, exp.Column):
                op = type(c)
                if flipped:
                    op = {exp.GTE: exp.LTE, exp.LTE: exp.GTE, exp.GT: exp.LT, exp.LT: exp.GT}.get(op, op)
                table = alias_map.get(col_side.table, col_side.table) if col_side.table else None
                dated.append((op, lit[:10], table, col_side.name, literal_kind(lit_side)))
    dates_in_sql = {d[1] for d in dated}
    # también literales de fecha fuera de comparaciones (CASE, BETWEEN...)
    for lit in ast.find_all(exp.Literal):
        if lit.is_string and DATE_RE.match(lit.this):
            dates_in_sql.add(lit.this[:10])
    if not time:
        if dates_in_sql:
            if all(d in ev for d in dates_in_sql):
                add("R12_TIEMPO", AMBIGUO, "CONTRATO", "time=null pero el SQL fija fechas citadas en la evidencia",
                    "Trasladar el período al campo time", "El período no está en el contrato estructurado",
                    "P-TIME-1")
            else:
                add("R12_TIEMPO", ERROR, "SEMANTICA", "time=null pero el SQL filtra por fechas fijas",
                    "Declarar el período en time o eliminar el filtro",
                    "El SQL no se puede derivar de la entrada", "P-TIME-1")
        return
    start, end = str(time.get("start"))[:10], str(time.get("end_exclusive"))[:10]
    has_start = any(op is exp.GTE and d == start for op, d, *_ in dated)
    has_end = any(op is exp.LT and d == end for op, d, *_ in dated)
    if any(op is exp.GT and d == start for op, d, *_ in dated) or any(op is exp.LTE and d == end for op, d, *_ in dated):
        add("R12_TIEMPO", ERROR, "SEMANTICA", "Límites del período no semiabiertos ([start, end_exclusive))",
            "Usar >= start y < end_exclusive", "Excluye el inicio o incluye el fin", "P-TIME-1")
    if not (has_start and has_end):
        add("R12_TIEMPO", ERROR, "SEMANTICA", "Falta el límite inicial o final del período solicitado",
            "Filtrar >= start y < end_exclusive", "El contrato fija el período", "P-TIME-1")
    other = dates_in_sql - {start, end}
    if other:
        add("R12_TIEMPO", REVISION, "SEMANTICA", f"{len(other)} fecha(s) en el SQL distintas del período del contrato",
            "Verificar su origen", "Fechas no derivables del contrato", "P-TIME-1")
    concept_col = cat.time_concepts.get(time.get("concept"))
    if concept_col:
        used = {f"{t}.{c}" for op, d, t, c, _ in dated if d in (start, end) and t}
        if used and concept_col not in used:
            add("R12_TIEMPO", ERROR, "SEMANTICA", f"El período se aplica a una columna distinta de {concept_col}",
                f"Filtrar sobre {concept_col}", "time.concept fija la columna temporal", "P-TIME-1")
    # Estilo: DATE vs TIMESTAMP (equivalente con límites a medianoche)
    for op, d, t, c, kind in dated:
        ctype = (case.schema.get(t) or {}).get(c, "")
        if kind and ctype and kind.upper() not in ctype:
            add("R17_ESTILO_LITERAL", CORRECTO, "ESTILO",
                f"Literal {kind} comparado con columna {ctype}",
                "Unificar tipo de literal en la guía de estilo",
                "Equivalente: los límites son a medianoche", "P-STY-1")
            break


OP_MAP = {"eq": exp.EQ, "lte": exp.LTE, "gte": exp.GTE, "lt": exp.LT, "gt": exp.GT, "neq": exp.NEQ}


def check_filters(ast, req, add):
    for i, f in enumerate(req.get("filters") or []):
        op = OP_MAP.get(str(f.get("operator")).lower())
        value = str(f.get("value"))
        found = False
        if str(f.get("operator")).lower() == "contains":
            found = any(literal_text(n.expression) in (f"%{value}%",) for n in ast.find_all(exp.ILike, exp.Like))
            if not found:
                add("R13_FILTRO", ERROR, "SEMANTICA",
                    f"Filtro #{i + 1} 'contains' sobre '{f.get('field')}' sin LIKE/ILIKE '%valor%'",
                    "Aplicar ILIKE '%valor%'", "El contrato fija el filtro (valor omitido)", "P-COND-1")
            continue
        for node in ast.find_all(exp.Binary):
            if op and not isinstance(node, op):
                continue
            for side in (node.this, node.expression):
                lit = literal_text(side)
                if lit is not None and lit == value:
                    found = True
        if not found and op is not None:
            add("R13_FILTRO", ERROR, "SEMANTICA",
                f"Filtro #{i + 1} sobre '{f.get('field')}' ({f.get('operator')}) ausente o con otro operador/valor",
                "Aplicar el filtro solicitado", "El contrato fija el filtro (valor omitido en el reporte)", "P-COND-1")
        elif op is None:
            add("R13_FILTRO", REVISION, "CONTRATO", f"Operador de filtro '{f.get('operator')}' no reconocido",
                "Revisar manualmente", "Operador fuera del mapa conocido", "P-COND-1")


def check_conditions(ast, req, subject, cat, add):
    preds = {unqualified(p) for p in predicates(ast)}
    for cond in req.get("conditions") or []:
        entry = cat.conditions.get(cond)
        if entry is None:
            add("R14_CONDICION", AMBIGUO, "CONTRATO", f"Condición '{cond}' sin definición en condition_catalog",
                "Registrar su definición confiable", "Su semántica solo existe en evidence/SQL Gold", "P-COND-1",
                condition=cond)
            continue
        if subject not in entry.get("contexts", {}):
            add("R14_CONDICION", AMBIGUO, "CONTRATO",
                f"Condición '{cond}' sin definición para el sujeto '{subject}'",
                "Registrar el contexto", "Definición dependiente de contexto", "P-COND-1", condition=cond)
            continue
        groups = CONDITION_PATTERNS.get(cond)
        if not groups:
            continue  # definida, pero no verificable mecánicamente
        for alts in groups:
            if not any(any(alt == p or (alt in p and not p.startswith("not ") and "not " not in alt and
                                        not alt.endswith("is null")) for p in preds) for alt in alts):
                add("R14_CONDICION", ERROR, "SEMANTICA", f"El predicado de la condición '{cond}' no aparece",
                    "Aplicar la definición del catálogo", "Contradice la definición confiable", "P-COND-1",
                    condition=cond)
                break


# --------------------------------------------------------------------------- carga de datos

def read_jsonl(path: Path) -> list:
    if any(tok in path.name for tok in FORBIDDEN_INPUTS):
        raise RuntimeError(f"Entrada prohibida en esta auditoría: {path}")
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def family_of(case_id: str) -> str:
    m = re.match(r"(LB-GOLD-\d{4}|LB-V\d+-[A-Z]+-[A-Z]+)", case_id)
    return m.group(1) if m else case_id


def load_gold() -> list[Case]:
    out = []
    for r in read_jsonl(RAW_GOLD):
        out.append(Case(r["id"], "gold_100", r["id"], "original_gold", r["request"], r.get("evidence", ""),
                        parse_schema(r.get("db_schema", "")), r["sql"]))
    return out


def parse_prompt(text: str):
    reqs = re.findall(r"〖用户问题〗\n(\{[^\n]+\})", text)
    m = re.search(r"〖参考信息〗\n(.*?)\n\n〖用户问题〗", text, re.S)
    return (json.loads(reqs[-1]) if reqs else {}), (m.group(1) if m else ""), parse_schema(text), len(reqs)


def load_staging() -> list[Case]:
    origin = {}
    if PROVENANCE.is_file():
        with PROVENANCE.open(encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                origin[row["id"]] = row.get("origen", "")
    out = []
    for r in read_jsonl(STAGING):
        user = next(m["content"] for m in r["messages"] if m["role"] == "user")
        sql = next(m["content"] for m in r["messages"] if m["role"] == "assistant")
        req, ev, schema, _ = parse_prompt(user)
        out.append(Case(r["id"], "staging_v2.0", family_of(r["id"]), origin.get(r["id"], ""), req, ev, schema, sql))
    return out


# --------------------------------------------------------------------------- correcciones sugeridas

def _render(ast) -> str:
    s = ast.sql(dialect="postgres")
    s = re.sub(r"CAST\('([^']*)' AS DATE\)", r"DATE '\1'", s)
    s = re.sub(r"CAST\('([^']*)' AS TIMESTAMP\)", r"TIMESTAMP '\1'", s)
    return s if s.endswith(";") else s + ";"


def suggest(case: Case, findings: list[Finding], cat: Catalogs):
    """Aplica solo cambios mecánicos y trazables; nunca escribe sobre el Gold."""
    ast = sqlglot.parse_one(case.sql, read="postgres")
    sel = top_select(ast)
    changes = []
    has_limit = arg(sel, "limit") is not None
    rules = {f.rule for f in findings}
    order = arg(sel, "order")
    if "R01_ORDER_NO_SOLICITADO" in rules and not has_limit and order is not None and any(
            f.rule == "R01_ORDER_NO_SOLICITADO" and f.clasificacion == AMBIGUO for f in findings):
        sel.set("order", None)
        changes.append({"regla": "R01_ORDER_NO_SOLICITADO", "cambio": "Eliminar ORDER BY",
                        "condicion": "Aprobar P-ORD-1 ('order_by: []' = sin ORDER BY)"})
    elif "R04_ORDER_DESEMPATE" in rules and not has_limit and order is not None:
        n = len(case.request.get("order_by") or [])
        order.set("expressions", order.expressions[:n])
        changes.append({"regla": "R04_ORDER_DESEMPATE", "cambio": f"Conservar solo las {n} clave(s) solicitadas",
                        "condicion": "Aprobar P-ORD-2 (sin desempates no solicitados)"})
    removable = [f for f in findings if f.rule == "R08_COLUMNA_NO_JUSTIFICADA"
                 and (f.clasificacion == ERROR or (f.clasificacion == AMBIGUO and f.naturaleza == "PROYECCION"))]
    order = arg(sel, "order")
    used_in_order = {c.name for c in order.find_all(exp.Column)} if order is not None else set()
    group = arg(sel, "group")
    for f in removable:
        col = f.meta.get("column")
        proj = next((p for p in sel.expressions if p.alias_or_name == col), None)
        if proj is None or col in used_in_order:
            continue
        inner = proj.this if isinstance(proj, exp.Alias) else proj
        sel.set("expressions", [p for p in sel.expressions if p is not proj])
        note = ""
        if group is not None and isinstance(inner, exp.Column):
            tbl = inner.table
            pk_in_group = any(isinstance(g, exp.Column) and g.table == tbl and g.name == "id"
                              for g in group.expressions)
            if pk_in_group:
                group.set("expressions", [g for g in group.expressions
                                          if unqualified(g) != unqualified(inner) or g.table != tbl])
                note = " y de GROUP BY (dependiente funcional de la PK agrupada)"
        changes.append({"regla": "R08_COLUMNA_NO_JUSTIFICADA", "cambio": f"Eliminar columna '{col}'{note}",
                        "condicion": "Ninguna (viola P-PROJ-1)" if f.clasificacion == ERROR
                        else "Confirmar campos por defecto de la dimensión"})
    if not changes:
        return None
    new_sql = _render(ast)
    sqlglot.parse_one(new_sql, read="postgres")  # debe seguir siendo parseable
    re_findings = audit_case(Case(**{**asdict(case), "sql": new_sql}), cat)
    before = Counter(f.clasificacion for f in findings)
    after = Counter(f.clasificacion for f in re_findings)
    return {
        "id": case.id,
        "familia": case.family,
        "dataset_origen": case.dataset,
        "estado": "PROPUESTA_NO_APLICADA",
        "sql_original_sha256": hashlib.sha256(case.sql.strip().encode()).hexdigest(),
        "sql_sugerido": new_sql,
        "cambios": changes,
        "reauditoria": {"antes": dict(before), "despues": dict(after),
                        "errores_nuevos": [f.causa for f in re_findings if f.clasificacion == ERROR
                                           and f.causa not in {g.causa for g in findings}]},
        "verificacion_ex": "PENDIENTE: comparar resultados original/sugerido en BD de pruebas aislada",
    }


# --------------------------------------------------------------------------- reportes

def case_class(findings: list[Finding]) -> str:
    return max((f.clasificacion for f in findings), key=SEVERITY.get, default=CORRECTO)


def run(write: bool):
    cat = load_catalogs()
    gold = load_gold()
    staging = load_staging()
    gold_by_id = {c.id: c for c in gold}
    results = []
    for case in gold + staging:
        fs = audit_case(case, cat)
        if case.dataset == "staging_v2.0" and case.id in gold_by_id:
            g = gold_by_id[case.id]
            diffs = [k for k, a, b in (("request", g.request, case.request), ("evidence", g.evidence.strip(),
                     case.evidence.strip()), ("sql", g.sql.strip(), case.sql.strip())) if a != b]
            if diffs:
                fs.append(Finding("R20_RAW_VS_STAGING", REVISION, "CONTRATO",
                                  f"El staging difiere del Gold crudo en: {', '.join(diffs)}",
                                  "Regenerar desde el Gold crudo", "Trazabilidad rota", "P-SQL-1"))
        results.append((case, fs))

    summary = build_summary(results)
    print_summary(summary)
    if not write:
        print("\nModo --check: no se escribió ningún archivo.")
        return summary
    for d in (OUT_AUDIT, OUT_FIXES):
        if d.exists():
            raise SystemExit(f"Ya existe {d}: no se sobrescribe. Muévalo o use otra versión.")
    OUT_AUDIT.mkdir(parents=True)
    OUT_FIXES.mkdir(parents=True)
    rows = []
    for case, fs in results:
        for f in fs:
            rows.append({"id": case.id, "dataset": case.dataset, "familia": case.family, "origen": case.origin,
                         "clasificacion_caso": case_class(fs), "regla": f.rule, "clasificacion": f.clasificacion,
                         "naturaleza": f.naturaleza, "causa": f.causa, "correccion_propuesta": f.correccion,
                         "justificacion": f.justificacion, "politica": f.politica})
    with (OUT_AUDIT / "findings.csv").open("x", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    report = {
        "auditoria": "consistencia contrato JSON <-> SQL Gold, fase 1",
        "entradas": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                     for p in (RAW_GOLD, STAGING, METRICS_CATALOG, CONDITION_CATALOG, POLICIES)},
        "sqlglot": sqlglot.__version__,
        "politicas": POLICY_TEXT,
        "resumen": summary,
        "casos": [{"id": c.id, "dataset": c.dataset, "familia": c.family, "origen": c.origin,
                   "clasificacion": case_class(fs),
                   "hallazgos": [{k: v for k, v in asdict(f).items() if k != "meta"} for f in fs]}
                  for c, fs in results],
        "garantias": ["Sin SQL ni valores de filtros en este reporte", "No se leyeron validación ni test",
                      "No se modificó ningún dataset", "Sin conexión a PostgreSQL ni al ERP"],
    }
    with (OUT_AUDIT / "report.json").open("x", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    suggestions = []
    for case, fs in results:
        if case.origin in ("original_gold",) and case.dataset == "staging_v2.0":
            continue  # el Gold crudo ya se propone desde gold_100
        if case.dataset == "staging_v2.0" and "TMP" in case.id:
            continue  # las variantes temporales se regeneran desde la raíz corregida
        s = suggest(case, fs, cat)
        if s:
            suggestions.append(s)
    with (OUT_FIXES / "suggested_corrections.jsonl").open("x", encoding="utf-8") as fh:
        for s in suggestions:
            fh.write(json.dumps(s, ensure_ascii=False) + "\n")
    with (OUT_FIXES / "LEEME.md").open("x", encoding="utf-8") as fh:
        fh.write("# Correcciones sugeridas (NO aplicadas)\n\n"
                 "Generadas por `src/data/audit_contract_sql_consistency.py`. Cada línea indica el SHA-256 del SQL "
                 "original, el SQL sugerido, la regla, la condición de política que debe aprobarse y una "
                 "reauditoría. Las variantes temporales no se corrigen aquí: deben regenerarse desde su raíz "
                 "corregida. Antes de aplicar: aprobar las políticas y verificar EX original/sugerido en una BD "
                 "de pruebas aislada.\n")
    (OUT_AUDIT / "report.md").write_text(markdown(summary, results), encoding="utf-8")
    print(f"\nEscrito: {OUT_AUDIT.relative_to(ROOT)}/ (report.json, report.md, findings.csv)")
    print(f"Escrito: {OUT_FIXES.relative_to(ROOT)}/suggested_corrections.jsonl ({len(suggestions)} propuestas)")
    return summary


def build_summary(results):
    s = {}
    for ds in ("gold_100", "staging_v2.0"):
        sub = [(c, fs) for c, fs in results if c.dataset == ds]
        by_rule = defaultdict(Counter)
        ids_by_rule = defaultdict(lambda: defaultdict(list))
        for c, fs in sub:
            for f in fs:
                by_rule[f.rule][f.clasificacion] += 1
                if c.id not in ids_by_rule[f.rule][f.clasificacion]:
                    ids_by_rule[f.rule][f.clasificacion].append(c.id)
        s[ds] = {
            "casos": len(sub),
            "por_clasificacion_caso": dict(Counter(case_class(fs) for _, fs in sub)),
            "por_regla": {r: dict(v) for r, v in sorted(by_rule.items())},
            "ids_por_regla": {r: {k: v for k, v in d.items()} for r, d in sorted(ids_by_rule.items())},
            "naturaleza_errores": dict(Counter(f.naturaleza for _, fs in sub for f in fs if f.clasificacion == ERROR)),
        }
    return s


def print_summary(summary):
    for ds, s in summary.items():
        print(f"\n=== {ds}: {s['casos']} casos ===")
        print(" Clasificación por caso:", s["por_clasificacion_caso"])
        print(" Naturaleza de ERROR_CONFIRMADO:", s["naturaleza_errores"])
        for r, c in s["por_regla"].items():
            print(f"  {r:28} {c}")


def markdown(summary, results) -> str:
    L = ["# Auditoría contrato JSON ↔ SQL Gold (v2.0, fase 1)", "",
         "Generado por `src/data/audit_contract_sql_consistency.py`. Sin SQL, valores de filtros ni importes.", "",
         "## Políticas de referencia", ""]
    L += [f"- **{k}**: {v}" for k, v in POLICY_TEXT.items()]
    for ds, s in summary.items():
        L += ["", f"## {ds} ({s['casos']} casos)", "", f"Clasificación por caso: `{s['por_clasificacion_caso']}`",
              "", f"Naturaleza de los errores confirmados: `{s['naturaleza_errores']}`", "",
              "| Regla | Conteo por clasificación |", "|---|---|"]
        L += [f"| {r} | {c} |" for r, c in s["por_regla"].items()]
    L += ["", "## Detalle Gold 100 (casos con hallazgos distintos de estilo)", ""]
    for c, fs in results:
        if c.dataset != "gold_100":
            continue
        rel = [f for f in fs if f.naturaleza != "ESTILO"]
        if not rel:
            continue
        L.append(f"### {c.id} — {case_class(fs)}")
        for f in rel:
            L.append(f"- `{f.rule}` **{f.clasificacion}** ({f.naturaleza}): {f.causa}. "
                     f"Corrección: {f.correccion}. Justificación: {f.justificacion} [{f.politica}]")
        L.append("")
    return "\n".join(L) + "\n"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--mode", choices=("check", "write"), default="check",
                   help="check: solo imprime; write: crea reportes nuevos sin sobrescribir")
    args = p.parse_args()
    run(write=args.mode == "write")


if __name__ == "__main__":
    sys.exit(main())
