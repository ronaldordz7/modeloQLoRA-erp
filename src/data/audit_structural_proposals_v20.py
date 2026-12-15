"""Auditoría de las propuestas estructurales v2.0 (contrato, pistas de CTE y redundancia).

Solo lectura. Reutiliza el auditor de consistencia y añade:
- Pista artificial: la evidencia ordena usar CTE (no existirá en producción).
- Necesidad de cada CTE (clasificación estructural, sin ejecutar SQL).
- Redundancia: esqueleto canónico (literales enmascarados, alias renombrados) frente al
  staging v2.0 y entre las propias propuestas.
"""
from __future__ import annotations

import re
from collections import Counter

import sqlglot
from sqlglot import exp

from data.audit_contract_sql_consistency import (
    ERROR, AMBIGUO, REVISION, Case, Catalogs, arg, audit_case, case_class, top_select,
)

CTE_CUE = re.compile(r"\b(CTE|common table expression|WITH clause|intermediate results)\b", re.I)
NECESSARY = {"REUTILIZADA", "AGREGACIONES_INDEPENDIENTES"}


def skeleton(sql: str) -> str:
    """Esqueleto estructural: literales -> ?, alias de tabla/CTE renombrados por orden de aparición."""
    ast = sqlglot.parse_one(sql, read="postgres")
    for lit in list(ast.find_all(exp.Literal)):
        lit.replace(exp.Placeholder())
    mapping = {}
    for ta in ast.find_all(exp.TableAlias):
        name = ta.name
        if name and name not in mapping:
            mapping[name] = f"t{len(mapping) + 1}"
    for node in ast.find_all(exp.TableAlias):
        if node.name in mapping:
            node.set("this", exp.to_identifier(mapping[node.name]))
    for col in ast.find_all(exp.Column):
        if col.table in mapping:
            col.set("table", exp.to_identifier(mapping[col.table]))
    for tbl in ast.find_all(exp.Table):
        if tbl.name in mapping and not tbl.args.get("alias"):
            tbl.set("this", exp.to_identifier(mapping[tbl.name]))
    return ast.sql(dialect="postgres", normalize=True)


def signature(sql: str) -> tuple:
    """Firma gruesa para detectar casi-duplicados."""
    ast = sqlglot.parse_one(sql, read="postgres")
    sel = top_select(ast)
    return (tuple(sorted({t.name for t in ast.find_all(exp.Table)})),
            len(list(ast.find_all(exp.Join))),
            tuple(sorted({type(a).__name__ for a in ast.find_all(exp.AggFunc)})),
            ast.find(exp.With) is not None,
            arg(sel, "group") is not None, arg(sel, "order") is not None, arg(sel, "limit") is not None,
            ast.find(exp.Case) is not None, len(sel.expressions))


def cte_analysis(sql: str) -> list[dict]:
    ast = sqlglot.parse_one(sql, read="postgres")
    w = arg(ast, "with")
    if w is None:
        return []
    names = [c.alias_or_name for c in w.expressions]
    outer = ast.copy()
    for key in ("with", "with_"):
        if key in outer.args:
            outer.set(key, None)
    out = []
    agg_ctes = [c for c in w.expressions if top_select(c.this).find(exp.AggFunc) is not None]
    for cte in w.expressions:
        name = cte.alias_or_name
        inner = top_select(cte.this)
        refs = sum(1 for t in outer.find_all(exp.Table) if t.name == name)
        refs += sum(1 for other in w.expressions if other is not cte
                    for t in other.this.find_all(exp.Table) if t.name == name)
        has_agg = inner.find(exp.AggFunc) is not None
        grouped = arg(inner, "group") is not None
        distinct = inner.args.get("distinct") is not None
        osel = top_select(outer)
        outer_aggs = list(osel.find_all(exp.AggFunc))
        if refs > 1:
            kind = "REUTILIZADA"
        elif len(agg_ctes) >= 2 and cte in agg_ctes and not arg(osel, "group"):
            kind = "AGREGACIONES_INDEPENDIENTES"
        elif not has_agg and not distinct and inner.find(exp.Window) is None:
            kind = "INLINABLE_FILTRO" if not outer_aggs else "INLINABLE_PREVIA_A_AGREGACION"
        elif distinct and any(isinstance(a, exp.Count) for a in outer_aggs):
            kind = "EQUIVALE_COUNT_DISTINCT"
        elif distinct and any(j.args.get("side", "").upper() == "LEFT" for j in arg(osel, "joins") or []) and any(
                isinstance(n.expression, exp.Null) for n in osel.find_all(exp.Is)):
            kind = "EQUIVALE_NOT_EXISTS"
        elif grouped and outer_aggs and arg(osel, "group") is not None and all(
                isinstance(a, exp.Sum) for a in outer_aggs) and all(
                isinstance(a, exp.Sum) for a in inner.find_all(exp.AggFunc) if not isinstance(a, exp.Count)):
            kind = "SUMA_DE_SUMAS"
        elif grouped and not outer_aggs and arg(osel, "where") is not None:
            kind = "EQUIVALE_HAVING"
        elif grouped and not outer_aggs:
            kind = "INLINABLE_AGREGADO"
        else:
            kind = "OTRA"
        out.append({"cte": name, "referencias": refs, "clase": kind, "necesaria": kind in NECESSARY})
    return out


def audit_proposals(proposals: list[Case], staging: list[Case], cat: Catalogs) -> list[dict]:
    staging_sk = {}
    for c in staging:
        staging_sk.setdefault(skeleton(c.sql), []).append(c.id)
    prop_sk = Counter(skeleton(c.sql) for c in proposals)
    prop_sig = Counter(signature(c.sql) for c in proposals)
    rows = []
    for c in proposals:
        fs = audit_case(c, cat)
        sk = skeleton(c.sql)
        ctes = cte_analysis(c.sql)
        cue = bool(CTE_CUE.search(c.evidence or ""))
        issues = []
        for f in fs:
            if f.clasificacion in (ERROR, REVISION, AMBIGUO) and f.naturaleza != "ESTILO":
                issues.append(f"{f.rule}:{f.clasificacion}:{f.causa}")
        if cue:
            issues.append("PISTA_CTE: la evidencia instruye usar CTE")
        unnecessary = [x for x in ctes if not x["necesaria"]]
        if unnecessary:
            issues.append("CTE_NO_NECESARIA: " + ", ".join(f"{x['cte']}={x['clase']}" for x in unnecessary))
        dup_staging = staging_sk.get(sk, [])
        if dup_staging:
            issues.append(f"REDUNDANTE_CON_STAGING: mismo esqueleto que {len(dup_staging)} registro(s), "
                          f"p. ej. {dup_staging[0]}")
        if prop_sk[sk] > 1:
            issues.append("REDUNDANTE_ENTRE_PROPUESTAS: esqueleto repetido")
        if prop_sig[signature(c.sql)] > 1:
            issues.append("CASI_DUPLICADO_ENTRE_PROPUESTAS: misma firma estructural")
        cls = case_class(fs)
        if cls == ERROR:
            rec = "EXCLUIR_HASTA_REDISENO"
        elif dup_staging:
            rec = "EXCLUIR_REDUNDANTE"
        elif unnecessary and (cue or ctes):
            rec = "CORREGIR_CTE (reescribir sin CTE o rediseñar para que sea necesaria; quitar pista)"
        elif cls in (REVISION, AMBIGUO) and any(not i.startswith("R16") for i in issues):
            rec = "CORREGIR_CONTRATO_O_PROYECCION"
        else:
            rec = "CANDIDATA_PENDIENTE_VALIDACION_SEMANTICA"
        rows.append({"id": c.id, "clasificacion_auditor": cls, "tiene_cte": bool(ctes), "pista_cte": cue,
                     "ctes": ctes, "esqueleto_duplicado_staging": dup_staging[:3],
                     "dominio": (c.request or {}).get("domain"),
                     "periodo": ((c.request or {}).get("time") or {}).get("start"),
                     "problemas": issues, "recomendacion": rec, "certificado": False})
    return rows
