#!/usr/bin/env python3
"""XiYanSQL v2.0 — Fase 6: separación TRAIN/DEV/TEST, paquete ciego, contrato experimental P-ATTR/P-DIM-OPC,
auditoría de las 13 evidencias, lote 1 del benchmark y tabla de bloqueadores.

  --step splits | blind | contract | evidences | batch1 | blockers

No abre el test congelado (su hash se cita del reporte precomputado). No modifica datasets históricos.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

OUT = ROOT / "audits/v2.0_phase6"
PILOT = ROOT / "data/candidates/dev_v2_pilot"
BLIND = PILOT / "blind_package_v1"
HASHES = ROOT / "data/raw/xiyansql_v1.6.3/reports/hashes_v1.6.3.json"


def _write(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2, default=str)
    return path


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


# =========================================================================== 1. TRAIN / DEV / TEST

def step_splits():
    from data.leakage_audit_v20 import collect
    hashes = json.loads(HASHES.read_text(encoding="utf-8"))
    sets, files = collect()
    levels = ["sql_exacto", "sql_normalizado", "esqueleto", "firma_solicitud", "firma_plantilla", "patron_estructural"]

    def overlap(a, b, lv):
        idx = {k[lv] for _, k in b}
        return sorted({i for i, k in a if k[lv] in idx})
    dev_fams = [json.loads(l)["family_id"] for l in (PILOT / "pilot_20.jsonl").read_text(encoding="utf-8").splitlines()]
    train = sets["H"] + sets["C"]
    rep = {
        "conjuntos": {
            "TRAIN": {"descripcion": "Entrenamiento: históricos (H) y candidatos v2.0 (staging 400, propuestas, "
                                     "candidatos Fase 4). La selección final depende de aprobaciones pendientes.",
                      "registros_auditados": len(train)},
            "DEV": {"descripcion": "dev_v2 (piloto 20 + 70 futuros). Comparación de modelos y elección de "
                                   "configuraciones. Nunca para entrenar ni para diseñar casos a partir de errores.",
                    "registros": len(sets["P"]), "familias_unicas": len(set(dev_fams)) == len(dev_fams)},
            "TEST": {"descripcion": "Test histórico congelado (7), NO abierto. Evaluación única tras congelar "
                                    "decisiones experimentales. Independencia garantizada solo por el split original "
                                    "(README: overlap 0); comparte el sesgo de origen del dataset v1.6.3.",
                     "sha256_precomputado": hashes.get("splits/test_7_frozen.jsonl"),
                     "fuente_del_hash": str(HASHES.relative_to(ROOT)), "abierto_en_esta_auditoria": False,
                     "recomendacion": "Construir TEST_v2 sellado (30-50 casos, familias nuevas, otro autor) con el "
                                      "mismo flujo de certificación y custodia de hash por un tercero."},
            "DIAGNOSTICO_RETROSPECTIVO": {
                "descripcion": "Validación histórica (7). Sesgo de diseño: 65/100 Gold de entrenamiento creados tras "
                               "sus diagnósticos; colisión de esqueleto con v1.7.1. No se usa para elegir modelos.",
                "sha256_precomputado": hashes.get("splits/validation_7_frozen.jsonl")}},
        "auditoria_separacion": {f"DEV-{n}": {lv: overlap(sets["P"], s, lv) for lv in levels}
                                 for n, s in (("TRAIN", train), ("DIAGNOSTICO", sets["V"]))},
        "procedencia": {"DEV": "src/benchmarks/dev_v2_pilot/cases.py (+ cases_phase5.py fixtures); autor IA; "
                               "familias FAM-*; diseñado desde catálogos y esquema",
                        "TRAIN_archivos": files},
    }
    ok = all(not v for d in rep["auditoria_separacion"].values() for v in d.values())
    rep["veredicto"] = "DEV separado de TRAIN y del diagnóstico en los 6 niveles" if ok else "SOLAPAMIENTO DETECTADO"
    _write(ROOT / "configs/splits_v2.0.json", {k: v for k, v in rep["conjuntos"].items()})
    p = _write(OUT / "split_audit.json", rep)
    print(rep["veredicto"], "->", p.relative_to(ROOT))


# =========================================================================== 2. paquete ciego

def describe(req: dict) -> str:
    """Descripción funcional mecánica del contrato, sin vocabulario SQL."""
    parts = [f"Intención: {req['intent']} sobre «{req['subject']}» (dominio {req['domain']})."]
    if req.get("metrics"):
        parts.append("Medidas solicitadas: " + ", ".join(req["metrics"]) + ".")
    if req.get("dimensions"):
        parts.append("Una fila por: " + ", ".join(req["group_by"] or req["dimensions"]) + "; mostrar la identidad de "
                     + ", ".join(req["dimensions"]) + ".")
    if req.get("conditions"):
        parts.append("Condiciones de negocio: " + ", ".join(req["conditions"]) + ".")
    for f in req.get("filters") or []:
        parts.append(f"Filtro: {f['field']} {f['operator']} {f['value']}.")
    t = req.get("time")
    if t:
        parts.append(f"Período: desde {t['start']} (incluido) hasta {t['end_exclusive']} (excluido), concepto "
                     f"{t['concept']}" + (f", grano {t['grain']}" if t.get("grain") else "") + ".")
    if req.get("order_by"):
        parts.append("Resultado ordenado por: " + ", ".join(f"{o['field']} ({o['direction']})" for o in req["order_by"])
                     + ".")
    if req.get("limit"):
        parts.append(f"Solo las primeras {req['limit']} filas; los empates se resuelven por el identificador de la "
                     f"entidad (política P-ORD-2b, propuesta).")
    if req.get("comparison"):
        parts.append(f"Comparación {req['comparison']['type']} entre " + ", ".join(req["comparison"]["metrics"]) + ".")
    return " ".join(parts)


ACCEPT = ["El resultado contiene exactamente las columnas de identidad de cada dimensión y las medidas pedidas",
          "Las filas cumplen todas las condiciones, filtros y el período semiabierto",
          "Sin orden solicitado, el orden no forma parte de la respuesta; con límite, el desempate es determinista",
          "NULL no se trata como cero salvo regla explícita; un total sin movimientos vale 0 solo si la evidencia lo dice",
          "La respuesta no depende de datos concretos: debe ser correcta para cualquier contenido de la base"]
INSTR = ["No consulte el SQL Gold ni los fixtures ni los resultados del autor.",
         "Proponga su SQL PostgreSQL de solo lectura.",
         "Diseñe al menos 2 escenarios propios (datos sintéticos, FK coherentes) con sus resultados esperados calculados "
         "a mano o con código independiente de SQL; al menos uno debe producir filas.",
         "Incluya casos límite: bordes del período, empates, NULL, umbrales de filtros (igual / por encima / por debajo).",
         "Registre ambigüedades del contrato y su interpretación."]


def catalogs_for(req: dict, cat4, tiers) -> dict:
    from data.audit_contract_sql_consistency import load_catalogs
    pol = json.loads((ROOT / "configs/canonical_policies_v2.0_phase4_candidate.json").read_text(encoding="utf-8"))
    out = {"metricas": {m: {k: v for k, v in (cat4.metrics.get(m) or {}).items() if k != "rules"}
                        for m in req.get("metrics") or []},
           "condiciones": {c: (cat4.conditions.get(c) or {}).get("contexts", {}).get(req["subject"], {}).get("meaning")
                           for c in req.get("conditions") or []},
           "dimensiones": {}, "politicas": {k: pol["politicas"][k] for k in ("P-ORD-1", "P-ORD-2b", "P-NULL", "P-COMP")}}
    for d in req.get("dimensions") or []:
        if d in tiers:
            out["dimensiones"][d] = tiers[d]
        elif d in cat4.special_dims:
            out["dimensiones"][d] = {k: cat4.special_dims[d][k] for k in ("kind", "output_fields", "semantics")}
        elif d in cat4.scalar_dims:
            out["dimensiones"][d] = {"columna": cat4.scalar_dims[d]}
    _ = load_catalogs
    return out


def leak_check(text: str, gold_sql: str, fixtures: list, allowed: str) -> list[str]:
    """Busca SQL Gold y valores propios de los fixtures del autor en el paquete."""
    issues = []
    norm = lambda s: re.sub(r"\s+", " ", s.strip().rstrip(";")).lower()  # noqa: E731
    if norm(gold_sql) in norm(text):
        issues.append("SQL Gold presente")
    if re.search(r"\bSELECT\b.*\bFROM\b", text, re.S):
        issues.append("Sentencia SELECT presente")
    for fx in fixtures:
        for rows in fx.values():
            for r in rows:
                for v in r.values():
                    if isinstance(v, str) and len(v) >= 4 and v not in allowed and v in text:
                        issues.append(f"valor de fixture del autor: {v}")
    return sorted(set(issues))


def step_blind():
    from benchmarks.dev_v2_pilot.cases_phase5 import CASES
    from data.audit_sql_hints_v2 import scan, verdict
    from data.phase4_v20 import load_catalogs_phase4
    if BLIND.exists():
        raise SystemExit("Paquete existente: no se sobrescribe")
    cat4, tiers, _ = load_catalogs_phase4()
    recs = {json.loads(l)["id"]: json.loads(l) for l in (PILOT / "pilot_20.jsonl").read_text(encoding="utf-8").splitlines()}
    manifest, checks = {}, {}
    for c in CASES:
        r = recs[c["id"]]
        pkg = {"id": c["id"], "family_id": c["family_id"], "contrato": c["request"], "esquema_mschema": r["db_schema"],
               "catalogos": catalogs_for(c["request"], cat4, tiers),
               "descripcion_funcional": {"evidencia": r["evidence"], "lectura_del_contrato": describe(c["request"])},
               "criterios_aceptacion_negocio": ACCEPT, "instrucciones": INSTR,
               "plantilla_respuesta": {"id": c["id"], "revisor": "", "revisor_humano_independiente": True,
                                       "declaracion_independencia": "No he visto el SQL Gold, fixtures ni resultados "
                                                                    "del autor", "sql": "",
                                       "escenarios": [{"nombre": "", "proposito": "", "datos": {}, "esperado":
                                                       {"columnas": [], "filas": []}, "ordenado": False}],
                                       "casos_limite": [], "interpretacion": "", "ambiguedades_contrato": []}}
        d = BLIND / c["id"]
        d.mkdir(parents=True)
        text = json.dumps(pkg, ensure_ascii=False, indent=2, default=str)
        (d / "paquete.json").write_text(text, encoding="utf-8")
        # texto legítimo del paquete (contrato, evidencia, esquema, catálogos, criterios): no cuenta como fuga
        allowed = (json.dumps({k: v for k, v in pkg.items() if k != "plantilla_respuesta"}, ensure_ascii=False,
                              default=str))
        issues = leak_check(text, c["sql"], c["fixtures"], allowed)
        hints = verdict(scan(pkg["descripcion_funcional"]["lectura_del_contrato"]) + scan(r["evidence"]))
        checks[c["id"]] = {"fugas": issues, "pistas_sql": hints}
        manifest[f"{c['id']}/paquete.json"] = _sha(d / "paquete.json")
    _write(BLIND / "manifest.json", {"version": "blind_package_v1", "excluye": ["SQL Gold", "fixtures del autor",
                                                                                "resultados esperados del autor"],
                                     "sha256": manifest})
    p = _write(OUT / "blind_package_checks.json", checks)
    bad = {k: v for k, v in checks.items() if v["fugas"] or v["pistas_sql"] != "ACEPTABLE"}
    print(f"{len(checks)} paquetes | con fugas o pistas: {bad or 'ninguno'} -> {p.relative_to(ROOT)}")


# =========================================================================== 4. contrato experimental

ATTR_CLASS = {
    "narrativo": {"journal_entry_detail.description", "inventory_movement.reason", "journal_entry.description",
                  "journal_entry.observation", "journal_entry.responsible"},
    "solicitable": {"supply.type", "accounting_account.type", "sales_invoice.subtotal", "sales_invoice.igv",
                    "purchase_invoice.subtotal", "purchase_invoice.igv", "inventory_movement.unit_cost",
                    "purchase_order_item.unit_price"},
    "metrica": {"sales_invoice.total_amount", "purchase_invoice.total_amount", "purchase_order_item.quantity_received",
                "journal_entry_detail.debit", "journal_entry_detail.credit", "inventory_movement.quantity"},
    "identidad_fk_sin_dimension": {"journal_entry_detail.account_id"},
}
EXPERIMENTAL = {
    "version": "2.0-exp", "productivo": False,
    "advertencia": "No se añade al contrato productivo ni al ERP. Usar output_spec en entrenamiento solo si producción "
                   "lo envía; de lo contrario se crea un desajuste entrenamiento/servicio.",
    "clave_nueva_opcional": {"output_spec": {
        "identity": "derivada de dimensions (obligatorio + predeterminado del catálogo P-DIM)",
        "metrics": "igual a metrics",
        "default_attributes": "R-DOC-DATE, R-EVENT-DATE, R-ROW-PK (propuesta técnica)",
        "requested_attributes": "atributos solicitables pedidos explícitamente (type, subtotal, igv, unit_cost, ...)",
        "narrative_fields": "campos narrativos pedidos explícitamente (description, reason, observation)"}},
    "clases": {k: sorted(v) for k, v in ATTR_CLASS.items()},
    "decisiones": {
        "narrativos_por_defecto_en_listados_de_lineas": "APROBACION_NEGOCIO_PENDIENTE",
        "solicitables_por_defecto": "APROBACION_NEGOCIO_PENDIENTE",
        "total_amount_como_atributo": "APROBACION_NEGOCIO_PENDIENTE (declarar métrica o eliminar)",
        "fk_sin_dimension": "APROBACION_NEGOCIO_PENDIENTE (declarar dimensión o eliminar)"},
    "alternativas_por_registro": {
        "A_declarar": "contrato 2.0-exp con output_spec que nombra las columnas; SQL sin cambios",
        "B_minima": "contrato v1.0 sin cambios; se eliminan del SQL las columnas no predeterminadas no solicitadas"},
}


def attr_class(src: str) -> str:
    for k, v in ATTR_CLASS.items():
        if src in v:
            return k
    return "otro"


def remove_items(sql: str, aliases: set) -> str | None:
    from data.phase3_review_v20 import _split_top_commas, _top_level_positions
    from data.phase4_v20 import _main_select_span
    s = sql.strip().rstrip(";")
    span = _main_select_span(s)
    items = _split_top_commas(s[span[0]:span[1]])
    keep = []
    for it in items:
        m = re.search(r"\s+AS\s+(\w+)\s*$", it, re.I)
        name = m.group(1) if m else it.split(".")[-1].strip()
        if name not in aliases:
            keep.append(it)
    if len(keep) == len(items) or not keep:
        return None
    tail = s[span[1]:]
    obs = _top_level_positions(tail, "ORDER BY")
    if obs and any(re.search(rf"\b{re.escape(a)}\b", tail[obs[-1]:]) for a in aliases
                   if not re.search(rf"\.\s*{re.escape(a)}\b", tail[obs[-1]:])):
        return None  # el ORDER BY usa el alias eliminado
    return s[:span[0]] + " " + ", ".join(keep) + " " + tail + ";"


def step_contract():
    sim = json.loads((ROOT / "audits/v2.0_phase5/attribute_catalogs_and_unblock.json").read_text(encoding="utf-8"))
    from data.audit_contract_sql_consistency import load_staging
    sql = {c.id: c.sql for c in load_staging()}
    rows, plan = [], []
    raw = {json.loads(l)["id"]: json.loads(l) for l in
           (ROOT / "data/processed/v2.0_safe_base_400/train_xiyansql.jsonl").read_text(encoding="utf-8").splitlines()}
    for o in sim["simulacion"]:
        pend = [d for d in o["decisiones"] if d["estado"] == "PENDIENTE"]
        if not pend:
            continue
        classes = Counter(attr_class(d["fuente"][0]) for d in pend if d["fuente"])
        b_sql = remove_items(sql[o["id"]], {d["columna"] for d in pend})
        rows.append({"id": o["id"], "columnas_pendientes": [d["columna"] for d in pend], "clases": dict(classes),
                     "alternativa_A": "VIABLE (requiere output_spec en producción)",
                     "alternativa_B": "VIABLE" if b_sql else "NO_VIABLE_POR_EDICION_MINIMA",
                     "otros_bloqueos": o["otros_bloqueos"], "estado": "APROBACION_NEGOCIO_PENDIENTE"})
        if b_sql:
            plan.append({"id": o["id"], "tipo_cambio": "ESQUEMA_SALIDA", "sql_original": sql[o["id"]].strip(),
                         "sql_propuesto": b_sql, "schema_text": raw[o["id"]]["messages"][0]["content"],
                         "order_keys": []})
    _write(ROOT / "configs/request_contract_v2.0_experimental.json", EXPERIMENTAL)
    _write(OUT / "contract_experimental_resolution.json", {"registros": rows, "resumen": {
        "registros_con_decision_pendiente": len(rows),
        "por_clase": dict(Counter(k for r in rows for k in r["clases"])),
        "alternativa_B_viable": sum(r["alternativa_B"] == "VIABLE" for r in rows)}})
    p = ROOT / "data/candidates/v2.0_phase6/alternative_B_plan.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("x", encoding="utf-8") as fh:
        for x in plan:
            fh.write(json.dumps(x, ensure_ascii=False) + "\n")
    print("registros con decisión pendiente:", len(rows), "| clases:",
          dict(Counter(k for r in rows for k in r["clases"])), "| B viable:", len(plan))


# =========================================================================== 5. evidencias

EVIDENCE_REVIEW = {
    "LB-GOLD-0019": ("REFERENCIA_TECNICA_INEVITABLE", "Fórmula idéntica a la definición del catálogo de condiciones "
                     "(payment_difference_nonzero); cambiarla rompería la trazabilidad con la fuente de confianza.", None),
    "LB-GOLD-0028": ("REFERENCIA_TECNICA_INEVITABLE", "Igual que 0019 para compras.", None),
    "LB-GOLD-0005": ("PISTA_ARTIFICIAL", "La distinción es semántica, pero 'Use COUNT(DISTINCT ...)' dicta la "
                     "implementación.", "The invoiced amount is stored in sales_invoice.total_amount. Journal entries "
                     "related to a sales invoice use journal_entry.sales_invoice_id. Debit and credit amounts are stored in "
                     "journal_entry_detail.debit and journal_entry_detail.credit. Report how many distinct journal entries "
                     "are linked to each invoice, so that an invoice without accounting entries can be told apart from an "
                     "entry whose debit and credit totals are zero."),
    "LB-GOLD-0049": ("PISTA_ARTIFICIAL", "Igual que 0005 para compras.", "The invoiced purchase amount is "
                     "purchase_invoice.total_amount. Journal entries related to a purchase invoice use "
                     "journal_entry.purchase_invoice_id. Debit and credit amounts are stored in journal_entry_detail. "
                     "Report how many distinct journal entries are linked to each purchase invoice, so that an invoice "
                     "without accounting entries can be told apart from an entry whose totals are zero. Keep purchase "
                     "invoices even when no related journal entry exists."),
    "LB-GOLD-0056": ("PISTA_ARTIFICIAL", "'Group by dish' repite la dimensión del contrato con vocabulario SQL.",
                     "Historical unit price is order_item.unit_price, averaged per dish over the orders of the "
                     "requested period."),
    "LB-GOLD-0061": ("PISTA_ARTIFICIAL", "'Sum payments with COALESCE' dicta la implementación del cero.",
                     "Keep invoices even without payments; an invoice without payments reports 0 paid and 0 payments."),
    "LB-GOLD-0073": ("PISTA_ARTIFICIAL", "Igual que 0061 para compras.", "Keep purchase invoices even without payments; "
                     "an invoice without payments reports 0 paid and 0 payments."),
    "LB-GOLD-0062": ("PISTA_ARTIFICIAL", "'LEFT JOIN and COUNT()=0' dicta el patrón de anti-join.",
                     "An invoice is unpaid when no sales_payment row references it."),
    "LB-GOLD-0074": ("PISTA_ARTIFICIAL", "Igual que 0062 para compras.",
                     "A purchase invoice is unpaid when no purchase_payment row references it."),
    "LB-GOLD-0096": ("PISTA_ARTIFICIAL", "Igual patrón para cuentas.",
                     "An account has no movements when no journal_entry_detail row references it."),
    "LB-GOLD-0107": ("PISTA_ARTIFICIAL", "'then join ... and COALESCE missing sides' dicta la estructura; la agregación "
                     "independiente es funcional.", "Sales and purchase payments are totalled separately per payment "
                     "type to avoid mixing their rows; a payment type with movements on only one side reports 0 for the "
                     "other side."),
    "LB-GOLD-0108": ("PISTA_ARTIFICIAL", "'COALESCE missing invoice payments to zero' dicta la implementación; la "
                     "preagregación por factura y la regla de período son restricciones semánticas.",
                     "Payments are totalled per invoice first so that invoice amounts are not repeated for each "
                     "payment; invoices without payments contribute 0 paid. For invoices issued in the requested "
                     "period, include only payments on those invoices whose paid_at is also inside the requested period."),
    "LB-GOLD-0109": ("PISTA_ARTIFICIAL", "Igual que 0108 para compras.", "Purchase payments are totalled per purchase "
                     "invoice first so that invoice amounts are not repeated for each payment; invoices without payments "
                     "contribute 0 paid. For invoices issued in the requested period, include only payments on those "
                     "invoices whose paid_at is also inside the requested period."),
}


def step_evidences():
    from data.audit_sql_hints_v2 import scan, verdict
    raw = {json.loads(l)["id"]: json.loads(l) for l in
           (ROOT / "data/raw/xiyansql_v1.6.3/splits/train_100.jsonl").read_text(encoding="utf-8").splitlines()}
    staging_ids = [json.loads(l)["id"] for l in
                   (ROOT / "data/processed/v2.0_safe_base_400/train_xiyansql.jsonl").read_text(encoding="utf-8").splitlines()]
    out = []
    for i, (cls, why, alt) in EVIDENCE_REVIEW.items():
        rec = {"id": i, "clasificacion": cls, "justificacion": why,
               "sha256_evidencia_original": hashlib.sha256(raw[i]["evidence"].encode()).hexdigest(),
               "veredicto_auditor_original": verdict(scan(raw[i]["evidence"])),
               "registros_staging_afectados": [s for s in staging_ids if s.split("-TMP-")[0] == i],
               "estado": "PROPUESTA_NO_APLICADA"}
        if alt:
            rec["redaccion_alternativa"] = alt
            rec["veredicto_auditor_alternativa"] = verdict(scan(alt))
        out.append(rec)
    p = _write(ROOT / "data/candidates/v2.0_phase6/evidence_rewrites_13.json", out)
    print(Counter(r["clasificacion"] for r in out), "| alternativas aceptables:",
          sum(r.get("veredicto_auditor_alternativa") == "ACEPTABLE" for r in out), "/",
          sum(1 for r in out if "redaccion_alternativa" in r), "| registros staging afectados:",
          sum(len(r["registros_staging_afectados"]) for r in out), "->", p.relative_to(ROOT))


# =========================================================================== 7. lote 1

def step_batch1():
    plan = json.loads((ROOT / "audits/v2.0_phase5/benchmark_scaling_plan.json").read_text(encoding="utf-8"))
    b1 = plan["lotes"][0]
    need = {k: math.ceil(v / len(plan["lotes"])) for k, v in plan["huecos_hasta_90"]["estructura_minimo_restante"].items()
            if v > 0}
    doms = [d for d, n in b1["dominio"].items() for _ in range(n)]
    ints = [i for i, n in b1["intent"].items() for _ in range(n)]
    # emparejamiento determinista: intención -> estructuras naturales
    natural = {"ranking": ["ORDER_LIMIT", "JOIN", "GROUP_BY"], "comparison": ["CROSS_SOURCE", "CTE_MULTIETAPA"],
               "timeseries": ["TEMPORAL", "GROUP_BY"], "aggregate": ["GROUP_BY", "HAVING", "JOIN"],
               "list": ["ANTI_JOIN", "NULL_COND", "JOIN"], "detail": ["JOIN"]}
    order = ["cross_domain", "accounting", "sales", "purchases", "inventory"]
    doms = sorted(doms, key=order.index)
    slots = []
    for k, (d, i) in enumerate(zip(doms, sorted(ints, key=list(natural).index))):
        tags = list(natural[i])
        if d in ("accounting", "cross_domain") or i == "comparison":
            tags.append("FINANCIERO")
        if d in ("sales", "purchases", "cross_domain"):
            tags.append("COMERCIAL")
        if i != "detail":
            tags.append("TEMPORAL")
        slots.append({"slot": f"L1-{k + 1:02d}", "dominio": d, "intent": i, "estructuras_requeridas": sorted(set(tags))})
    cnt = Counter(t for s in slots for t in s["estructuras_requeridas"])
    missing = {t: n - cnt.get(t, 0) for t, n in need.items() if cnt.get(t, 0) < n}
    for t, n in missing.items():  # completar mínimos con los huecos más necesitados
        for s in sorted(slots, key=lambda s: len(s["estructuras_requeridas"]))[:n]:
            s["estructuras_requeridas"] = sorted(set(s["estructuras_requeridas"]) | {t})
    cnt = Counter(t for s in slots for t in s["estructuras_requeridas"])
    verif = {"dominio": dict(Counter(s["dominio"] for s in slots)) == b1["dominio"],
             "intent": dict(Counter(s["intent"] for s in slots)) == b1["intent"],
             "estructura": all(cnt.get(t, 0) >= n for t, n in need.items())}
    rep = {"lote": 1, "tamano": len(slots), "cuotas_dominio": b1["dominio"], "cuotas_intent": b1["intent"],
           "minimos_estructura_lote": need, "slots": slots, "verificacion": verif,
           "reglas": ["Familias nuevas: novedad en 6 niveles frente a TRAIN, DEV previo y firmas de diagnóstico",
                      "No diseñar a partir de errores de modelos sobre DEV ni de la validación histórica",
                      "Puerta de inicio: procedimiento de revisión ciega del piloto ejecutado con al menos un revisor "
                      "humano independiente",
                      "Flujo: CANDIDATO → VALIDACION_AUTOMATICA → REVISION_CIEGA → ADJUDICACION → GOLD_APROBADO → CONGELADO"],
           "estado": "PLANIFICADO_NO_GENERADO"}
    p = _write(ROOT / "configs/benchmark_dev_v2_batch1_plan.json", rep)
    print("verificación:", verif, "| estructuras:", dict(cnt), "->", p.relative_to(ROOT))


# =========================================================================== 6. bloqueadores

def step_blockers():
    cls = list(csv.DictReader((ROOT / "audits/v2.0_phase4/classification_400_phase4.csv").open(encoding="utf-8")))
    sim = json.loads((ROOT / "audits/v2.0_phase5/attribute_catalogs_and_unblock.json").read_text(encoding="utf-8"))
    res = [json.loads(l) for l in (ROOT / "data/candidates/v2.0_phase4/resolutions_400.jsonl").read_text(
        encoding="utf-8").splitlines()]
    ev = json.loads((ROOT / "data/candidates/v2.0_phase6/evidence_rewrites_13.json").read_text(encoding="utf-8"))
    prop = Counter((i["policy"]) for r in res for i in r["items"] if i["estado"] == "PROPUESTA")
    prop_rec = Counter(i["policy"] for r in res for i in {x["policy"]: x for x in r["items"]
                                                          if x["estado"] == "PROPUESTA"}.values())
    pend_rule = Counter(d["regla"] for o in sim["simulacion"] for d in o["decisiones"] if d["estado"] == "PENDIENTE")
    table = []
    for pol, n in sorted(prop_rec.items()):
        table.append({"bloqueador": f"Aprobar propuesta técnica {pol}", "tipo": "APROBACION_NEGOCIO_PENDIENTE",
                      "registros": n})
    for rule, n in sorted(pend_rule.items()):
        table.append({"bloqueador": f"Decisión de atributos: {rule}", "tipo": "APROBACION_NEGOCIO_PENDIENTE",
                      "decisiones_en_registros": n})
    table += [
        {"bloqueador": "Aprobar 21 registros desbloqueables (Fase 5: R-DOC-DATE/R-EVENT-DATE/R-ROW-PK)",
         "tipo": "APROBACION_NEGOCIO_PENDIENTE", "registros": sim["resumen"].get("DESBLOQUEADO_A_3A", 0)},
        {"bloqueador": "Reescritura de evidencias con pistas artificiales (11) — aplicarla o aceptarla",
         "tipo": "DECISION_DE_DATOS", "registros": sum(len(r["registros_staging_afectados"]) for r in ev
                                                        if r["clasificacion"] == "PISTA_ARTIFICIAL")},
        {"bloqueador": "Revisión ciega independiente del piloto", "tipo": "REVISION_HUMANA", "casos": 20},
        {"bloqueador": "Escenarios alternativos de revisor para BDEV2-0001 y BDEV2-0009", "tipo": "REVISION_HUMANA",
         "casos": 2},
        {"bloqueador": "Casos dev_v2 restantes", "tipo": "CONSTRUCCION_BENCHMARK", "casos": 70},
        {"bloqueador": "TEST_v2 independiente (recomendado)", "tipo": "CONSTRUCCION_BENCHMARK", "casos": "30-50"},
        {"bloqueador": "Mejoras del entrenador (scheduler, LoRA en todas las capas lineales)",
         "tipo": "AUTORIZACION_DE_CODIGO", "registros": None}]
    groups = Counter(r["grupo"] for r in cls)
    p = _write(OUT / "blockers_table.json", {"clasificacion_400_fase4": dict(groups), "items_propuestos": dict(prop),
                                             "tabla": table})
    for t in table:
        print(t)
    print("->", p.relative_to(ROOT))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--step", choices=("splits", "blind", "contract", "evidences", "batch1", "blockers"), required=True)
    {"splits": step_splits, "blind": step_blind, "contract": step_contract, "evidences": step_evidences,
     "batch1": step_batch1, "blockers": step_blockers}[p.parse_args().step]()


if __name__ == "__main__":
    main()
