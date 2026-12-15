"""Fase 2: plan de transformación canónica por caso (solo propuestas, nunca escribe datasets).

Aplica únicamente cambios demostrables a nivel AST bajo políticas aprobadas
(configs/canonical_policies_v2.0.json). Todo lo demás queda como pendiente.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp

from data.audit_contract_sql_consistency import (
    AMBIGUO, REVISION, Case, Catalogs, arg, audit_case, case_class, cte_map, resolve_expr, scope_tables,
    top_select, unqualified,
)

CHANGE_RANK = {"NINGUNO": 0, "ESTILO": 1, "ORDEN_PRESENTACION": 2, "ESQUEMA_SALIDA": 3, "CONTRATO": 4,
               "SEMANTICA": 5}
CANONICO = "CANONICO_VERIFICABLE"
PENDIENTE = "PENDIENTE_APROBACION"
EXCLUIDO = "EXCLUIDO_TEMPORAL"


@dataclass
class Change:
    policy: str
    tipo: str
    descripcion: str
    verificacion: str


@dataclass
class Pending:
    policy: str
    motivo: str
    opciones: str
    negocio: bool
    tipo_potencial: str


@dataclass
class Plan:
    id: str
    estado_auditoria: str
    sql_original: str
    sql_propuesto: str
    changes: list = field(default_factory=list)
    pending: list = field(default_factory=list)
    exclusion: str | None = None
    invariantes_ok: bool = True
    invariantes_detalle: str = ""

    @property
    def bucket(self) -> str:
        if self.exclusion:
            return EXCLUIDO
        return PENDIENTE if self.pending or not self.invariantes_ok else CANONICO

    @property
    def tipo_cambio(self) -> str:
        kinds = [c.tipo for c in self.changes] or ["NINGUNO"]
        return max(kinds, key=CHANGE_RANK.get)

    @property
    def tipo_potencial(self) -> str:
        kinds = [p.tipo_potencial for p in self.pending] or ["NINGUNO"]
        return max(kinds, key=CHANGE_RANK.get)


_CFG = None


def output_override(case_id: str):
    global _CFG
    if _CFG is None:
        import json
        from pathlib import Path
        _CFG = json.loads((Path(__file__).resolve().parents[2] / "configs/canonical_policies_v2.0.json")
                          .read_text(encoding="utf-8"))
    for ov in _CFG.get("output_contract_overrides", {}).values():
        if case_id.startswith(ov["id_prefix"]):
            return ov
    return None


def sha(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def render(ast) -> str:
    s = ast.sql(dialect="postgres")
    s = re.sub(r"CAST\('([^']*)' AS DATE\)", r"DATE '\1'", s)
    s = re.sub(r"CAST\('([^']*)' AS TIMESTAMP\)", r"TIMESTAMP '\1'", s)
    # Formas naturales equivalentes (verificadas por el round-trip del AST en invariant_check).
    s = re.sub(r"\bNOT ([A-Za-z_][\w]*\.[A-Za-z_]\w*|[A-Za-z_]\w*) IS NULL\b", r"\1 IS NOT NULL", s)
    s = re.sub(r"DATE_TRUNC\('([A-Z]+)'", lambda m: f"DATE_TRUNC('{m.group(1).lower()}'", s)
    return s if s.endswith(";") else s + ";"


def norm(ast) -> str:
    return ast.sql(dialect="postgres", normalize=True)


def _not_null_columns(sel) -> set:
    """Columnas (sin calificador) con predicado IS NOT NULL en el WHERE externo."""
    where = arg(sel, "where")
    out = set()
    if where is None:
        return out
    for n in where.find_all(exp.Not):
        if isinstance(n.this, exp.Is) and isinstance(n.this.expression, exp.Null) and isinstance(n.this.this,
                                                                                                    exp.Column):
            out.add(n.this.this.name)
    return out


def _key_provably_not_null(key, sel) -> bool:
    proj = {p.alias_or_name: p for p in sel.expressions}
    target = key
    if isinstance(key, exp.Column) and not key.table and key.name in proj:
        target = proj[key.name].this if isinstance(proj[key.name], exp.Alias) else proj[key.name]
    if isinstance(target, exp.Count):
        return True
    if isinstance(target, (exp.Sum, exp.Avg, exp.Min, exp.Max)):
        cols = list(target.find_all(exp.Column))
        nn = _not_null_columns(sel)
        return bool(cols) and all(c.name in nn for c in cols) and arg(sel, "group") is not None
    return False


def _pk_of_ranked_entity(keys, sel, ctes, schema) -> bool:
    for k in keys:
        srcs = resolve_expr(k.this, sel, ctes, schema)
        if not srcs or not all(s.endswith(".id") for s in srcs):
            return False
    return True


def invariant_check(orig, new, allowed: set) -> tuple[bool, str]:
    """Verificación independiente: solo cambian las cláusulas permitidas."""
    so, sn = top_select(orig), top_select(new)
    problems = []
    for key in ("from", "joins", "where", "having", "limit", "with", "distinct"):
        a, b = arg(so, key), arg(sn, key)
        na = [norm(x) for x in a] if isinstance(a, list) else (norm(a) if a is not None else None)
        nb = [norm(x) for x in b] if isinstance(b, list) else (norm(b) if b is not None else None)
        if na != nb:
            problems.append(key)
    po = [norm(p) for p in so.expressions]
    pn = [norm(p) for p in sn.expressions]
    it = iter(po)
    if not all(any(x == y for y in it) for x in pn):
        problems.append("projection_not_subsequence")
    elif po != pn and "projection" not in allowed:
        problems.append("projection")
    go = [norm(g) for g in (arg(so, "group").expressions if arg(so, "group") is not None else [])]
    gn = [norm(g) for g in (arg(sn, "group").expressions if arg(sn, "group") is not None else [])]
    if not set(gn) <= set(go) or (go != gn and "group" not in allowed):
        problems.append("group")
    oo = [norm(k.this) for k in (arg(so, "order").expressions if arg(so, "order") is not None else [])]
    on = [norm(k.this) for k in (arg(sn, "order").expressions if arg(sn, "order") is not None else [])]
    if on != oo[:len(on)] or (oo != on and "order" not in allowed):
        problems.append("order")
    if norm(new) != norm(sqlglot.parse_one(render(new), read="postgres")):
        problems.append("render_roundtrip")
    return (not problems), ",".join(problems)


def plan_case(case: Case, cat: Catalogs) -> Plan:
    findings = audit_case(case, cat)
    plan = Plan(case.id, case_class(findings), case.sql.strip(), case.sql.strip())
    req = case.request or {}
    ast = sqlglot.parse_one(case.sql, read="postgres")
    orig = ast.copy()
    sel = top_select(ast)
    ctes = cte_map(ast)
    order = arg(sel, "order")
    has_limit = arg(sel, "limit") is not None
    distinct_on = isinstance(sel.args.get("distinct"), exp.Distinct) and sel.args["distinct"].args.get("on")
    allowed = set()
    by_rule = {}
    for f in findings:
        by_rule.setdefault(f.rule, []).append(f)

    # --- contrato con campo de orden no declarado -> exclusión temporal + candidato de contrato
    for f in by_rule.get("R02_ORDER_NO_COINCIDE", []):
        if "no es métrica, dimensión ni campo conocido" in f.causa:
            plan.exclusion = "order_by referencia un campo inexistente en el contrato; ver candidato de contrato"
            plan.pending.append(Pending("P-ORD-1", f.causa, "Aprobar el candidato de contrato con el campo corregido",
                                        False, "CONTRATO"))
        elif "no define la columna de orden" in f.causa:
            plan.pending.append(Pending("P-ORD-4", f.causa, "Definir la columna canónica de orden por dimensión",
                                        True, "ORDEN_PRESENTACION"))
        elif f.clasificacion in (REVISION,):
            plan.pending.append(Pending("P-ORD-4", f.causa, "Revisión manual", False, "ORDEN_PRESENTACION"))

    # --- P-ORD-1
    if "R01_ORDER_NO_SOLICITADO" in by_rule and order is not None:
        if has_limit:
            plan.pending.append(Pending("P-ORD-1", "order_by=[] con LIMIT: el orden decide qué filas se devuelven",
                                        "Candidato de contrato que declare order_by (y desempate P-ORD-2b)", False,
                                        "CONTRATO"))
        elif req.get("intent") == "timeseries":
            plan.pending.append(Pending("P-ORD-1", "Serie temporal con order_by=[]",
                                        "Declarar orden cronológico en el contrato, o eliminar ORDER BY", True,
                                        "ORDEN_PRESENTACION"))
        elif distinct_on:
            plan.pending.append(Pending("P-ORD-1", "DISTINCT ON depende del orden", "Revisión manual", False,
                                        "SEMANTICA"))
        else:
            sel.set("order", None)
            allowed.add("order")
            plan.changes.append(Change("P-ORD-1", "ORDEN_PRESENTACION", "Eliminar ORDER BY no solicitado",
                                       "AST: solo desaparece ORDER BY; EX: multiconjunto idéntico"))

    # --- P-ORD-2
    order = arg(sel, "order")
    n_req = len(req.get("order_by") or [])
    if "R04_ORDER_DESEMPATE" in by_rule and order is not None:
        extra = order.expressions[n_req:]
        if not has_limit:
            order.set("expressions", order.expressions[:n_req])
            allowed.add("order")
            plan.changes.append(Change("P-ORD-2", "ORDEN_PRESENTACION",
                                       f"Eliminar {len(extra)} desempate(s) no solicitados",
                                       "EX: multiconjunto idéntico y orden por las claves solicitadas"))
        elif _pk_of_ranked_entity(extra, sel, ctes, case.schema):
            pass  # P-ORD-2b: desempate por PK documentado
        else:
            plan.pending.append(Pending("P-ORD-2", "Desempate no-PK con LIMIT: cambiarlo altera filas en empates",
                                        "Conservar, sustituir por PK (P-ORD-2b) o quitar; verificar con escenario "
                                        "de empates", True, "SEMANTICA"))

    # --- P-ORD-3 (NULLS)
    order = arg(sel, "order")
    if "R05_NULLS_ORDER" in by_rule and order is not None:
        for k in order.expressions:
            if re.search(r"NULLS", k.sql(dialect="postgres"), re.I) or k.args.get("nulls_first") is not None:
                if _key_provably_not_null(k.this, sel):
                    k.set("nulls_first", bool(k.args.get("desc")))  # predeterminado PostgreSQL
                    allowed.add("order")
                    plan.changes.append(Change("P-ORD-3", "ESTILO",
                                               "Eliminar NULLS FIRST/LAST sin efecto (clave no nula demostrable)",
                                               "Demostración: agregado sobre columna filtrada IS NOT NULL"))
                else:
                    plan.pending.append(Pending("P-ORD-3", "NULLS FIRST/LAST con clave posiblemente nula",
                                                "Decidir posición de NULL", True, "ORDEN_PRESENTACION"))

    # --- P-DIM / P-ATTR
    order = arg(sel, "order")
    used_in_order = set()
    if order is not None:
        for c in order.find_all(exp.Column):
            used_in_order.add(c.name)
    group = arg(sel, "group")
    tables = scope_tables(sel)
    for f in by_rule.get("R08_COLUMNA_NO_JUSTIFICADA", []):
        col = f.meta.get("column")
        if f.clasificacion == AMBIGUO and f.naturaleza == "PROYECCION":
            proj = next((p for p in sel.expressions if p.alias_or_name == col), None)
            inner = proj.this if isinstance(proj, exp.Alias) else proj
            blocked = None
            if proj is None:
                blocked = "columna no localizada"
            elif col in used_in_order or (isinstance(inner, exp.Column) and inner.name in used_in_order):
                blocked = "la columna se usa en ORDER BY"
            elif sel.args.get("distinct") is not None:
                blocked = "DISTINCT: quitar columnas cambia filas"
            elif group is not None and any(unqualified(g) == unqualified(inner) for g in group.expressions):
                tbl = tables.get(inner.table, inner.table) if isinstance(inner, exp.Column) else None
                pk = any(isinstance(g, exp.Column) and g.name == "id" and tables.get(g.table, g.table) == tbl
                         for g in group.expressions)
                if not pk:
                    blocked = "en GROUP BY sin la PK de su tabla: cambiaría la granularidad"
            if blocked:
                plan.pending.append(Pending("P-DIM", f"{f.causa} ({blocked})", "Revisión técnica", False,
                                            "ESQUEMA_SALIDA"))
                continue
            sel.set("expressions", [p for p in sel.expressions if p is not proj])
            allowed.add("projection")
            if group is not None and isinstance(inner, exp.Column):
                group.set("expressions", [g for g in group.expressions if unqualified(g) != unqualified(inner)])
                allowed.add("group")
            plan.changes.append(Change("P-DIM", "ESQUEMA_SALIDA", f"Eliminar atributo de dimensión '{col}' fuera "
                                       "del catálogo", "EX: proyección del original sobre columnas conservadas"))
        elif f.clasificacion == AMBIGUO and "identidad del sujeto" in f.causa:
            pass  # P-ATTR: identidad catalogada del sujeto, se conserva
        elif f.clasificacion == AMBIGUO:
            plan.pending.append(Pending("P-ATTR", f.causa, "Declarar campos de salida", True, "ESQUEMA_SALIDA"))
        elif f.clasificacion == REVISION:
            plan.pending.append(Pending("P-ATTR", f.causa, "Conservar con catálogo de atributos, o eliminar",
                                        True, "ESQUEMA_SALIDA"))

    # contrato de salida externo (p. ej. saldo_cuenta) prevalece sobre P-DIM
    override = output_override(case.id)
    if override is not None:
        got = [p.alias_or_name for p in top_select(orig).expressions]
        if got != override["output_fields"]:
            plan.pending.append(Pending("P-DIM-EXC", f"Proyección {got} distinta del contrato de salida externo",
                                        "Ajustar al contrato externo", False, "ESQUEMA_SALIDA"))
    # identidad de dimensión faltante (no se añade automáticamente)
    srcs = set()
    for p in top_select(orig).expressions:
        srcs |= resolve_expr(p, top_select(orig), cte_map(orig), case.schema)
    for d in (req.get("dimensions") or []) if override is None else []:
        missing = [x for x in cat.identity.get(d, []) if x not in srcs]
        if missing and cat.identity.get(d):
            plan.pending.append(Pending("P-DIM", f"Faltan campos de identidad de '{d}': {', '.join(missing)}",
                                        "Añadirlos (revisar joins/GROUP BY) o ajustar el catálogo", False,
                                        "ESQUEMA_SALIDA"))

    for f in by_rule.get("R07_METRICA_NO_PROYECTADA", []):
        if f.clasificacion == AMBIGUO:
            plan.pending.append(Pending("P-METRIC", f.causa, "Revisión individual (ver matriz)", True, "CONTRATO"))
    for f in by_rule.get("R09_AGREGACION", []):
        if f.clasificacion == AMBIGUO:
            plan.pending.append(Pending("P-METRIC", f.causa, "Definir métrica por entidad/fila en el catálogo", True,
                                        "CONTRATO"))
    for f in by_rule.get("R10_COALESCE", []):
        if f.clasificacion == AMBIGUO:
            plan.pending.append(Pending("P-NULL", f.causa, "Definir null_by_metric para este contexto", True,
                                        "SEMANTICA"))
    for f in by_rule.get("R18_CONTRATO", []):
        if "comparison=null" in f.causa:
            plan.pending.append(Pending("P-COMP", f.causa, "Revisar borrador de comparación (catálogo)", True,
                                        "CONTRATO"))
        elif f.clasificacion != "CORRECTO":
            plan.pending.append(Pending("P-MET", f.causa, "Catalogar", True, "CONTRATO"))

    # --- P-STY: serialización canónica (siempre verificable por AST)
    proposed = render(ast)
    ok, detail = invariant_check(orig, sqlglot.parse_one(proposed, read="postgres"), allowed)
    plan.invariantes_ok, plan.invariantes_detalle = ok, detail
    if render(orig).rstrip(";").strip() != case.sql.strip().rstrip(";").strip():
        if norm(sqlglot.parse_one(render(orig), read="postgres")) != norm(orig):
            plan.invariantes_ok, plan.invariantes_detalle = False, (detail + ",style_roundtrip").strip(",")
        plan.changes.append(Change("P-STY", "ESTILO", "Serialización canónica (AS, mayúsculas, espaciado)",
                                   "AST re-parseado idéntico"))
    if not plan.changes and proposed.rstrip(";") != case.sql.strip().rstrip(";"):
        raise AssertionError(f"{case.id}: el SQL cambió sin cambios registrados")
    plan.sql_propuesto = proposed
    return plan
