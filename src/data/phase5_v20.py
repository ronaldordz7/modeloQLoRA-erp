#!/usr/bin/env python3
"""XiYanSQL v2.0 — Fase 5: contaminación entrenamiento/validación, catálogos P-DIM-OPC y P-ATTR,
integridad de equivalencias y plan de escalado del benchmark.

  --step contamination   diagnóstico de firmas/esqueleto compartidos (solo IDs y metadatos; sin SQL de validación)
  --step attributes      catálogos candidatos + simulación de desbloqueo (sin modificar datasets)
  --step integrity       informe de equivalencias separado por dimensión (desde resultados existentes)
  --step scaling         composición del piloto, huecos hasta 90 y lotes propuestos

Nunca lee el test congelado. La validación histórica se usa solo para auditar procedencia.
"""
from __future__ import annotations

import argparse
import csv
import glob
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import sqlglot  # noqa: E402

from data.audit_contract_sql_consistency import (  # noqa: E402
    audit_case, cte_map, load_gold, load_staging, parse_prompt, resolve_expr, top_select,
)

OUT = ROOT / "audits/v2.0_phase5"
VAL = ROOT / "data/raw/xiyansql_v1.6.3/splits/validation_7_frozen.jsonl"
RAW = ROOT / "data/raw/xiyansql_v1.6.3/splits/train_100.jsonl"
FORBIDDEN = ("test_7_frozen", "legacy_test_7_frozen", "test_xiyansql")


def _read(p: Path):
    if any(t in p.name for t in FORBIDDEN):
        raise RuntimeError(f"Prohibido: {p}")
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def _write(name: str, obj):
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / name
    with p.open("x", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2, default=str)
    return p


def rsig(q):
    return (q.get("subject"), q.get("intent"), tuple(sorted(q.get("metrics") or [])),
            tuple(sorted(q.get("conditions") or [])))


# =========================================================================== 1. contaminación

def step_contamination():
    from data.audit_structural_proposals_v20 import skeleton
    raw = {r["id"]: r for r in _read(RAW)}
    H = []
    for f in sorted(glob.glob(str(ROOT / "data/processed/*/train_xiyansql.jsonl"))):
        if "v2.0_safe" in f:
            continue
        for r in _read(Path(f)):
            H.append((Path(f).parent.name, r["id"], parse_prompt(r["messages"][0]["content"])[0],
                      r["messages"][1]["content"]))
    for r in raw.values():
        H.append(("raw_train_100", r["id"], r["request"], r["sql"]))
    sk_cache = {}

    def sk(s):
        if s not in sk_cache:
            try:
                sk_cache[s] = skeleton(s)
            except Exception:  # noqa: BLE001
                sk_cache[s] = None
        return sk_cache[s]

    cases = []
    for v in _read(VAL):
        sig = rsig(v["request"])
        hits = [(ds, i, q) for ds, i, q, _ in H if rsig(q) == sig]
        roots = Counter(re.match(r"(LB-GOLD-\d{4})", i).group(1) for _, i, _ in hits if i.startswith("LB-GOLD"))
        detail = []
        for root in roots:
            rm, rq = raw[root]["metadata"], raw[root]["request"]
            detail.append({"familia_entrenamiento": root, "registros": roots[root],
                           "template_id_igual": rm.get("template_id") == v["metadata"].get("template_id"),
                           "sql_family_igual": rm.get("sql_family") == v["metadata"].get("sql_family"),
                           "leakage_group_entrenamiento": rm.get("leakage_group"),
                           "creada_tras_diagnosticos_validacion": bool(rm.get("created_after_validation_diagnostics")),
                           "difiere_en": [k for k in ("dimensions", "group_by", "filters", "time", "order_by", "limit",
                                                      "comparison") if v["request"].get(k) != rq.get(k)]})
        vsk = sk(v["sql"])
        sk_hits = [{"dataset": ds, "id": i, "periodo_distinto": (q.get("time") or {}) != (v["request"].get("time") or {})}
                   for ds, i, q, s in H if vsk and sk(s) == vsk]
        cases.append({"validacion_id": v["id"], "leakage_group": v["metadata"].get("leakage_group"),
                      "registros_entrenamiento_misma_firma": len(hits),
                      "ids_unicos_misma_firma": len({i for _, i, _ in hits}), "familias_raiz": detail,
                      "esqueleto_compartido": sk_hits})
    gen = json.loads((ROOT / "data/gold/v1.7.1_semantic_candidates/generation_report.json").read_text(encoding="utf-8"))
    after = Counter(bool(r["metadata"].get("created_after_validation_diagnostics")) for r in raw.values())
    report = {
        "alcance": "Solo IDs y metadatos; no se reproduce contenido de la validación. Test congelado no abierto.",
        "casos": cases,
        "resumen": {
            "ids_unicos_con_firma_de_solicitud_compartida": sum(c["ids_unicos_misma_firma"] for c in cases),
            "familias_raiz_de_entrenamiento_implicadas": sorted({d["familia_entrenamiento"] for c in cases
                                                                for d in c["familias_raiz"]}),
            "validacion_afectada_por_firma": [c["validacion_id"] for c in cases if c["familias_raiz"]],
            "esqueletos_compartidos": [(c["validacion_id"], h["id"], h["dataset"]) for c in cases
                                       for h in c["esqueleto_compartido"]],
            "gold_train_creado_tras_diagnosticos_de_validacion": after.get(True, 0),
            "generador_v1.7.1": {"validation_used_for_generation": gen.get("validation_used_for_generation"),
                                 "metodo_que_produjo_el_esqueleto": "whole_period_metric"},
        },
        "diagnostico": {
            "firmas": "Coincidencia estructural: misma métrica+sujeto+intención con distinto template_id, sql_family, "
                      "dimensiones/agrupación y período. Inevitable con ~40 métricas; no es reutilización de familias.",
            "esqueleto": "Colisión por derivación: la variante sintética LB-GOLD-0059-SEM-whole_period_metric-00 (solo "
                         "en v1.7.1) eliminó la dimensión de una familia de entrenamiento y reprodujo la forma SQL de "
                         "un caso de validación con otro mes. El generador declara no usar la validación: colisión "
                         "accidental, pero el caso deja de ser independiente para el modelo v1.7.1.",
            "sesgo_de_diseno": "65 de 100 Gold de entrenamiento se crearon después de diagnósticos sobre la validación "
                               "(README: validación usada para diagnóstico y selección). Sin solapamiento de datos, "
                               "pero la validación es un conjunto de desarrollo con sesgo optimista.",
        },
        "recomendacion": [
            "Mantener los 7 casos solo como diagnóstico de desarrollo, nunca como métrica de generalización.",
            "Añadir advertencia: sesgo de diseño (65/100 Gold derivados tras sus diagnósticos) y colisión de esqueleto "
            "para v1.7.1 en el caso de recuento de pedidos.",
            "No seleccionar hiperparámetros ni datos por su resultado; usar dev_v2 para desarrollo y el test congelado "
            "una sola vez al final.",
        ],
    }
    p = _write("contamination_train_validation.json", report)
    print(json.dumps(report["resumen"], ensure_ascii=False, indent=1))
    print("->", p.relative_to(ROOT))


# =========================================================================== 2. P-DIM-OPC y P-ATTR

DOC_TABLES = {"sales_invoice", "purchase_invoice"}
METRIC_SOURCE_ATTRS = {"sales_invoice.total_amount": "invoiced_sales_total",
                       "purchase_invoice.total_amount": "purchase_invoiced_total"}
CATALOG = {
    "version": "phase5-candidate",
    "estado": "PROPUESTA — ninguna aprobación de negocio otorgada",
    "P-DIM-OPC": {
        "sales_invoice|purchase_invoice": {
            "obligatorio": ["id"], "predeterminado": ["series", "number", "voucher_type"],
            "predeterminado_contextual": {"issued_at": "R-DOC-DATE: fecha propia del documento cuando cada fila de "
                                                       "salida es un documento (intent list/detail/comparison con la "
                                                       "factura como dimensión). Uso observado: 8/10 ventas, 6/8 compras."},
            "metrica_no_atributo": {"total_amount": "R-METRIC-SOURCE: es la fuente de invoiced_sales_total / "
                                                    "purchase_invoiced_total; se rige por request.metrics. PENDIENTE: "
                                                    "añadir la métrica al contrato o eliminar la columna."},
            "opcional_solicitable": {"subtotal": "desglose tributario; sin métrica catalogada. PENDIENTE",
                                     "igv": "desglose tributario; sin métrica catalogada. PENDIENTE"}},
        "supply": {"obligatorio": ["id"], "predeterminado": ["name", "unit_of_measure"],
                   "opcional_solicitable": {"type": "R-DIM-ATTR: solicitable como dimensión supply_type. Uso observado "
                                                     "5/20; conservar o eliminar es decisión PENDIENTE"}},
        "accounting_account": {"obligatorio": ["id"], "predeterminado": ["code", "name"],
                               "opcional_solicitable": {"type": "R-DIM-ATTR: solicitable como dimensión account_type. "
                                                                 "PENDIENTE"}},
    },
    "P-ATTR": {
        "identificador_de_fila": {"regla": "R-ROW-PK: la PK de la entidad que forma cada fila del listado es "
                                           "predeterminada (journal_entry_detail.id, inventory_movement.id, "
                                           "purchase_order_item.id)", "estado": "PROPUESTA_TECNICA"},
        "fecha_del_evento": {"regla": "R-EVENT-DATE: inventory_movement.moved_at es predeterminada en listados de "
                                      "movimientos con ventana temporal sobre esa fecha", "estado": "PROPUESTA_TECNICA"},
        "metricas_por_fila": {"regla": "Solo si se solicitan en metrics (line_debit/line_credit, "
                                       "inventory_movement_quantity); quantity_received/unit_price no solicitados "
                                       "quedan PENDIENTES", "estado": "PROPUESTA_TECNICA"},
        "texto_libre_operativo": {"columnas": ["journal_entry_detail.description", "inventory_movement.reason"],
                                  "evidencia_observada": "5/5 listados de líneas contables y 2/2 de movimientos",
                                  "estado": "APROBACION_NEGOCIO_PENDIENTE",
                                  "motivo": "el contrato y los catálogos no lo definen; la frecuencia observada no basta"},
        "costos_operativos": {"columnas": ["inventory_movement.unit_cost", "purchase_order_item.unit_price"],
                              "estado": "APROBACION_NEGOCIO_PENDIENTE"},
        "fk_sin_dimension": {"columnas": ["journal_entry_detail.account_id"],
                             "regla": "R-FK-NODIM: un id de entidad no solicitada como dimensión no es predeterminado",
                             "estado": "APROBACION_NEGOCIO_PENDIENTE (eliminar o declarar la dimensión)"},
    },
}


def attr_rule(src: str, req: dict, row_tables: set) -> tuple[str, str]:
    """Devuelve (estado, regla) para una columna bloqueada por P-DIM-OPC o P-ATTR."""
    t, c = src.split(".")
    dims = set(req.get("dimensions") or [])
    if t in DOC_TABLES and c == "issued_at":
        if req.get("intent") in ("list", "detail", "comparison") and t in dims:
            return "DESBLOQUEADO_PROPUESTA", "R-DOC-DATE"
        return "PENDIENTE", "R-DOC-DATE fuera de contexto documental"
    if src in METRIC_SOURCE_ATTRS:
        return "PENDIENTE", "R-METRIC-SOURCE"
    if c == "id" and t in row_tables:
        return "DESBLOQUEADO_PROPUESTA", "R-ROW-PK"
    if src == "inventory_movement.moved_at" and req.get("intent") == "list" and req.get("time"):
        return "DESBLOQUEADO_PROPUESTA", "R-EVENT-DATE"
    if c == "type":
        return "PENDIENTE", "R-DIM-ATTR"
    if t in DOC_TABLES and c in ("subtotal", "igv"):
        return "PENDIENTE", "desglose_tributario"
    if src == "purchase_order_item.quantity_received":
        return "PENDIENTE", "metrica_por_fila_no_solicitada"
    if src in ("journal_entry_detail.description", "inventory_movement.reason"):
        return "PENDIENTE", "texto_libre_operativo"
    if src in ("inventory_movement.unit_cost", "purchase_order_item.unit_price"):
        return "PENDIENTE", "costos_operativos"
    if c.endswith("_id"):
        return "PENDIENTE", "R-FK-NODIM"
    return "PENDIENTE", "sin_regla"


def step_attributes():
    from data.phase4_v20 import load_catalogs_phase4
    cat4, _, _ = load_catalogs_phase4()
    res = {json.loads(l)["id"]: json.loads(l) for l in
           (ROOT / "data/candidates/v2.0_phase4/resolutions_400.jsonl").read_text(encoding="utf-8").splitlines()}
    out, summary = [], Counter()
    rule_use = Counter()
    for c in load_staging():
        r = res[c.id]
        blocked = {i["policy"] for i in r["items"] if i["estado"] == "BLOQUEADA"}
        if not blocked & {"P-DIM-OPC", "P-ATTR"}:
            continue
        ast = sqlglot.parse_one(c.sql, read="postgres")
        sel = top_select(ast)
        metric_src = {(cat4.metrics.get(m) or {}).get("source") for m in c.request.get("metrics") or []}
        row_tables = {c.request.get("subject")} | {s.split(".")[0] for s in metric_src if s and "." in s}
        decisions = []
        for f in audit_case(c, cat4):
            if f.rule != "R08_COLUMNA_NO_JUSTIFICADA" or "identidad del sujeto" in f.causa or f.clasificacion == "CORRECTO":
                continue
            p = next((p for p in sel.expressions if p.alias_or_name == f.meta.get("column")), None)
            srcs = sorted(resolve_expr(p, sel, cte_map(ast), c.schema)) if p is not None else []
            st, rule = attr_rule(srcs[0], c.request, row_tables) if len(srcs) == 1 else ("PENDIENTE", "fuente_no_unica")
            decisions.append({"columna": f.meta.get("column"), "fuente": srcs, "estado": st, "regla": rule})
            rule_use[(rule, st)] += 1
        others = blocked - {"P-DIM-OPC", "P-ATTR"}
        all_ok = decisions and all(d["estado"] == "DESBLOQUEADO_PROPUESTA" for d in decisions)
        outcome = ("DESBLOQUEADO_A_3A" if all_ok and not others else
                   "RESUELTO_ATTR_PERO_OTRO_BLOQUEO" if all_ok else "SIGUE_BLOQUEADO")
        summary[outcome] += 1
        out.append({"id": c.id, "otros_bloqueos": sorted(others), "decisiones": decisions, "resultado": outcome})
    gold = Counter(o["resultado"] for o in out if o["id"].startswith("LB-GOLD") and "-TMP-" not in o["id"])
    pend = Counter(d["regla"] for o in out if o["resultado"] == "SIGUE_BLOQUEADO" for d in o["decisiones"]
                   if d["estado"] == "PENDIENTE")
    rep = {"catalogo": CATALOG, "simulacion": out, "resumen": dict(summary), "resumen_gold_raiz": dict(gold),
           "uso_de_reglas": {f"{a}|{b}": n for (a, b), n in sorted(rule_use.items())},
           "bloqueos_restantes_por_regla": dict(pend),
           "nota": "Desbloqueado = pasa a candidato 3A bajo propuesta técnica; NO es aprobación de negocio."}
    p = _write("attribute_catalogs_and_unblock.json", rep)
    with (ROOT / "configs/attribute_catalogs_v2.0_phase5_candidate.json").open("x", encoding="utf-8") as fh:
        json.dump(CATALOG, fh, ensure_ascii=False, indent=2)
    print("resultado:", dict(summary), "| gold raíz:", dict(gold))
    print("reglas:", rep["uso_de_reglas"])
    print("bloqueos restantes por regla:", dict(pend))
    print("->", p.relative_to(ROOT))


# =========================================================================== 6. integridad de equivalencias

def classify_equivalence(tipo: str, detalle: dict) -> dict:
    """Separa filas/valores, esquema, orden, NULL y cambio semántico intencional (sin 'equivalencia total' falsa)."""
    sc = [d for d in detalle.values() if "error" not in d]
    if not sc:
        return {"filas_valores": "ERROR", "esquema": "ERROR", "orden": "ERROR", "null": "ERROR", "total": False}
    filas = "IGUALES" if all(d.get("filas") == "IGUALES" for d in sc) else (
        "DIFIEREN_SOLO_NULL_VS_CERO" if all(d.get("filas") in ("IGUALES", "DIFIEREN_SOLO_NULL_VS_CERO") for d in sc)
        else "DIFERENTES")
    esquemas = {d.get("esquema") for d in sc}
    esquema = "IDENTICO" if esquemas == {"IDENTICO"} else ",".join(sorted(esquemas))
    ordenes = {d.get("orden") for d in sc if d.get("orden") != "N/A"}
    orden = "SECUENCIA_IDENTICA" if ordenes <= {"SECUENCIA_IDENTICA"} else "CAMBIA_PRESENTACION"
    null_sc = detalle.get("nulls", {})
    null = "IGUAL" if null_sc.get("filas") == "IGUALES" else ("SOLO_NULL_VS_CERO" if null_sc.get("filas") ==
                                                             "DIFIEREN_SOLO_NULL_VS_CERO" else "DIFERENTE")
    tipos = "IGUALES" if all(d.get("tipos") == "IGUALES" for d in sc) else "DIFERENTES"
    sol = {d.get("orden_solicitado") for d in sc}
    orden_sol = "NO_RESPETADO" if "NO_RESPETADO" in sol else ("RESPETADO" if "RESPETADO" in sol else "NO_SOLICITADO")
    total = filas == "IGUALES" and esquema == "IDENTICO" and orden == "SECUENCIA_IDENTICA" and null == "IGUAL" and \
        tipos == "IGUALES"
    return {"filas_valores": filas, "esquema": esquema, "orden": orden, "orden_solicitado": orden_sol, "null": null,
            "tipos": tipos, "equivalencia_total": total}


def step_integrity():
    p3 = json.loads((ROOT / "audits/v2.0_phase3/equivalence_results_20261107T151935Z.json").read_text(encoding="utf-8"))
    p4 = json.loads((ROOT / "audits/v2.0_phase4/pg_results_phase4.json").read_text(encoding="utf-8"))
    rows = []
    for src, data in (("fase3", p3), ("fase4_pasos", p4["pasos"])):
        for k, v in data.items():
            if "WHATIF" in k:
                continue
            c = classify_equivalence(v["tipo_cambio"], v["detalle"])
            rows.append({"fuente": src, "id": k, "tipo_cambio": v["tipo_cambio"], **c,
                         "escenarios_con_filas": len(v.get("escenarios_con_filas", []))})
    for k, v in p4["desempate_pk"].items():
        rows.append({"fuente": "fase4_desempate_pk", "id": k, "tipo_cambio": "DESEMPATE_PK",
                     "filas_valores": "DIFIEREN_EN_EMPATES" if any(not x["filas_identicas"] for x in v.values())
                     else "IGUALES_EN_ESTOS_DATOS",
                     "esquema": "IDENTICO", "orden": "VALORES_DE_ORDEN_IGUALES" if all(
                         x["mismos_valores_de_orden"] for x in v.values()) else "DIFERENTE",
                     "null": "N/A", "tipos": "IGUALES", "equivalencia_total": False,
                     "cambio_semantico_intencional": True,
                     "candidato_determinista": all(x["candidato_determinista"] for x in v.values())})
    by = defaultdict(Counter)
    for r in rows:
        key = (r["fuente"], r["tipo_cambio"])
        by[key]["registros"] += 1
        by[key][f"filas={r['filas_valores']}"] += 1
        by[key][f"esquema={r['esquema']}"] += 1
        by[key][f"orden={r['orden']}"] += 1
        by[key][f"orden_solicitado={r.get('orden_solicitado', 'N/A')}"] += 1
        by[key][f"null={r['null']}"] += 1
        by[key]["equivalencia_total"] += int(bool(r["equivalencia_total"]))
    rep = {"definiciones": {
        "equivalencia_total": "filas y valores iguales, esquema idéntico, misma secuencia, mismo NULL y mismos tipos",
        "ESQUEMA_AMPLIACION": "filas iguales sobre columnas originales; el esquema cambia: nunca equivalencia total",
        "ORDEN_PRESENTACION": "multiconjunto igual; el orden de presentación puede cambiar",
        "DESEMPATE_PK": "cambio semántico intencional: puede cambiar qué filas devuelve LIMIT en empates"},
        "resumen": {f"{a}|{b}": dict(c) for (a, b), c in sorted(by.items())}, "registros": rows}
    p = _write("equivalence_integrity_report.json", rep)
    for k, v in rep["resumen"].items():
        print(k, v)
    print("->", p.relative_to(ROOT))


# =========================================================================== 7. escalado

def step_scaling():
    from benchmarks.dev_v2_pilot.cases import CASES
    from data.validate_benchmark_dev_v2 import BLUEPRINT, structure_tags
    bp = json.loads(BLUEPRINT.read_text(encoding="utf-8"))
    dom = Counter(c["request"]["domain"] for c in CASES)
    inten = Counter(c["request"]["intent"] for c in CASES)
    tags = Counter(t for c in CASES for t in structure_tags(c["sql"], c["request"]))
    tables = Counter(t for c in CASES for t in c["tables"])
    conds = Counter(x for c in CASES for x in c["request"]["conditions"])
    cross = Counter((c["request"]["domain"], c["request"]["intent"]) for c in CASES)
    gaps = {"dominio": {k: v - dom.get(k, 0) for k, v in bp["quotas"]["domain"].items()},
            "intent": {k: v - inten.get(k, 0) for k, v in bp["quotas"]["intent"].items()},
            "estructura_minimo_restante": {k: max(0, v - tags.get(k, 0)) for k, v in bp["structure_minimums"].items()
                                           if not k.startswith("_")}}
    sizes = [15, 15, 14, 13, 13]
    rem_d, rem_i = dict(gaps["dominio"]), dict(gaps["intent"])
    batches = []
    for b, n in enumerate(sizes, 1):
        left = sum(sizes[b - 1:])
        qd = _alloc(rem_d, n, left)
        qi = _alloc(rem_i, n, left)
        for k in qd:
            rem_d[k] -= qd[k]
        for k in qi:
            rem_i[k] -= qi[k]
        batches.append({"lote": b, "tamano": n, "dominio": qd, "intent": qi})
    unused_tables = sorted(set(["sales_order", "order_item", "dish", "sales_invoice", "sales_payment", "customer",
                                "payment_type", "purchase_invoice", "purchase_payment", "purchase_order_item",
                                "supplier", "supply", "inventory_movement", "journal_entry", "journal_entry_detail",
                                "accounting_account"]) - set(tables))
    plan = {"piloto": {"dominio": dict(dom), "intent": dict(inten), "estructura": dict(tags), "tablas": dict(tables),
                       "condiciones": dict(conds), "dominio_x_intent": {f"{a}|{b}": n for (a, b), n in cross.items()},
                       "tablas_no_usadas": unused_tables},
            "huecos_hasta_90": gaps, "lotes": batches,
            "estructura_por_lote": "mínimo por lote = ceil(restante / lotes restantes) para cada etiqueta con hueco; "
                                   "prioridad: ANTI_JOIN, CTE_MULTIETAPA, HAVING, ORDER_LIMIT, NULL_COND, CROSS_SOURCE",
            "puerta_de_lote": [
                "Novedad: 0 coincidencias en los 6 niveles frente a entrenamiento, candidatos, lotes previos y firmas de validación",
                "Auditoría de pistas SQL: 0 PISTA_ESTRUCTURAL",
                "Validador S5/S6 v1 (criterios congelados): 100 % aceptados técnicamente",
                "Aserciones dirigidas con esperados calculados fuera de SQL: 100 %",
                "Revisión independiente ciega completada y discrepancias adjudicadas antes de abrir el siguiente lote",
                "Manifest con hashes del lote; el lote queda congelado"],
            "no_generado": "Los 70 casos restantes NO se han generado."}
    p = _write("benchmark_scaling_plan.json", plan)
    print(json.dumps({k: plan[k] for k in ("huecos_hasta_90", "lotes")}, ensure_ascii=False, indent=1))
    print("tablas no usadas en el piloto:", unused_tables)
    print("->", p.relative_to(ROOT))


def _alloc(rem: dict, n: int, left: int) -> dict:
    """Reparto proporcional (resto mayor) del hueco restante en un lote de tamaño n."""
    total = sum(max(0, v) for v in rem.values())
    raw = {k: max(0, v) * n / total if total else 0 for k, v in rem.items()}
    out = {k: int(v) for k, v in raw.items()}
    for k in sorted(raw, key=lambda k: raw[k] - int(raw[k]), reverse=True)[: n - sum(out.values())]:
        out[k] += 1
    return out


def step_order_recheck():
    """Repite los pasos de presentación de Fase 4 comprobando el ORDEN SOLICITADO (omitido en Fase 4)."""
    import os
    from evaluation.pg_equivalence.runner import assert_local_dsn, run_detailed
    dsn = os.environ.get("XIYAN_LOCAL_PG_DSN", "")
    assert_local_dsn(dsn)
    plan = [json.loads(l) for l in (ROOT / "data/candidates/v2.0_phase4/step_plan.jsonl").read_text(
        encoding="utf-8").splitlines()]
    sel = [dict(p) for p in plan if p["tipo_cambio"] == "ORDEN_PRESENTACION"]
    # claves y dirección desde la solicitud original de cada registro
    reqs = {r["id"]: parse_prompt(r["messages"][0]["content"])[0]
            for r in _read(ROOT / "data/processed/v2.0_safe_base_400/train_xiyansql.jsonl")}
    for p in sel:
        ob = reqs[p["id"].split("::")[0]].get("order_by") or []
        p["order_keys"] = [[o["field"], o.get("direction", "asc")] for o in ob]
    res = run_detailed(sel, dsn)
    summ = Counter()
    for k, v in res.items():
        sol = {d.get("orden_solicitado") for d in v["detalle"].values() if "error" not in d}
        summ["NO_RESPETADO" if "NO_RESPETADO" in sol else "RESPETADO" if "RESPETADO" in sol else "NO_SOLICITADO"] += 1
    p = _write("order_recheck_phase4_steps.json", {"resumen": dict(summ), "resultados": res})
    print("orden solicitado en pasos de presentación:", dict(summ), "->", p.relative_to(ROOT))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--step", choices=("contamination", "attributes", "integrity", "scaling", "order_recheck"),
                   required=True)
    {"contamination": step_contamination, "attributes": step_attributes, "integrity": step_integrity,
     "scaling": step_scaling, "order_recheck": step_order_recheck}[p.parse_args().step]()


if __name__ == "__main__":
    main()
