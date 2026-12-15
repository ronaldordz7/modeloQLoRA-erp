#!/usr/bin/env python3
"""XiYanSQL v2.0 — Fase 3: revisión de políticas, plan de equivalencia ampliado y clasificación en 4 grupos.

  --step plan       evidencia P-DIM/P-METRIC/P-COMP/P-ORD/P-NULL y plan de equivalencia (sin BD)
  --step classify   clasificación definitiva de los 400 registros a partir de resultados de equivalencia

Nunca escribe datasets de entrenamiento ni modifica salidas anteriores (creación exclusiva).
No lee validación ni test. Sin conexión a bases de datos.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import sqlglot  # noqa: E402
from sqlglot import exp  # noqa: E402

from data.audit_contract_sql_consistency import (  # noqa: E402
    POLICIES, RAW_GOLD, STAGING, Case, arg, cte_map, load_catalogs, load_gold, load_staging, read_jsonl,
    resolve_expr, scope_tables, top_select,
)
from data.canonicalize_v20 import EXCLUIDO, norm, plan_case, sha  # noqa: E402

OUT_AUDIT = ROOT / "audits/v2.0_phase3"
OUT_DATA = ROOT / "data/candidates/v2.0_phase3"
CFIX = ROOT / "data/candidates/v2.0_contract_fixes/contract_candidates_0051_0057.jsonl"
COMP = ROOT / "data/candidates/v2.0_contract_fixes/comparison_drafts_7.jsonl"
APPROVED = {"P-ORD-1", "P-ORD-2"}          # transformaciones aprobadas como objetivo de diseño
INCIDENTAL = {"P-STY"}                       # propuesta: NO se aplica en grupo 2 (edición mínima)
G1, G2, G3, G4 = ("1_VERIFICADO_SIN_CAMBIOS", "2_TRANSFORMACION_APROBADA_EQUIVALENTE",
                  "3_PENDIENTE_DECISION_O_PRUEBA", "4_EXCLUIDO_TEMPORAL")

LINE_METRICS = {
    "line_debit": {"domain": "accounting", "definition": "Importe registrado en el debe de una línea de asiento.",
                   "source": "journal_entry_detail.debit", "aggregation": None, "grain": "journal_entry_detail",
                   "aggregate_counterpart": "total_debit"},
    "line_credit": {"domain": "accounting", "definition": "Importe registrado en el haber de una línea de asiento.",
                    "source": "journal_entry_detail.credit", "aggregation": None, "grain": "journal_entry_detail",
                    "aggregate_counterpart": "total_credit"},
}
METRIC_CASES = ("LB-GOLD-0040", "LB-GOLD-0089", "LB-GOLD-0093", "LB-GOLD-0094", "LB-GOLD-0095")


# --------------------------------------------------------------------------- edición textual mínima (P-ORD)

def _top_level_positions(s: str, token: str) -> list[int]:
    out, depth, in_str, up = [], 0, False, s.upper()
    for i, ch in enumerate(s):
        if ch == "'":
            in_str = not in_str
        if in_str:
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0 and up.startswith(token, i) and (i == 0 or not (s[i - 1].isalnum() or s[i - 1] == "_")):
            out.append(i)
    return out


def _split_top_commas(s: str) -> list[str]:
    parts, depth, cur, in_str = [], 0, "", False
    for ch in s:
        if ch == "'":
            in_str = not in_str
        if not in_str:
            depth += ch == "("
            depth -= ch == ")"
            if ch == "," and depth == 0:
                parts.append(cur)
                cur = ""
                continue
        cur += ch
    parts.append(cur)
    return [p.strip() for p in parts]


def minimal_order_edit(sql: str, keep_n: int) -> str | None:
    """Elimina (keep_n=0) o trunca el ORDER BY externo final, sin tocar el resto del texto."""
    s = sql.strip().rstrip(";").rstrip()
    pos = _top_level_positions(s, "ORDER BY")
    if not pos or _top_level_positions(s[pos[-1]:], "LIMIT") or _top_level_positions(s[pos[-1]:], "OFFSET"):
        return None
    head, tail = s[:pos[-1]].rstrip(), s[pos[-1] + len("ORDER BY"):].strip()
    if keep_n == 0:
        return head + ";"
    keys = _split_top_commas(tail)
    return head + " ORDER BY " + ", ".join(keys[:keep_n]) + ";"


def ast_order_transform(sql: str, keep_n: int):
    ast = sqlglot.parse_one(sql, read="postgres")
    sel = top_select(ast)
    order = arg(sel, "order")
    if keep_n == 0:
        sel.set("order", None)
    else:
        order.set("expressions", order.expressions[:keep_n])
    return ast


# --------------------------------------------------------------------------- what-if (evidencia de P-ORD y P-NULL)

def whatif_pk_tiebreak(case: Case, cat) -> str | None:
    """Sustituye/añade como desempate la PK de la entidad de la primera dimensión (solo para medir el efecto)."""
    ast = sqlglot.parse_one(case.sql, read="postgres")
    sel = top_select(ast)
    order = arg(sel, "order")
    dims = case.request.get("dimensions") or []
    if order is None or not dims or not cat.identity.get(dims[0]):
        return None
    table = cat.identity[dims[0]][0].split(".")[0]
    alias = next((a for a, t in scope_tables(sel).items() if t == table), None)
    if alias is None:
        return None
    n = max(1, len(case.request.get("order_by") or []))
    keys = order.expressions[:n] + [exp.Ordered(this=exp.column("id", table=alias), desc=False)]
    order.set("expressions", keys)
    return ast.sql(dialect="postgres")


def whatif_remove_coalesce(sql: str) -> str | None:
    ast = sqlglot.parse_one(sql, read="postgres")
    found = False
    for c in list(ast.find_all(exp.Coalesce)):
        args = c.expressions
        if len(args) == 1 and isinstance(args[0], exp.Literal) and args[0].this in ("0", "0.0"):
            c.replace(c.this.copy())
            found = True
    return ast.sql(dialect="postgres") if found else None


def whatif_remove_order(sql: str) -> str:
    ast = sqlglot.parse_one(sql, read="postgres")
    top_select(ast).set("order", None)
    return ast.sql(dialect="postgres")


def order_is_deterministic(case: Case) -> bool:
    """ORDER BY incluye una PK (columna id) de alguna tabla del scope externo."""
    ast = sqlglot.parse_one(case.sql, read="postgres")
    sel = top_select(ast)
    order = arg(sel, "order")
    if order is None:
        return False
    tables = scope_tables(sel)
    for k in order.expressions:
        srcs = resolve_expr(k.this, sel, cte_map(ast), case.schema)
        if any(s.endswith(".id") for s in srcs):
            return True
        if isinstance(k.this, exp.Column) and k.this.name == "id" and k.this.table in tables:
            return True
    return False


# --------------------------------------------------------------------------- P-DIM, P-METRIC, P-COMP

def dim_usage(gold: list[Case], cat) -> dict:
    """Columnas físicas de la tabla de cada dimensión proyectadas cuando la dimensión es explícita."""
    usage = defaultdict(Counter)
    n = Counter()
    for c in gold:
        ast = sqlglot.parse_one(c.sql, read="postgres")
        sel = top_select(ast)
        srcs = set()
        for p in sel.expressions:
            srcs |= resolve_expr(p, sel, cte_map(ast), c.schema)
        for d in c.request.get("dimensions") or []:
            ids = cat.identity.get(d)
            if not ids:
                continue
            table = ids[0].split(".")[0]
            n[d] += 1
            for s in srcs:
                if s.split(".")[0] == table:
                    usage[d][s] += 1
    out = {}
    for d, cnt in usage.items():
        ids = cat.identity[d]
        pk = [f for f in ids if f.endswith(".id")]
        out[d] = {
            "casos": n[d],
            "obligatorio": {f: cnt.get(f, 0) for f in pk},
            "predeterminado": {f: cnt.get(f, 0) for f in ids if f not in pk},
            "opcional_observado": {f: v for f, v in sorted(cnt.items(), key=lambda x: -x[1]) if f not in ids},
        }
    return out


def metric_line_check(case: Case) -> dict:
    """Coherencia de un listado por línea: intent list, sin agregación, filas = journal_entry_detail."""
    ast = sqlglot.parse_one(case.sql, read="postgres")
    sel = top_select(ast)
    tables = scope_tables(sel)
    debit_cols = [p.alias_or_name for p in sel.expressions
                  if resolve_expr(p, sel, cte_map(ast), case.schema) & {"journal_entry_detail.debit",
                                                                        "journal_entry_detail.credit"}]
    joins_ok = True
    for j in arg(sel, "joins") or []:
        on = j.args.get("on")
        if on is None:
            joins_ok = False
            continue
        # cada join debe ir de jed hacia la PK de la otra tabla (N:1, sin multiplicación)
        for eq in on.find_all(exp.EQ):
            sides = [x for x in (eq.this, eq.expression) if isinstance(x, exp.Column)]
            if len(sides) == 2 and not any(s.name == "id" and tables.get(s.table) != "journal_entry_detail"
                                           for s in sides):
                joins_ok = False
    return {
        "intent_list": case.request.get("intent") == "list",
        "sin_agregacion": ast.find(exp.AggFunc) is None and arg(sel, "group") is None,
        "grano_journal_entry_detail": "journal_entry_detail" in tables.values(),
        "joins_n_a_1_desde_linea": joins_ok,
        "columnas_debe_haber": debit_cols,
        "sujeto": case.request.get("subject"),
        "sujeto_coherente_con_grano": case.request.get("subject") == "journal_entry_detail",
    }


COMP_TYPES_REQUIRE_DERIVED = {"per_invoice_metric_difference", "per_group_quantity_comparison"}


def validate_comparison(req: dict, schema: dict, cat, comp_types: set) -> list[str]:
    """Especificación P-COMP: solo tipos del catálogo, métricas existentes y operadores del catálogo."""
    errs = []
    comp = req.get("comparison")
    if req.get("intent") != "comparison":
        return ["intent distinto de comparison"] if comp else []
    if not comp:
        return ["comparison=null con intent=comparison"]
    if set(comp) != {"metrics", "type"}:
        errs.append(f"claves no permitidas: {sorted(set(comp) - {'metrics', 'type'})}")
    if comp.get("type") not in comp_types:
        errs.append(f"tipo fuera del catálogo: {comp.get('type')}")
    ms = comp.get("metrics") or []
    if len(ms) < 2 or len(set(ms)) != len(ms):
        errs.append("se requieren ≥2 métricas distintas")
    for m in ms:
        info = cat.metrics.get(m)
        if m not in (req.get("metrics") or []):
            errs.append(f"{m} no está en request.metrics")
        if not info or info.get("status") != "enabled":
            errs.append(f"{m} no habilitada en el catálogo")
        elif re.fullmatch(r"\w+\.\w+", str(info.get("source"))):
            t, c = info["source"].split(".")
            if c not in schema.get(t, {}):
                errs.append(f"{m}: fuente {info['source']} ausente del esquema del caso")
    derived = [m for m in req.get("metrics") or [] if (cat.metrics.get(m) or {}).get("aggregation") == "computed"]
    if comp.get("type") in COMP_TYPES_REQUIRE_DERIVED:
        ok = False
        for d in derived:
            src = cat.metrics[d]["source"]
            if "-" in src and all(cat.metrics[m]["source"].split(".")[-1] in src for m in ms):
                ok = True
        if not ok:
            errs.append("tipo de diferencia sin métrica derivada del catálogo que relacione los operandos")
    if comp.get("type") == "grouped_side_by_side_comparison" and not req.get("group_by"):
        errs.append("comparación agrupada sin group_by")
    return errs


# --------------------------------------------------------------------------- pasos

def step_plan():
    cat = load_catalogs()
    gold = load_gold()
    gold_by = {c.id: c for c in gold}
    staging = load_staging()
    staging_raw = {r["id"]: r for r in read_jsonl(STAGING)}
    for d in (OUT_AUDIT, OUT_DATA):
        if d.exists():
            raise SystemExit(f"Ya existe {d.relative_to(ROOT)}: no se sobrescribe")

    plan_rows, rec_info = [], {}
    for c in staging:
        p = plan_case(c, cat)
        pol = {x.policy for x in p.changes}
        info = {"bucket_fase2": p.bucket, "politicas_cambio": sorted(pol),
                "pendientes": sorted({x.policy for x in p.pending}), "sql_original_sha": sha(p.sql_original)}
        sql_test, tipo = p.sql_original, "NINGUNO"
        n_req = len(c.request.get("order_by") or [])
        if not p.pending and not p.exclusion and pol and pol <= APPROVED | INCIDENTAL and pol & APPROVED:
            keep = 0 if "P-ORD-1" in pol else n_req
            mini = minimal_order_edit(c.sql, keep)
            ok = mini is not None and norm(sqlglot.parse_one(mini, read="postgres")) == norm(
                ast_order_transform(c.sql, keep))
            info.update(edicion_minima=mini is not None, edicion_minima_ast_ok=ok)
            if ok:
                sql_test, tipo = mini, "ORDEN_PRESENTACION"
                info["sql_g2_sha"] = sha(mini)
        elif pol - INCIDENTAL:
            sql_test, tipo = p.sql_propuesto, p.tipo_cambio  # informativo (P-DIM, P-ORD-3): queda pendiente
        rec_info[c.id] = {**info, "tipo_prueba": tipo, "sql_prueba": sql_test}
        plan_rows.append({"id": c.id, "clasificacion": p.bucket, "tipo_cambio": tipo,
                          "sql_original": p.sql_original, "sql_propuesto": sql_test,
                          "order_keys": [(o["field"], o.get("direction", "asc")) for o in c.request.get("order_by")
                                         or []],
                          "schema_text": staging_raw[c.id]["messages"][0]["content"]})

    # what-if: evidencia empírica (no son registros)
    whatifs = []
    for c in gold:
        s = top_select(sqlglot.parse_one(c.sql, read="postgres"))
        has_limit = arg(s, "limit") is not None
        if has_limit:
            w = whatif_pk_tiebreak(c, cat)
            if w:
                whatifs.append(("WHATIF-PKTIE", c, w, "SEMANTICA",
                                "LIMIT: sustituir/añadir desempate por PK (¿cambian las filas en empates?)"))
        if c.request.get("intent") == "timeseries" and not c.request.get("order_by") and arg(s, "order") is not None:
            whatifs.append(("WHATIF-NOORDER", c, whatif_remove_order(c.sql), "ORDEN_PRESENTACION",
                            "Serie temporal: quitar ORDER BY no solicitado"))
        if c.request.get("limit") is not None and not c.request.get("order_by") and arg(s, "order") is not None:
            whatifs.append(("WHATIF-NOORDER", c, whatif_remove_order(c.sql), "SEMANTICA",
                            "LIMIT con order_by=[]: quitar ORDER BY"))
    for c in gold:
        if any(x.policy == "P-NULL" for x in plan_case(c, cat).pending):
            w = whatif_remove_coalesce(c.sql)
            if w:
                whatifs.append(("WHATIF-NOCOALESCE", c, w, "SEMANTICA", "P-NULL: quitar COALESCE(…, 0)"))
    for cand in read_jsonl(CFIX):
        base = gold_by[cand["id_base"]]
        n_req = len(cand["request_candidato"].get("order_by") or [])
        mini = minimal_order_edit(base.sql, n_req)
        if mini and mini.rstrip(";") != base.sql.strip().rstrip(";"):
            whatifs.append(("CFIX-ORD2", base, mini, "ORDEN_PRESENTACION",
                            "Candidato de contrato + P-ORD-2 (edición mínima)"))
    for kind, c, sql, tipo, desc in whatifs:
        plan_rows.append({"id": f"{c.id}-{kind}", "clasificacion": "WHATIF", "tipo_cambio": tipo,
                          "sql_original": c.sql.strip(), "sql_propuesto": sql, "descripcion": desc,
                          "order_keys": [], "schema_text": staging_raw[c.id]["messages"][0]["content"]})

    # P-ORD: inventario de LIMIT / empates / series temporales en el Gold
    pord = []
    for c in gold:
        s = top_select(sqlglot.parse_one(c.sql, read="postgres"))
        lim = arg(s, "limit") is not None
        if lim or c.request.get("intent") in ("ranking", "timeseries"):
            pord.append({"id": c.id, "intent": c.request.get("intent"), "limit": c.request.get("limit"),
                         "order_by_contrato": len(c.request.get("order_by") or []),
                         "claves_sql": len(arg(s, "order").expressions) if arg(s, "order") is not None else 0,
                         "orden_determinista_por_pk": order_is_deterministic(c)})

    # P-METRIC
    metric = []
    for cid in METRIC_CASES:
        c = gold_by[cid]
        chk = metric_line_check(c)
        new_req = json.loads(json.dumps(c.request))
        new_req["metrics"] = ["line_debit" if m == "total_debit" else "line_credit" if m == "total_credit" else m
                              for m in new_req["metrics"]]
        metric.append({"id_base": cid, "coherencia": chk, "metricas_actuales": c.request["metrics"],
                       "metricas_propuestas": new_req["metrics"],
                       "cambio_sql_propuesto": "alias de salida: jed.debit AS line_debit, jed.credit AS line_credit "
                                               "(renombrado, ESQUEMA_SALIDA); sin cambiar filas ni valores",
                       "total_debit_total_credit": "sin cambios de significado (SUM en el catálogo)",
                       "estado": "PROPUESTA_PENDIENTE_APROBACION"})

    # P-COMP: validación de los 7 borradores contra la especificación
    pol = json.loads(POLICIES.read_text(encoding="utf-8"))
    comp_types = set(pol["comparison_by_subject"].values())
    comp = []
    for d in read_jsonl(COMP):
        c = gold_by[d["id_base"]]
        errs = validate_comparison(d["request_candidato"], c.schema, cat, comp_types)
        comp.append({"id_candidato": d["id_candidato"], "tipo": d["tipo_comparacion"],
                     "metricas": d["metricas_comparadas"], "derivadas": d["metricas_derivadas"],
                     "errores_especificacion": errs, "valido": not errs})

    OUT_AUDIT.mkdir(parents=True)
    OUT_DATA.mkdir(parents=True)
    _dump(OUT_DATA / "equivalence_plan_phase3.jsonl", plan_rows)
    _json(OUT_AUDIT / "record_plan_info.json", rec_info)
    _json(OUT_AUDIT / "p_dim_usage.json", dim_usage(gold, cat))
    _json(OUT_AUDIT / "p_ord_inventory.json", pord)
    _json(OUT_AUDIT / "p_metric_review.json", {"metricas_por_fila_propuestas": LINE_METRICS, "casos": metric})
    _json(OUT_AUDIT / "p_comp_validation.json", comp)
    print(f"Plan: {len(plan_rows)} entradas ({len(whatifs)} what-if) | P-ORD: {len(pord)} | P-COMP válidos: "
          f"{sum(x['valido'] for x in comp)}/{len(comp)} | P-METRIC: {len(metric)}")
    print("G2 candidatos (edición mínima verificada):",
          sum(1 for v in rec_info.values() if v.get("edicion_minima_ast_ok")))


def assign_group(info: dict, eq: dict | None) -> tuple[str, str]:
    """Regla de clasificación (función pura, probada)."""
    if info["bucket_fase2"] == EXCLUIDO:
        return G4, "Contrato con campo inexistente; pendiente de candidato de contrato"
    if eq is None:
        return G3, "Sin resultado de equivalencia/ejecución"
    if eq["estado"] == "ERROR_EJECUCION":
        return G3, f"Error de ejecución en PostgreSQL local: {eq['errores']}"
    if info["pendientes"]:
        return G3, "Pendiente: " + ", ".join(info["pendientes"])
    changes = set(info["politicas_cambio"]) - INCIDENTAL
    if not changes:
        if not eq["escenarios_con_filas"]:
            return G3, "Verificación incompleta: el SQL no devolvió filas en ningún escenario sintético"
        return G1, "Sin cambios requeridos; contrato coherente y SQL ejercitado con filas; se conserva el original"
    if changes <= APPROVED and info.get("edicion_minima_ast_ok"):
        if eq["estado"] == "EQUIVALENTE_EN_ESCENARIOS":
            return G2, "P-ORD aprobada, edición mínima verificada por AST y EX local no vacía"
        return G3, f"Equivalencia no demostrada: {eq['estado']}"
    return G3, "Transformación condicionada a política no aprobada: " + ", ".join(sorted(changes - APPROVED))


def step_classify(eq_path: Path):
    info = json.loads((OUT_AUDIT / "record_plan_info.json").read_text(encoding="utf-8"))
    eq = json.loads(eq_path.read_text(encoding="utf-8"))
    # P-ORD-2b: rankings con LIMIT sin desempate por PK dependen de una decisión pendiente (raíz y variantes).
    nondet = {x["id"] for x in json.loads((OUT_AUDIT / "p_ord_inventory.json").read_text(encoding="utf-8"))
              if x["limit"] is not None and not x["orden_determinista_por_pk"]}
    for rid, inf in info.items():
        if rid.split("-TMP-")[0] in nondet and "P-ORD-2b" not in inf["pendientes"]:
            inf["pendientes"] = sorted(inf["pendientes"] + ["P-ORD-2b"])
    staging_raw = {r["id"]: r for r in read_jsonl(STAGING)}
    out_csv = OUT_AUDIT / "classification_400.csv"
    if out_csv.exists():
        raise SystemExit("Clasificación existente: no se sobrescribe")
    rows, groups = [], defaultdict(list)
    for rid, inf in info.items():
        g, why = assign_group(inf, eq.get(rid))
        e = eq.get(rid) or {}
        rows.append({"id": rid, "grupo": g, "motivo": why, "bucket_fase2": inf["bucket_fase2"],
                     "politicas_cambio": ";".join(inf["politicas_cambio"]), "pendientes": ";".join(inf["pendientes"]),
                     "estado_ex_local": e.get("estado", "SIN_EJECUTAR"),
                     "escenarios_con_filas": len(e.get("escenarios_con_filas", [])),
                     "escenarios_con_diferencias": ";".join(e.get("escenarios_con_diferencias", [])),
                     "sha256_sql_original": inf["sql_original_sha"], "sha256_sql_registro": inf.get("sql_g2_sha", "")
                     if g == G2 else inf["sql_original_sha"]})
        raw = staging_raw[rid]
        sql = inf["sql_prueba"] if g == G2 else raw["messages"][1]["content"]
        groups[g].append({"id": rid, "dialect": raw["dialect"], "contract_version": raw["contract_version"],
                          "messages": [raw["messages"][0], {"role": "assistant", "content": sql}],
                          "trace": {"grupo": g, "motivo": why, "certificado_negocio": False,
                                    "sha256_sql": sha(sql)}})
    with out_csv.open("x", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    for g, recs in groups.items():
        _dump(OUT_DATA / f"group_{g}.jsonl", recs)
    summary = Counter(r["grupo"] for r in rows)
    detail = Counter((("saldo" if r["id"].startswith("LB-V183") else "variante" if "-TMP-" in r["id"] else "gold"),
                      r["grupo"]) for r in rows)
    manifest = {"version": "v2.0_phase3_clasificacion", "no_es_dataset_de_entrenamiento": True,
                "equivalencia": str(eq_path.relative_to(ROOT)), "equivalencia_sha256": _fhash(eq_path),
                "entradas_sha256": {str(p.relative_to(ROOT)): _fhash(p) for p in (RAW_GOLD, STAGING, CFIX, COMP)},
                "grupos": dict(summary), "por_origen": {f"{a}|{b}": n for (a, b), n in sorted(detail.items())},
                "salidas_sha256": {str(p.relative_to(ROOT)): _fhash(p) for p in sorted(OUT_DATA.glob("group_*.jsonl"))
                                   } | {str(out_csv.relative_to(ROOT)): _fhash(out_csv)}}
    _json(OUT_DATA / "manifest_phase3.json", manifest)
    print(json.dumps({"grupos": dict(summary), "por_origen": manifest["por_origen"]}, ensure_ascii=False, indent=1))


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
    p.add_argument("--step", choices=("plan", "classify"), required=True)
    p.add_argument("--equivalence", type=Path)
    a = p.parse_args()
    if a.step == "plan":
        step_plan()
    else:
        if not a.equivalence:
            raise SystemExit("--equivalence requerido")
        step_classify(a.equivalence.resolve())


if __name__ == "__main__":
    main()
