#!/usr/bin/env python3
"""Ampliación estructural EXPLORATORIA del TRAIN v1.7 (NO_CERTIFICADA). Solo usa catálogos y esquemas del TRAIN.

  ./venvQLoRA/bin/python src/data/struct_v20_exploratory.py --step generate
  XIYAN_LOCAL_PG_DSN=... ./venvQLoRA/bin/python src/data/struct_v20_exploratory.py --step validate
  ./venvQLoRA/bin/python src/data/struct_v20_exploratory.py --step build

Fuentes permitidas: metrics_catalog v0.3, condition_catalog v1.1, projection_defaults/time_concepts y el esquema unido
del TRAIN (run_pilot.union_schema). NO usa casos, preguntas, SQL Gold ni fixtures del DEV ni del test congelado;
la comparación con el DEV/validación se hace solo con firmas hash (leakage_audit_v20) para EXCLUIR coincidencias.

Cada candidato trae: SQL objetivo, una formulación alternativa equivalente (prueba positiva) y una variante incorrecta
plausible (prueba negativa). Verificaciones (herramientas existentes): validate_sql, prompt con la plantilla de
entrenamiento + M-Schema, audit_contract_sql_consistency.audit_case (solo CORRECTO), audit_sql_hints_v2 (sin pistas),
leakage_audit_v20.keys (sin coincidencias con DEV/validación ni duplicados del TRAIN), pg_equivalence.run_detailed en
PostgreSQL local (objetivo ≡ alternativa; objetivo ≢ incorrecta; con filas). Nada se añade al entrenamiento sin pasar.
Salida: data/candidates/v2.0_struct_exploratory/ (no sobrescribe).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

OUT = ROOT / "data/candidates/v2.0_struct_exploratory"
TRAIN = ROOT / "data/processed/v1.7_json_v1.0_balanced/train_xiyansql.jsonl"
TARGETS = {"EXISTS": 60, "GROUPBY_LIST": 50, "CTE_MULTI": 40, "JERARQUIA": 30, "HAVING": 30, "JOIN3": 30}
TAG = "NO_CERTIFICADA"

PERIODS = [("2025-01-01", "2025-04-01"), ("2025-02-01", "2025-03-01"), ("2025-04-01", "2025-07-01"),
           ("2025-07-01", "2025-08-01"), ("2025-09-01", "2025-12-01"), ("2025-10-01", "2026-01-01"),
           ("2026-01-01", "2026-02-01"), ("2026-02-01", "2026-05-01"), ("2026-03-01", "2026-04-01"),
           ("2026-05-01", "2026-08-01"), ("2026-06-01", "2026-07-01"), ("2026-08-01", "2026-11-01")]
TIME = {"sales_payment_date": ("sp", "paid_at", "T"), "purchase_payment_date": ("pp", "paid_at", "T"),
        "journal_entry_date": ("je", "entry_date", "D"), "sales_invoice_date": ("si", "issued_at", "D"),
        "purchase_invoice_date": ("pi", "issued_at", "D"), "sales_order_date": ("so", "ordered_at", "T"),
        "inventory_movement_date": ("im", "moved_at", "T")}
ALIAS = {"supply": "s", "supplier": "sup", "customer": "c", "dish": "d", "payment_type": "pt",
         "accounting_account": "aa", "journal_entry": "je", "journal_entry_detail": "jed", "sales_invoice": "si",
         "purchase_invoice": "pi", "sales_order": "so", "order_item": "oi", "purchase_order_item": "poi",
         "inventory_movement": "im", "sales_payment": "sp", "purchase_payment": "pp"}
IDENT = {"supply": ["id", "name", "unit_of_measure"], "supplier": ["id", "business_name"],
         "customer": ["id", "first_name", "last_name"], "dish": ["id", "name"], "payment_type": ["id", "name"],
         "accounting_account": ["id", "code", "name"], "sales_invoice": ["id", "series", "number"],
         "purchase_invoice": ["id", "series", "number"]}
ID_ALIAS = {"accounting_account": "account_id"}
SCALAR = {"voucher_type": "voucher_type", "book": "book", "order_type": "order_type", "movement_type": "movement_type",
          "account_type": "type"}
DOMAIN = {"sales_payment": "sales", "sales_invoice": "sales", "sales_order": "sales", "order_item": "sales",
          "purchase_payment": "purchases", "purchase_invoice": "purchases", "purchase_order_item": "purchases",
          "inventory_movement": "inventory", "supply": "inventory", "journal_entry": "accounting",
          "journal_entry_detail": "accounting", "accounting_account": "accounting"}

# Métricas: tabla de hechos, expresión, concepto temporal propio (catálogo), frase de evidencia propia.
M = {
    "sales_payments_total": ("sales_payment", "SUM(sp.amount)", "sales_payment_date",
                             "Money received from customers is sales_payment.amount, dated by sales_payment.paid_at."),
    "sales_payment_count": ("sales_payment", "COUNT(sp.id)", "sales_payment_date",
                            "Each customer payment is one row of sales_payment, dated by sales_payment.paid_at."),
    "purchase_payments_total": ("purchase_payment", "SUM(pp.amount)", "purchase_payment_date",
                                "Money paid to suppliers is purchase_payment.amount, dated by purchase_payment.paid_at."),
    "purchase_payment_count": ("purchase_payment", "COUNT(pp.id)", "purchase_payment_date",
                               "Each supplier payment is one row of purchase_payment, dated by purchase_payment.paid_at."),
    "invoiced_sales_total": ("sales_invoice", "SUM(si.total_amount)", "sales_invoice_date",
                             "Invoiced sales are sales_invoice.total_amount, dated by sales_invoice.issued_at."),
    "sales_invoice_count": ("sales_invoice", "COUNT(si.id)", "sales_invoice_date",
                            "Each sales invoice is one row of sales_invoice, dated by sales_invoice.issued_at."),
    "purchase_invoiced_total": ("purchase_invoice", "SUM(pi.total_amount)", "purchase_invoice_date",
                                "Invoiced purchases are purchase_invoice.total_amount, dated by purchase_invoice.issued_at."),
    "purchase_invoice_count": ("purchase_invoice", "COUNT(pi.id)", "purchase_invoice_date",
                               "Each purchase invoice is one row of purchase_invoice, dated by purchase_invoice.issued_at."),
    "sales_order_count": ("sales_order", "COUNT(so.id)", "sales_order_date",
                          "Each sales order is one row of sales_order, dated by sales_order.ordered_at."),
    "inventory_movement_count": ("inventory_movement", "COUNT(im.id)", "inventory_movement_date",
                                 "Each stock movement is one row of inventory_movement, dated by inventory_movement.moved_at."),
    "dish_units_sold": ("order_item", "SUM(oi.quantity)", "sales_order_date",
                        "Units of an ordered line are order_item.quantity; the line takes sales_order.ordered_at of its order."),
    "dish_sales_amount": ("order_item", "SUM(oi.subtotal)", "sales_order_date",
                          "The amount of an ordered line is order_item.subtotal; the line takes sales_order.ordered_at of its order."),
    "item_line_count": ("order_item", "COUNT(oi.id)", "sales_order_date",
                        "Each ordered line is one row of order_item; the line takes sales_order.ordered_at of its order."),
    "average_historical_unit_price": ("order_item", "AVG(oi.unit_price)", "sales_order_date",
                                      "The price of an ordered line is order_item.unit_price, averaged over lines; the "
                                      "line takes sales_order.ordered_at of its order."),
    "total_debit": ("journal_entry_detail", "SUM(jed.debit)", "journal_entry_date",
                    "Debit amounts are journal_entry_detail.debit; a line takes journal_entry.entry_date of its entry."),
    "total_credit": ("journal_entry_detail", "SUM(jed.credit)", "journal_entry_date",
                     "Credit amounts are journal_entry_detail.credit; a line takes journal_entry.entry_date of its entry."),
    "journal_entry_count": ("journal_entry", "COUNT(DISTINCT je.id)", "journal_entry_date",
                            "Each accounting entry is one row of journal_entry, dated by journal_entry.entry_date; an "
                            "entry with several lines is one entry."),
    "ordered_quantity": ("purchase_order_item", "SUM(poi.quantity_ordered)", None,
                         "Requested quantities are purchase_order_item.quantity_ordered."),
    "received_quantity": ("purchase_order_item", "SUM(poi.quantity_received)", None,
                          "Received quantities are purchase_order_item.quantity_received; a NULL received quantity is not zero."),
    "average_purchase_unit_price": ("purchase_order_item", "AVG(poi.unit_price)", None,
                                    "The agreed price of a purchase order line is purchase_order_item.unit_price, "
                                    "averaged over lines."),
    "average_movement_unit_cost": ("inventory_movement", "AVG(im.unit_cost)", "inventory_movement_date",
                                   "The unit cost of a movement is inventory_movement.unit_cost; movements without a "
                                   "recorded cost do not take part in the average."),
}
ZERO = "A total without matching rows returns 0."

# Rutas entidad -> tabla de hechos (JOIN desde la tabla de hechos hacia la entidad)
PATH = {
    ("supplier", "purchase_invoice"): ["JOIN supplier AS sup ON sup.id = pi.supplier_id"],
    ("supplier", "purchase_payment"): ["JOIN purchase_invoice AS pi ON pi.id = pp.purchase_invoice_id",
                                       "JOIN supplier AS sup ON sup.id = pi.supplier_id"],
    ("customer", "sales_invoice"): ["JOIN customer AS c ON c.id = si.customer_id"],
    ("customer", "sales_payment"): ["JOIN sales_invoice AS si ON si.id = sp.sales_invoice_id",
                                    "JOIN customer AS c ON c.id = si.customer_id"],
    ("payment_type", "sales_payment"): ["JOIN payment_type AS pt ON pt.id = sp.payment_type_id"],
    ("payment_type", "purchase_payment"): ["JOIN payment_type AS pt ON pt.id = pp.payment_type_id"],
    ("dish", "order_item"): ["JOIN dish AS d ON d.id = oi.dish_id"],
    ("supply", "inventory_movement"): ["JOIN supply AS s ON s.id = im.supply_id"],
    ("supply", "purchase_order_item"): ["JOIN supply AS s ON s.id = poi.supply_id"],
    ("accounting_account", "journal_entry_detail"): ["JOIN accounting_account AS aa ON aa.id = jed.account_id"],
    ("sales_invoice", "sales_payment"): ["JOIN sales_invoice AS si ON si.id = sp.sales_invoice_id"],
    ("purchase_invoice", "purchase_payment"): ["JOIN purchase_invoice AS pi ON pi.id = pp.purchase_invoice_id"],
}
LINK_EV = {
    ("supplier", "purchase_payment"): "A supplier payment belongs to the supplier of its invoice through "
                                      "purchase_payment.purchase_invoice_id and purchase_invoice.supplier_id.",
    ("customer", "sales_payment"): "A customer payment belongs to the customer of its invoice through "
                                   "sales_payment.sales_invoice_id and sales_invoice.customer_id.",
    ("supplier", "purchase_invoice"): "The supplier of a purchase invoice is purchase_invoice.supplier_id.",
    ("customer", "sales_invoice"): "The customer of a sales invoice is sales_invoice.customer_id.",
    ("payment_type", "sales_payment"): "The method of a customer payment is sales_payment.payment_type_id.",
    ("payment_type", "purchase_payment"): "The method of a supplier payment is purchase_payment.payment_type_id.",
    ("dish", "order_item"): "The dish of an ordered line is order_item.dish_id.",
    ("supply", "inventory_movement"): "The supply of a movement is inventory_movement.supply_id.",
    ("supply", "purchase_order_item"): "The supply of a purchase order line is purchase_order_item.supply_id.",
    ("accounting_account", "journal_entry_detail"): "The account of an accounting line is journal_entry_detail.account_id.",
}
FACT_EXTRA = {"order_item": ["JOIN sales_order AS so ON so.id = oi.order_id"],
              "journal_entry_detail": ["JOIN journal_entry AS je ON je.id = jed.entry_id"]}


def lit(concept, d):
    kind = TIME[concept][2]
    return f"DATE '{d}'" if kind == "D" else f"TIMESTAMP '{d} 00:00:00'"


def period_pred(concept, p):
    a, col, _ = TIME[concept]
    return f"{a}.{col} >= {lit(concept, p[0])} AND {a}.{col} < {lit(concept, p[1])}"


def ident(entity):
    a = ALIAS[entity]
    out = []
    for c in IDENT[entity]:
        out.append(f"{a}.id AS {ID_ALIAS.get(entity, entity + '_id')}" if c == "id" else f"{a}.{c}")
    return out, [f"{a}.{c}" for c in IDENT[entity]]


def dim_cols(dim, fact):
    if dim in SCALAR:
        a = ALIAS[fact if fact not in FACT_EXTRA else {"order_item": "sales_order", "journal_entry_detail":
                                                         "journal_entry"}[fact]]
        col = SCALAR[dim]
        return [f"{a}.{col}" + (f" AS {dim}" if col != dim else "")], [f"{a}.{col}"]
    return ident(dim)


def req(intent, subject, metrics, dims, group_by=None, conditions=(), filters=(), time=None, order_by=(), limit=None,
        domain=None):
    return {"comparison": None, "conditions": list(conditions), "dimensions": list(dims), "domain": domain,
            "filters": list(filters), "group_by": list(group_by if group_by is not None else []), "intent": intent,
            "limit": limit, "metrics": list(metrics), "order_by": list(order_by), "subject": subject, "time": time}


def tobj(concept, p):
    return {"concept": concept, "start": p[0], "end_exclusive": p[1], "grain": None} if concept else None


def fact_from(fact):
    return [f"FROM {fact} AS {ALIAS[fact]}"] + FACT_EXTRA.get(fact, [])


def tables_of(sql):
    import sqlglot
    from sqlglot import exp
    return sorted({t.name for t in sqlglot.parse_one(sql, read="postgres").find_all(exp.Table)} - {""})


# =========================================================================== generadores por categoría

def gen_exists(rng):
    out = []
    ctx = [  # (condición, sujeto, factura, contraparte, tabla hija, fk, frase)
        ("has_accounting_entry", "purchase_invoice", "purchase_invoice", "supplier", "journal_entry", "purchase_invoice_id",
         "A purchase invoice counts as accounted when some row of journal_entry carries its id in "
         "journal_entry.purchase_invoice_id."),
        ("has_accounting_entry", "sales_invoice", "sales_invoice", "customer", "journal_entry", "sales_invoice_id",
         "A sales invoice counts as accounted when some row of journal_entry carries its id in "
         "journal_entry.sales_invoice_id."),
        ("no_accounting_entry", "purchase_invoice_accounting", "purchase_invoice", "supplier", "journal_entry",
         "purchase_invoice_id", "A purchase invoice is unaccounted when no row of journal_entry carries its id in "
                                "journal_entry.purchase_invoice_id."),
        ("no_accounting_entry", "sales_invoice_accounting", "sales_invoice", "customer", "journal_entry",
         "sales_invoice_id", "A sales invoice is unaccounted when no row of journal_entry carries its id in "
                             "journal_entry.sales_invoice_id."),
        ("no_payment_rows", "purchase_invoice", "purchase_invoice", "supplier", "purchase_payment", "purchase_invoice_id",
         "A purchase invoice is unpaid when no row of purchase_payment carries its id in "
         "purchase_payment.purchase_invoice_id, whatever the dates of other payments."),
        ("no_payment_rows", "sales_invoice", "sales_invoice", "customer", "sales_payment", "sales_invoice_id",
         "A sales invoice is unpaid when no row of sales_payment carries its id in sales_payment.sales_invoice_id, "
         "whatever the dates of other payments."),
    ]
    for cond, subject, inv, party, child, fk, phrase in ctx:
        ia, ca = ALIAS[inv], ALIAS[child] if child != "journal_entry" else "je"
        neg = cond.startswith("no_")
        concept = f"{inv}_date"
        cnt, tot = f"{inv}_count", ("purchase_invoiced_total" if inv == "purchase_invoice" else "invoiced_sales_total")
        sub = f"SELECT 1 FROM {child} AS {ca} WHERE {ca}.{fk} = {ia}.id"
        good = f"{'NOT ' if neg else ''}EXISTS ({sub})"
        alt_in = f"{ia}.id {'NOT ' if neg else ''}IN (SELECT {ca}.{fk} FROM {child} AS {ca} WHERE {ca}.{fk} IS NOT NULL)"
        bad = f"{'' if neg else 'NOT '}EXISTS ({sub})"
        party_join = PATH[(party, inv)][0]
        variants = []
        # V1 listado de facturas (identidad)
        variants.append(("list", [inv], [], [], False))
        # V2 listado de facturas + contraparte
        variants.append(("list", [inv, party], [], [], False))
        # V3 agregados por contraparte
        variants.append(("aggregate", [party], [party], [cnt], False))
        variants.append(("aggregate", [party], [party], [tot], False))
        variants.append(("aggregate", [party], [party], [cnt, tot], False))
        # V4 por tipo de comprobante (dimensión escalar)
        variants.append(("aggregate", ["voucher_type"], ["voucher_type"], [cnt], False))
        variants.append(("aggregate", ["voucher_type"], ["voucher_type"], [tot, cnt], False))
        # V5 escalares
        variants.append(("aggregate", [], [], [cnt], True))
        variants.append(("aggregate", [], [], [tot], True))
        variants.append(("aggregate", [], [], [cnt, tot], True))
        for k, (intent, dims, gb, metrics, scalar) in enumerate(variants):
            p = PERIODS[rng.randrange(len(PERIODS))]
            proj, grp = [], []
            for dname in dims:
                pc, gc = (dim_cols(dname, inv) if dname in SCALAR else ident(dname))
                proj += pc
                grp += gc
            mexp = []
            for m in metrics:
                e = M[m][1].replace("pi.", f"{ia}.").replace("si.", f"{ia}.")
                mexp.append((f"COALESCE({e}, 0)" if scalar and e.startswith("SUM") else e) + f" AS {m}")
            joins = [party_join] if party in dims else []
            where = f"WHERE {period_pred(concept, p)}"
            tail = f" GROUP BY {', '.join(grp)}" if gb else ""
            base = f"SELECT {', '.join(proj + mexp)} FROM {inv} AS {ia} {' '.join(joins)} {where}"
            sql = f"{base} AND {good}{tail};".replace("  ", " ")
            alt = f"{base} AND {alt_in}{tail};".replace("  ", " ")
            if neg and k % 2 == 0:  # antijunta clásica como alternativa
                alt = (f"SELECT {', '.join(proj + mexp)} FROM {inv} AS {ia} {' '.join(joins)} LEFT JOIN {child} AS "
                       f"x_{ca} ON x_{ca}.{fk} = {ia}.id {where} AND x_{ca}.id IS NULL{tail};").replace("  ", " ")
            wrong = f"{base} AND {bad}{tail};".replace("  ", " ")
            ev = [M[m][3] for m in metrics] or [M[cnt][3].split(",")[0] + "."]
            if party in dims:
                ev.append(LINK_EV[(party, inv)])
            ev.append(phrase)
            if scalar and any(M[m][1].startswith("SUM") for m in metrics):
                ev.append(ZERO)
            out.append({"categoria": "EXISTS", "request": req(intent, subject, metrics, dims, gb, [cond], [],
                                                              tobj(concept, p), domain=DOMAIN[inv]),
                        "evidence": " ".join(ev), "sql": sql, "alt": alt, "wrong": wrong})
    # cuentas sin líneas contables (condición no_journal_detail_rows)
    for k, extra in enumerate([[], ["aa.type AS account_type"]]):
        dims = ["accounting_account"] + (["account_type"] if extra else [])
        proj = ident("accounting_account")[0] + extra
        sub = "SELECT 1 FROM journal_entry_detail AS jed WHERE jed.account_id = aa.id"
        out.append({"categoria": "EXISTS",
                    "request": req("list", "accounting_account", [], dims, [], ["no_journal_detail_rows"], [], None,
                                   domain="accounting"),
                    "evidence": "An account is unused when no row of journal_entry_detail carries its id in "
                                "journal_entry_detail.account_id.",
                    "sql": f"SELECT {', '.join(proj)} FROM accounting_account AS aa WHERE NOT EXISTS ({sub});",
                    "alt": f"SELECT {', '.join(proj)} FROM accounting_account AS aa LEFT JOIN journal_entry_detail AS "
                           f"x_jed ON x_jed.account_id = aa.id WHERE x_jed.id IS NULL;",
                    "wrong": f"SELECT {', '.join(proj)} FROM accounting_account AS aa WHERE EXISTS ({sub});"})
    return out


def grouped(dims, fact, metrics, concept, p, conditions=(), cond_preds=(), filters=(), filt_preds=(), intent="list",
            subject=None, extra_ev=()):
    """SELECT identidad + métricas FROM hechos JOIN entidades WHERE ... GROUP BY identidad."""
    joins = list(FACT_EXTRA.get(fact, []))
    proj, grp, ev = [], [], []
    for dname in dims:
        if dname in SCALAR:
            pc, gc = dim_cols(dname, fact)
        else:
            for j in PATH[(dname, fact)]:
                if j not in joins:
                    joins.append(j)
            pc, gc = ident(dname)
            ev.append(LINK_EV.get((dname, fact), ""))
        proj += pc
        grp += gc
    mexp = [f"{M[m][1]} AS {m}" for m in metrics]
    where = ([period_pred(concept, p)] if concept else []) + list(cond_preds) + list(filt_preds)
    sql = (f"SELECT {', '.join(proj + mexp)} FROM {fact} AS {ALIAS[fact]} {' '.join(joins)}"
           + (f" WHERE {' AND '.join(where)}" if where else "") + f" GROUP BY {', '.join(grp)};").replace("  ", " ")
    evid = " ".join([M[m][3] for m in metrics] + [e for e in ev if e] + list(extra_ev))
    r = req(intent, subject or fact, metrics, dims, dims, conditions, filters, tobj(concept, p), domain=DOMAIN[fact])
    return sql, evid, r, proj, grp, joins, mexp, where


def gen_groupby_list(rng):
    out = []
    combos = [
        (["payment_type"], "sales_payment", ["sales_payment_count"], (), ()),
        (["payment_type"], "sales_payment", ["sales_payments_total", "sales_payment_count"], (), ()),
        (["payment_type"], "purchase_payment", ["purchase_payments_total"], (), ()),
        (["payment_type"], "purchase_payment", ["purchase_payment_count", "purchase_payments_total"], (), ()),
        (["customer"], "sales_invoice", ["sales_invoice_count"], (), ()),
        (["customer"], "sales_invoice", ["invoiced_sales_total", "sales_invoice_count"], (), ()),
        (["customer"], "sales_payment", ["sales_payment_count"], (), ()),
        (["supplier"], "purchase_invoice", ["purchase_invoice_count", "purchase_invoiced_total"], (), ()),
        (["supplier"], "purchase_invoice", ["purchase_invoiced_total"], (), ()),
        (["supplier"], "purchase_payment", ["purchase_payments_total"], (), ()),
        (["supplier"], "purchase_payment", ["purchase_payment_count"], (), ()),
        (["dish"], "order_item", ["dish_units_sold"], (), ()),
        (["dish"], "order_item", ["dish_sales_amount", "dish_units_sold"], (), ()),
        (["dish"], "order_item", ["item_line_count"], (), ()),
        (["dish"], "order_item", ["average_historical_unit_price", "item_line_count"], (), ()),
        (["supply"], "inventory_movement", ["inventory_movement_count"], ("purchase_movement",),
         ("im.movement_type = 'Purchase'",)),
        (["supply"], "inventory_movement", ["average_movement_unit_cost"], ("unit_cost_recorded",),
         ("im.unit_cost IS NOT NULL",)),
        (["supply"], "inventory_movement", ["inventory_movement_count"], (), ()),
        (["supply"], "purchase_order_item", ["received_quantity"], ("quantity_received_recorded",),
         ("poi.quantity_received IS NOT NULL",)),
        (["supply"], "purchase_order_item", ["ordered_quantity", "received_quantity"], ("quantity_received_recorded",),
         ("poi.quantity_received IS NOT NULL",)),
        (["supply"], "purchase_order_item", ["average_purchase_unit_price"], (), ()),
        (["accounting_account"], "journal_entry_detail", ["total_credit"], (), ()),
        (["accounting_account"], "journal_entry_detail", ["total_debit", "total_credit"], (), ()),
        (["accounting_account"], "journal_entry_detail", ["total_credit", "journal_entry_count"], (), ()),
        (["voucher_type"], "sales_invoice", ["sales_invoice_count", "invoiced_sales_total"], (), ()),
        (["voucher_type"], "purchase_invoice", ["purchase_invoice_count"], (), ()),
        (["voucher_type"], "purchase_invoice", ["purchase_invoiced_total"], (), ()),
        (["book"], "journal_entry", ["journal_entry_count"], (), ()),
        (["order_type"], "sales_order", ["sales_order_count"], (), ()),
        (["movement_type"], "inventory_movement", ["inventory_movement_count"], (), ()),
        (["sales_invoice"], "sales_payment", ["sales_payments_total"], (), ()),
        (["sales_invoice"], "sales_payment", ["sales_payment_count", "sales_payments_total"], (), ()),
        (["purchase_invoice"], "purchase_payment", ["purchase_payments_total"], (), ()),
        (["purchase_invoice"], "purchase_payment", ["purchase_payment_count"], (), ()),
        (["dish", "order_type"], "order_item", ["dish_units_sold"], (), ()),
        (["supply", "movement_type"], "inventory_movement", ["inventory_movement_count"], (), ()),
        (["accounting_account", "book"], "journal_entry_detail", ["total_debit"], (), ()),
        (["customer", "voucher_type"], "sales_invoice", ["sales_invoice_count"], (), ()),
        (["supplier", "voucher_type"], "purchase_invoice", ["purchase_invoiced_total"], (), ()),
        (["payment_type", "customer"], "sales_payment", ["sales_payments_total"], (), ()),
        (["dish"], "order_item", ["dish_units_sold", "item_line_count"], (), ()),
        (["customer"], "sales_payment", ["sales_payments_total"], (), ()),
        (["supplier"], "purchase_invoice", ["purchase_invoice_count"], (), ()),
        (["accounting_account"], "journal_entry_detail", ["journal_entry_count"], (), ()),
        (["payment_type"], "purchase_payment", ["purchase_payment_count"], (), ()),
        (["voucher_type"], "sales_invoice", ["invoiced_sales_total"], (), ()),
        (["book"], "journal_entry_detail", ["total_debit", "total_credit"], (), ()),
        (["order_type"], "order_item", ["dish_sales_amount"], (), ()),
    ]
    cond_ev = {"purchase_movement": "Purchase movements have inventory_movement.movement_type = 'Purchase'.",
               "unit_cost_recorded": "A movement has a recorded cost when inventory_movement.unit_cost is not NULL.",
               "quantity_received_recorded": "A line has a recorded reception when purchase_order_item.quantity_received "
                                             "is not NULL."}
    # detalle con filtro del vocabulario del TRAIN
    details = [
        (["voucher_type"], "purchase_invoice", ["purchase_invoice_count", "purchase_invoiced_total"],
         [{"field": "supplier_ruc", "operator": "eq", "value": None}], "sup.ruc = '{v}'",
         "The supplier of a purchase invoice is purchase_invoice.supplier_id; the supplier tax id is supplier.ruc."),
        (["book"], "journal_entry_detail", ["total_debit", "total_credit"],
         [{"field": "account_code", "operator": "eq", "value": None}], "aa.code = '{v}'",
         "The account of an accounting line is journal_entry_detail.account_id; the account code is accounting_account.code."),
        (["payment_type"], "purchase_payment", ["purchase_payments_total"],
         [{"field": "supplier_ruc", "operator": "eq", "value": None}], "sup.ruc = '{v}'",
         "A supplier payment belongs to the supplier of its invoice through purchase_payment.purchase_invoice_id and "
         "purchase_invoice.supplier_id; the supplier tax id is supplier.ruc."),
        (["accounting_account"], "journal_entry_detail", ["total_debit"],
         [{"field": "debit", "operator": "gt", "value": None}], "jed.debit > {v}",
         "Only accounting lines whose journal_entry_detail.debit exceeds the requested value are considered."),
        (["accounting_account"], "journal_entry_detail", ["total_credit", "journal_entry_count"],
         [{"field": "credit", "operator": "gt", "value": None}], "jed.credit > {v}",
         "Only accounting lines whose journal_entry_detail.credit exceeds the requested value are considered."),
    ]
    for dims, fact, metrics, conds, preds in combos:
        concept = M[metrics[0]][2]
        p = PERIODS[rng.randrange(len(PERIODS))]
        intent = "list"
        sql, ev, r, proj, grp, joins, mexp, where = grouped(
            dims, fact, metrics, concept, p, conds, preds, intent=intent,
            extra_ev=[cond_ev[c] for c in conds])
        out.append(_with_groupby_checks("GROUPBY_LIST", sql, ev, r, dims, fact, metrics, proj, grp, joins, mexp, where))
    for k, (dims, fact, metrics, filt, pred, ev_extra) in enumerate(details):
        concept = M[metrics[0]][2]
        p = PERIODS[(k * 5 + 3) % len(PERIODS)]
        val = {"supplier_ruc": f"2060{rng.randrange(1000000, 9999999)}", "account_code": str(rng.choice([1041, 4011,
                                                                                                         6011, 7011, 4212])),
               "debit": rng.choice([40, 60, 90]), "credit": rng.choice([50, 70, 110])}[filt[0]["field"]]
        f = [{**filt[0], "value": val}]
        joins_extra = []
        if "sup.ruc" in pred and fact == "purchase_invoice":
            joins_extra = ["JOIN supplier AS sup ON sup.id = pi.supplier_id"]
        elif "sup.ruc" in pred:
            joins_extra = PATH[("supplier", "purchase_payment")]
        elif "aa.code" in pred:
            joins_extra = ["JOIN accounting_account AS aa ON aa.id = jed.account_id"]
        sql, ev, r, proj, grp, joins, mexp, where = grouped(
            dims, fact, metrics, concept, p, (), (pred.format(v=val),), f, intent="detail", extra_ev=[ev_extra])
        for j in joins_extra:
            if j not in joins:
                joins.append(j)
        sql = (f"SELECT {', '.join(proj + mexp)} FROM {fact} AS {ALIAS[fact]} {' '.join(joins)} WHERE "
               f"{' AND '.join(where)} GROUP BY {', '.join(grp)};").replace("  ", " ")
        out.append(_with_groupby_checks("GROUPBY_LIST", sql, ev, r, dims, fact, metrics, proj, grp, joins, mexp, where))
    return out


def _with_groupby_checks(cat, sql, ev, r, dims, fact, metrics, proj, grp, joins, mexp, where):
    """Alternativa: agregación previa en CTE por las columnas de agrupación; incorrecta: sin agrupar (filas por línea)."""
    gcols = [g.replace(".", "_") for g in grp]
    inner = (f"SELECT {', '.join(f'{g} AS {gc}' for g, gc in zip(grp, gcols))}, "
             f"{', '.join(mexp)} FROM {fact} AS {ALIAS[fact]} {' '.join(joins)}"
             + (f" WHERE {' AND '.join(where)}" if where else "") + f" GROUP BY {', '.join(grp)}")
    out_cols = []
    for pexp, gc in zip(proj, gcols):
        alias = pexp.split(" AS ")[1] if " AS " in pexp else pexp.split(".")[1]
        out_cols.append(f"agg.{gc} AS {alias}")
    alt = (f"WITH agg AS ({inner}) SELECT {', '.join(out_cols + ['agg.' + m for m in metrics])} FROM agg;"
           ).replace("  ", " ")
    line_metrics = []
    for m in metrics:
        e = M[m][1]
        inner_e = e[e.index("(") + 1:-1].replace("DISTINCT ", "")
        line_metrics.append(f"{inner_e if not e.startswith('COUNT') else '1'} AS {m}")
    wrong = (f"SELECT {', '.join(proj + line_metrics)} FROM {fact} AS {ALIAS[fact]} {' '.join(joins)}"
             + (f" WHERE {' AND '.join(where)}" if where else "") + ";").replace("  ", " ")
    return {"categoria": cat, "request": r, "evidence": ev, "sql": sql, "alt": alt, "wrong": wrong}


def gen_cte_multi(rng):
    out = []
    pairs = [  # (sujeto, métricas) — escalares con dos o tres fuentes, cada una con su propia fecha
        ("payments_sales_vs_purchases", ["sales_payments_total", "purchase_payments_total"]),
        ("payments_sales_vs_purchases", ["sales_payment_count", "purchase_payment_count"]),
        ("sales_vs_purchase_invoicing", ["invoiced_sales_total", "purchase_invoiced_total"]),
        ("invoice_counts", ["sales_invoice_count", "purchase_invoice_count"]),
        ("sales_invoicing_vs_collections", ["invoiced_sales_total", "sales_payments_total"]),
        ("sales_invoicing_vs_collections", ["sales_invoice_count", "sales_payment_count"]),
        ("purchase_invoicing_vs_payments", ["purchase_invoice_count", "purchase_payment_count"]),
        ("orders_vs_invoices", ["sales_order_count", "sales_invoice_count"]),
        ("orders_vs_invoices", ["dish_sales_amount", "invoiced_sales_total"]),
        ("orders_vs_collections", ["dish_sales_amount", "sales_payments_total"]),
        ("orders_vs_collections", ["item_line_count", "sales_payment_count"]),
        ("purchases_vs_stock_movements", ["purchase_invoice_count", "inventory_movement_count"]),
        ("accounting_vs_invoicing", ["journal_entry_count", "sales_invoice_count"]),
        ("accounting_vs_invoicing", ["journal_entry_count", "purchase_invoice_count"]),
        ("accounting_vs_payments", ["total_debit", "purchase_payments_total"]),
        ("accounting_vs_payments", ["total_credit", "sales_payments_total"]),
        ("cash_flow_overview", ["sales_payments_total", "purchase_payments_total", "journal_entry_count"]),
        ("activity_overview", ["sales_order_count", "purchase_invoice_count", "inventory_movement_count"]),
        ("invoicing_overview", ["invoiced_sales_total", "purchase_invoiced_total", "sales_payments_total"]),
        ("units_vs_lines", ["dish_units_sold", "sales_invoice_count"]),
        ("collections_vs_stock", ["sales_payment_count", "inventory_movement_count"]),
        ("debit_credit_vs_entries", ["total_debit", "sales_invoice_count"]),
        ("purchase_invoicing_vs_payments", ["purchase_invoiced_total", "purchase_payments_total"]),
        ("accounting_vs_stock", ["journal_entry_count", "inventory_movement_count"]),
        ("orders_vs_supplier_payments", ["sales_order_count", "purchase_payment_count"]),
        ("supplier_payments_vs_sales_invoices", ["purchase_payment_count", "sales_invoice_count"]),
        ("accounting_vs_invoicing", ["total_credit", "purchase_invoiced_total"]),
        ("accounting_vs_invoicing", ["total_debit", "invoiced_sales_total"]),
        ("invoicing_overview", ["sales_invoice_count", "purchase_invoice_count", "journal_entry_count"]),
        ("payments_overview", ["sales_payment_count", "purchase_payment_count", "inventory_movement_count"]),
        ("orders_vs_invoices", ["dish_units_sold", "invoiced_sales_total"]),
        ("activity_overview", ["item_line_count", "purchase_invoice_count", "journal_entry_count"]),
    ]
    for k, (subject, metrics) in enumerate(pairs):
        p = PERIODS[(k * 7 + 1) % len(PERIODS)]
        ctes, alts, cols, ev = [], [], [], []
        for i, m in enumerate(metrics):
            fact, e, concept, phrase = M[m]
            name = f"src_{i + 1}"
            ce = f"COALESCE({e}, 0)" if e.startswith("SUM") else e
            body = f"SELECT {ce} AS {m} {' '.join(fact_from(fact))} WHERE {period_pred(concept, p)}"
            ctes.append(f"{name} AS ({body})")
            alts.append(f"({body}) AS {m}")
            cols.append(f"{name}.{m}")
            ev.append(phrase)
        sql = f"WITH {', '.join(ctes)} SELECT {', '.join(cols)} FROM " + " CROSS JOIN ".join(
            f"src_{i + 1}" for i in range(len(metrics))) + ";"
        alt = f"SELECT {', '.join(alts)};"
        # incorrecta: la segunda fuente sin su propio filtro de período (mezcla períodos)
        wbodies = []
        for i, m in enumerate(metrics):
            fact, e, concept, _ = M[m]
            ce = f"COALESCE({e}, 0)" if e.startswith("SUM") else e
            wbodies.append(f"(SELECT {ce} {' '.join(fact_from(fact))}"
                           + (f" WHERE {period_pred(concept, p)}" if i != 1 else "") + f") AS {m}")
        wrong = f"SELECT {', '.join(wbodies)};"
        if any(M[m][1].startswith("SUM") for m in metrics):
            ev.append(ZERO)
        ev.append("Each amount is filtered by its own date column within the period.")
        out.append({"categoria": "CTE_MULTI",
                    "request": req("aggregate", subject, metrics, [], [], [], [], tobj("date", p), domain="cross_domain"),
                    "evidence": " ".join(ev), "sql": sql, "alt": alt, "wrong": wrong})
    # agrupados por una entidad con dos fuentes
    grouped_pairs = [
        ("payment_type", "payment_type_sales_purchases", ["sales_payments_total", "purchase_payments_total"]),
        ("payment_type", "payment_type_sales_purchases", ["sales_payment_count", "purchase_payment_count"]),
        ("payment_type", "payment_type_sales_purchases", ["sales_payment_count", "purchase_payments_total"]),
        ("customer", "customer_billing_activity", ["sales_invoice_count", "sales_payment_count"]),
        ("customer", "customer_billing_activity", ["invoiced_sales_total", "sales_payment_count"]),
        ("supplier", "supplier_billing_activity", ["purchase_invoice_count", "purchase_payment_count"]),
        ("supplier", "supplier_billing_activity", ["purchase_invoice_count", "purchase_payments_total"]),
        ("customer", "customer_billing_activity", ["invoiced_sales_total", "sales_payments_total"]),
        ("payment_type", "payment_type_sales_purchases", ["sales_payments_total", "purchase_payment_count"]),
    ]
    for k, (ent, subject, metrics) in enumerate(grouped_pairs):
        p = PERIODS[(k * 5 + 2) % len(PERIODS)]
        a = ALIAS[ent]
        key = f"{ent}_key"
        ctes, ev = [], [LINK_EV.get((ent, M[m][0]), "") for m in metrics]
        ev = [M[m][3] for m in metrics] + [e for e in dict.fromkeys(ev) if e]
        for i, m in enumerate(metrics):
            fact, e, concept, _ = M[m]
            path = PATH[(ent, fact)]
            keycol = path[-1].split(" = ")[1]  # p. ej. pi.supplier_id
            j = path[:-1]
            body = (f"SELECT {keycol} AS {key}, {e} AS {m} FROM {fact} AS {ALIAS[fact]} {' '.join(j)} WHERE "
                    f"{period_pred(concept, p)} GROUP BY {keycol}").replace("  ", " ")
            ctes.append((f"src_{i + 1}", body))
        idp, idg = ident(ent)
        coal = [f"COALESCE(src_{i + 1}.{m}, 0) AS {m}" for i, m in enumerate(metrics)]
        sql = (f"WITH {', '.join(f'{n} AS ({b})' for n, b in ctes)}, both_src AS (SELECT COALESCE(src_1.{key}, "
               f"src_2.{key}) AS {key}, {', '.join(coal)} FROM src_1 FULL JOIN src_2 ON src_2.{key} = src_1.{key}) "
               f"SELECT {', '.join(idp)}, {', '.join('both_src.' + m for m in metrics)} FROM both_src JOIN {ent} AS {a} "
               f"ON {a}.id = both_src.{key};")
        alt = (f"WITH {', '.join(f'{n} AS ({b})' for n, b in ctes)} SELECT {', '.join(idp)}, "
               f"{', '.join(coal)} FROM {ent} AS {a} LEFT JOIN src_1 ON src_1.{key} = {a}.id LEFT JOIN src_2 ON "
               f"src_2.{key} = {a}.id WHERE src_1.{key} IS NOT NULL OR src_2.{key} IS NOT NULL;")
        # incorrecta: incluye también las entidades sin actividad en ninguna de las fuentes
        wrong = alt.split(" WHERE src_1.")[0] + ";"
        ev.append(f"Each amount is filtered by its own date column within the period, and a {ent.replace('_', ' ')} "
                  f"with activity in only one source returns 0 for the other.")
        out.append({"categoria": "CTE_MULTI",
                    "request": req("aggregate", subject, metrics, [ent], [ent], [], [], tobj("date", p),
                                   domain="cross_domain"),
                    "evidence": " ".join(ev), "sql": sql, "alt": alt, "wrong": wrong})
    return out


def gen_hierarchy(rng):
    out = []
    PJ = "JOIN accounting_account AS parent ON parent.id = child.parent_id"
    cid = ["child.id AS child_account_id", "child.code AS child_code", "child.name AS child_name"]
    pid = ["parent.id AS parent_account_id", "parent.code AS parent_code", "parent.name AS parent_name"]
    cg, pg = ["child.id", "child.code", "child.name"], ["parent.id", "parent.code", "parent.name"]
    base_ev = "Each account may point to a parent account through accounting_account.parent_id."
    variants = [  # (dims, métricas, filtros)
        (["child_account", "parent_account"], [], None),
        (["child_account", "parent_account"], [], "account_code"),
        (["parent_account"], ["total_credit"], None),
        (["parent_account"], ["total_debit", "total_credit"], None),
        (["parent_account"], ["journal_entry_count"], None),
        (["parent_account"], ["total_credit", "journal_entry_count"], None),
        (["parent_account"], ["total_debit"], "debit"),
        (["parent_account"], ["total_credit"], "credit"),
        (["child_account", "parent_account"], ["total_debit"], None),
        (["child_account", "parent_account"], ["total_credit"], None),
        (["child_account", "parent_account"], ["total_debit", "total_credit"], None),
        (["child_account", "parent_account"], ["journal_entry_count"], None),
        (["child_account", "parent_account"], ["total_debit"], "account_code"),
        (["parent_account"], ["total_debit", "total_credit"], "account_code"),
        (["parent_account"], ["journal_entry_count"], "debit"),
        (["child_account", "parent_account"], ["total_credit", "journal_entry_count"], "credit"),
        (["parent_account"], ["total_debit", "journal_entry_count"], None),
        (["child_account", "parent_account"], ["total_credit"], "debit"),
        (["child_account", "parent_account"], ["total_debit", "journal_entry_count"], None),
    ]
    for k, (dims, metrics, flt) in enumerate(variants):
        for rep in range(2):
            if not metrics and rep:
                continue
            p = PERIODS[(k * 3 + rep * 5) % len(PERIODS)] if metrics else None
            proj = (cid if "child_account" in dims else []) + pid
            grp = (cg if "child_account" in dims else []) + pg
            ev = [base_ev]
            filters, preds = [], []
            if flt == "account_code":
                v = str(rng.choice([10, 40, 60, 70]) + rep)
                filters = [{"field": "account_code", "operator": "eq", "value": v}]
                preds.append(f"parent.code = '{v}'")
                ev.append("The requested account code identifies the parent account through accounting_account.code.")
            elif flt in ("debit", "credit"):
                v = rng.choice([40, 70, 110]) + 10 * rep
                filters = [{"field": flt, "operator": "gt", "value": v}]
                preds.append(f"jed.{flt} > {v}")
                ev.append(f"Only accounting lines whose journal_entry_detail.{flt} exceeds the requested value count.")
            if not metrics:
                sql = (f"SELECT {', '.join(proj)} FROM accounting_account AS child {PJ}"
                       + (f" WHERE {' AND '.join(preds)}" if preds else "") + ";")
                alt = (f"SELECT {', '.join(proj)} FROM accounting_account AS parent JOIN accounting_account AS child "
                       f"ON child.parent_id = parent.id" + (f" WHERE {' AND '.join(preds)}" if preds else "") + ";")
                wrong = (f"SELECT {', '.join(proj)} FROM accounting_account AS child {PJ.replace('JOIN', 'JOIN', 1)}"
                         .replace("parent.id = child.parent_id", "parent.parent_id = child.id")
                         + (f" WHERE {' AND '.join(preds)}" if preds else "") + ";")
                ev.append("List each account together with its parent; accounts without a parent are not listed.")
                r = req("list", "accounting_account_hierarchy", [], dims, [], [], filters, None, domain="accounting")
            else:
                mexp = [f"{M[m][1]} AS {m}" for m in metrics]
                where = [period_pred("journal_entry_date", p)] + preds
                frm = (f"FROM journal_entry_detail AS jed JOIN journal_entry AS je ON je.id = jed.entry_id JOIN "
                       f"accounting_account AS child ON child.id = jed.account_id {PJ}")
                sql = f"SELECT {', '.join(proj + mexp)} {frm} WHERE {' AND '.join(where)} GROUP BY {', '.join(grp)};"
                gcols = [g.replace(".", "_") for g in grp]
                inner = (f"SELECT jed.account_id, {', '.join(mexp)} FROM journal_entry_detail AS jed JOIN journal_entry "
                         f"AS je ON je.id = jed.entry_id WHERE {' AND '.join(w for w in where if not w.startswith('parent.'))}"
                         f" GROUP BY jed.account_id")
                if any(m == "journal_entry_count" for m in metrics) or len(dims) == 1 or any(
                        w.startswith("parent.") for w in where):
                    # alternativa: subconsulta derivada de líneas fechadas y luego jerarquía
                    lines = (f"SELECT jed.account_id, jed.entry_id, jed.debit, jed.credit FROM journal_entry_detail AS "
                             f"jed JOIN journal_entry AS je ON je.id = jed.entry_id WHERE "
                             f"{' AND '.join(w for w in where if not w.startswith('parent.'))}")
                    malt = [M[m][1].replace("jed.", "l.").replace("je.id", "l.entry_id") + f" AS {m}" for m in metrics]
                    alt = (f"SELECT {', '.join(proj + malt)} FROM ({lines}) AS l JOIN accounting_account AS child ON "
                           f"child.id = l.account_id {PJ}" + (f" WHERE {' AND '.join(w for w in where if w.startswith('parent.'))}"
                                                              if any(w.startswith('parent.') for w in where) else "")
                           + f" GROUP BY {', '.join(grp)};")
                else:
                    alt = (f"WITH per_account AS ({inner}) SELECT {', '.join(proj)}, "
                           f"{', '.join('per_account.' + m for m in metrics)} FROM per_account JOIN accounting_account AS "
                           f"child ON child.id = per_account.account_id {PJ};")
                # incorrecta: atribuye a la propia cuenta en lugar de al padre
                wproj = [x.replace("parent.", "child.") for x in pid]
                wgrp = [x.replace("parent.", "child.") for x in pg]
                if "child_account" in dims:
                    wrong = sql.replace(f" {PJ}", " LEFT JOIN accounting_account AS parent ON parent.id = child.parent_id")
                else:
                    wrong = (f"SELECT {', '.join(wproj + mexp)} FROM journal_entry_detail AS jed JOIN journal_entry AS je ON"
                             f" je.id = jed.entry_id JOIN accounting_account AS child ON child.id = jed.account_id WHERE "
                             f"{' AND '.join(w.replace('parent.', 'child.') for w in where)} GROUP BY {', '.join(wgrp)};")
                ev += [M[m][3] for m in metrics]
                ev.append("Activity of an account is reported under its parent account; accounts without a parent "
                          "are left out.")
                r = req("aggregate", "accounting_account_hierarchy", metrics, dims, dims, [], filters,
                        tobj("journal_entry_date", p), domain="accounting")
            out.append({"categoria": "JERARQUIA", "request": r, "evidence": " ".join(ev), "sql": sql, "alt": alt,
                        "wrong": wrong})
    return out


def gen_having(rng):
    out = []
    combos = [
        (["supplier"], "purchase_invoice", "purchase_invoice_count", "gte", 3, (), ()),
        (["supplier"], "purchase_invoice", "purchase_invoiced_total", "gt", 450, (), ()),
        (["supplier"], "purchase_payment", "purchase_payments_total", "lt", 250, (), ()),
        (["supplier"], "purchase_payment", "purchase_payment_count", "gte", 2, (), ()),
        (["customer"], "sales_invoice", "sales_invoice_count", "gte", 2, (), ()),
        (["customer"], "sales_invoice", "invoiced_sales_total", "lte", 300, (), ()),
        (["customer"], "sales_payment", "sales_payment_count", "gt", 2, (), ()),
        (["payment_type"], "sales_payment", "sales_payment_count", "gt", 6, (), ()),
        (["payment_type"], "sales_payment", "sales_payments_total", "gte", 900, (), ()),
        (["payment_type"], "purchase_payment", "purchase_payment_count", "lte", 7, (), ()),
        (["payment_type"], "purchase_payment", "purchase_payments_total", "gt", 700, (), ()),
        (["dish"], "order_item", "dish_units_sold", "gte", 60, (), ()),
        (["dish"], "order_item", "dish_sales_amount", "gt", 500, (), ()),
        (["dish"], "order_item", "item_line_count", "lt", 4, (), ()),
        (["dish"], "order_item", "average_historical_unit_price", "gte", 100, (), ()),
        (["supply"], "inventory_movement", "inventory_movement_count", "gte", 2, ("purchase_movement",),
         ("im.movement_type = 'Purchase'",)),
        (["supply"], "inventory_movement", "average_movement_unit_cost", "gt", 100, ("unit_cost_recorded",),
         ("im.unit_cost IS NOT NULL",)),
        (["supply"], "purchase_order_item", "ordered_quantity", "gt", 80, (), ()),
        (["supply"], "purchase_order_item", "average_purchase_unit_price", "lt", 90, (), ()),
        (["accounting_account"], "journal_entry_detail", "total_debit", "gt", 400, (), ()),
        (["accounting_account"], "journal_entry_detail", "total_credit", "lte", 300, (), ()),
        (["accounting_account"], "journal_entry_detail", "journal_entry_count", "gte", 3, (), ()),
        (["voucher_type"], "sales_invoice", "sales_invoice_count", "gt", 5, (), ()),
        (["voucher_type"], "purchase_invoice", "purchase_invoiced_total", "gte", 800, (), ()),
        (["book"], "journal_entry", "journal_entry_count", "gt", 6, (), ()),
        (["order_type"], "sales_order", "sales_order_count", "gte", 8, (), ()),
        (["movement_type"], "inventory_movement", "inventory_movement_count", "lt", 9, (), ()),
        (["customer", "payment_type"], "sales_payment", "sales_payments_total", "gt", 150, (), ()),
        (["supplier", "voucher_type"], "purchase_invoice", "purchase_invoice_count", "gte", 2, (), ()),
        (["dish", "order_type"], "order_item", "dish_units_sold", "gt", 30, (), ()),
        (["accounting_account", "book"], "journal_entry_detail", "total_credit", "gte", 200, (), ()),
        (["sales_invoice"], "sales_payment", "sales_payment_count", "gte", 2, (), ()),
        (["customer"], "sales_payment", "sales_payments_total", "lt", 200, (), ()),
        (["supply"], "inventory_movement", "inventory_movement_count", "gt", 3, (), ()),
        (["purchase_invoice"], "purchase_payment", "purchase_payments_total", "gte", 250, (), ()),
    ]
    OPS = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<="}
    cond_ev = {"purchase_movement": "Purchase movements have inventory_movement.movement_type = 'Purchase'.",
               "unit_cost_recorded": "A movement has a recorded cost when inventory_movement.unit_cost is not NULL."}
    for k, (dims, fact, m, op, val, conds, preds) in enumerate(combos):
        concept = M[m][2]
        p = PERIODS[(k * 11 + 4) % len(PERIODS)]
        sql, ev, r, proj, grp, joins, mexp, where = grouped(
            dims, fact, [m], concept, p, conds, preds, intent="aggregate",
            extra_ev=[cond_ev[c] for c in conds] + ["The threshold applies to the value computed for each group."])
        r["filters"] = [{"field": m, "operator": op, "value": val}]
        hv = f" HAVING {M[m][1]} {OPS[op]} {val}"
        sql = sql[:-1] + hv + ";"
        inner = sql[:-1].replace(hv, "")
        alt = f"SELECT * FROM ({inner}) AS g WHERE g.{m} {OPS[op]} {val};"
        wrong = inner + ";"
        out.append({"categoria": "HAVING", "request": r, "evidence": ev, "sql": sql, "alt": alt, "wrong": wrong})
    return out


def gen_join3(rng):
    out = []
    specs = [  # (dims, hechos, joins, métricas, frases)
        (["customer", "payment_type"], "sales_payment",
         ["JOIN sales_invoice AS si ON si.id = sp.sales_invoice_id", "JOIN customer AS c ON c.id = si.customer_id",
          "JOIN payment_type AS pt ON pt.id = sp.payment_type_id"],
         [["sales_payments_total"], ["sales_payment_count"], ["sales_payments_total", "sales_payment_count"]]),
        (["supplier", "payment_type"], "purchase_payment",
         ["JOIN purchase_invoice AS pi ON pi.id = pp.purchase_invoice_id",
          "JOIN supplier AS sup ON sup.id = pi.supplier_id", "JOIN payment_type AS pt ON pt.id = pp.payment_type_id"],
         [["purchase_payments_total"], ["purchase_payment_count"], ["purchase_payment_count", "purchase_payments_total"]]),
        (["customer", "accounting_account"], "journal_entry_detail",
         ["JOIN journal_entry AS je ON je.id = jed.entry_id", "JOIN sales_invoice AS si ON si.id = je.sales_invoice_id",
          "JOIN customer AS c ON c.id = si.customer_id", "JOIN accounting_account AS aa ON aa.id = jed.account_id"],
         [["total_debit"], ["total_credit"], ["total_debit", "total_credit"], ["journal_entry_count"]]),
        (["supplier", "accounting_account"], "journal_entry_detail",
         ["JOIN journal_entry AS je ON je.id = jed.entry_id",
          "JOIN purchase_invoice AS pi ON pi.id = je.purchase_invoice_id",
          "JOIN supplier AS sup ON sup.id = pi.supplier_id", "JOIN accounting_account AS aa ON aa.id = jed.account_id"],
         [["total_debit"], ["total_credit"], ["total_credit", "journal_entry_count"]]),
        (["customer"], "journal_entry_detail",
         ["JOIN journal_entry AS je ON je.id = jed.entry_id", "JOIN sales_invoice AS si ON si.id = je.sales_invoice_id",
          "JOIN customer AS c ON c.id = si.customer_id"],
         [["total_debit"], ["journal_entry_count", "total_credit"]]),
        (["supplier"], "journal_entry_detail",
         ["JOIN journal_entry AS je ON je.id = jed.entry_id",
          "JOIN purchase_invoice AS pi ON pi.id = je.purchase_invoice_id",
          "JOIN supplier AS sup ON sup.id = pi.supplier_id"],
         [["total_credit"], ["total_debit", "journal_entry_count"]]),
        (["supplier", "accounting_account", "book"], "journal_entry_detail",
         ["JOIN journal_entry AS je ON je.id = jed.entry_id",
          "JOIN purchase_invoice AS pi ON pi.id = je.purchase_invoice_id",
          "JOIN supplier AS sup ON sup.id = pi.supplier_id", "JOIN accounting_account AS aa ON aa.id = jed.account_id"],
         [["total_debit"]]),
        (["customer", "payment_type", "voucher_type"], "sales_payment",
         ["JOIN sales_invoice AS si ON si.id = sp.sales_invoice_id", "JOIN customer AS c ON c.id = si.customer_id",
          "JOIN payment_type AS pt ON pt.id = sp.payment_type_id"],
         [["sales_payments_total"], ["sales_payment_count"]]),
        (["supplier", "payment_type", "voucher_type"], "purchase_payment",
         ["JOIN purchase_invoice AS pi ON pi.id = pp.purchase_invoice_id",
          "JOIN supplier AS sup ON sup.id = pi.supplier_id", "JOIN payment_type AS pt ON pt.id = pp.payment_type_id"],
         [["purchase_payments_total"]]),
    ]
    ev_links = {
        "sales_payment": "A customer payment belongs to the customer of its invoice through sales_payment.sales_invoice_id "
                         "and sales_invoice.customer_id; its method is sales_payment.payment_type_id.",
        "purchase_payment": "A supplier payment belongs to the supplier of its invoice through "
                            "purchase_payment.purchase_invoice_id and purchase_invoice.supplier_id; its method is "
                            "purchase_payment.payment_type_id.",
        "journal_entry_detail": "An accounting line belongs to its entry through journal_entry_detail.entry_id and to "
                                "its account through journal_entry_detail.account_id; the entry points to an invoice "
                                "through journal_entry.sales_invoice_id or journal_entry.purchase_invoice_id.",
        "order_item": "An ordered line belongs to its order through order_item.order_id and to its dish through "
                      "order_item.dish_id; the service type is sales_order.order_type.",
    }
    k = 0
    for dims, fact, joins, msets in specs:
        for metrics in msets:
            for timed in (True, False) if fact != "order_item" else (True,):
                concept = M[metrics[0]][2] if timed else None
                p = PERIODS[(k * 7 + 5) % len(PERIODS)]
                k += 1
                proj, grp = [], []
                for dname in dims:
                    if dname in SCALAR:
                        src = {"voucher_type": "si" if "si" in " ".join(joins) and "sales" in fact else "pi",
                               "book": "je", "order_type": "so"}[dname]
                        col = SCALAR[dname]
                        proj.append(f"{src}.{col}" + (f" AS {dname}" if col != dname else ""))
                        grp.append(f"{src}.{col}")
                    else:
                        a, b = ident(dname)
                        proj += a
                        grp += b
                mexp = [f"{M[m][1]} AS {m}" for m in metrics]
                where = [period_pred(concept, p)] if concept else []
                frm = f"FROM {fact} AS {ALIAS[fact]} {' '.join(joins)}"
                sql = (f"SELECT {', '.join(proj + mexp)} {frm}" + (f" WHERE {' AND '.join(where)}" if where else "")
                       + f" GROUP BY {', '.join(grp)};")
                # alternativa: mismas uniones en otro orden (desde la entidad principal) — equivalencia de orden de JOIN
                rev = list(reversed(joins))
                alt = (f"SELECT {', '.join(proj + mexp)} {frm.split(' JOIN ')[0]} " + " ".join(rev)
                       + (f" WHERE {' AND '.join(where)}" if where else "") + f" GROUP BY {', '.join(grp)};")
                if "journal_entry_detail" == fact and joins[1].startswith("JOIN sales_invoice") and len(joins) > 2:
                    # en el orden inverso la unión de customer precede a sales_invoice: usar CTE de líneas
                    alt = (f"WITH lines AS (SELECT jed.*, je.sales_invoice_id, je.book, je.entry_date FROM "
                           f"journal_entry_detail AS jed JOIN journal_entry AS je ON je.id = jed.entry_id) SELECT "
                           + ", ".join(x.replace("je.", "jed.") for x in proj + mexp).replace("COUNT(DISTINCT jed.id)",
                                                                                            "COUNT(DISTINCT jed.entry_id)")
                           + " FROM lines AS jed JOIN sales_invoice AS si ON si.id = jed.sales_invoice_id "
                           + " ".join(j for j in joins[2:])
                           + (f" WHERE {' AND '.join(w.replace('je.', 'jed.') for w in where)}" if where else "")
                           + f" GROUP BY {', '.join(g.replace('je.', 'jed.') for g in grp)};")
                elif "journal_entry_detail" == fact:
                    alt = (f"WITH lines AS (SELECT jed.*, je.purchase_invoice_id, je.book, je.entry_date FROM "
                           f"journal_entry_detail AS jed JOIN journal_entry AS je ON je.id = jed.entry_id) SELECT "
                           + ", ".join(x.replace("je.", "jed.") for x in proj + mexp).replace("COUNT(DISTINCT jed.id)",
                                                                                            "COUNT(DISTINCT jed.entry_id)")
                           + " FROM lines AS jed JOIN purchase_invoice AS pi ON pi.id = jed.purchase_invoice_id "
                           + " ".join(j for j in joins[2:])
                           + (f" WHERE {' AND '.join(w.replace('je.', 'jed.') for w in where)}" if where else "")
                           + f" GROUP BY {', '.join(g.replace('je.', 'jed.') for g in grp)};")
                elif fact in ("sales_payment", "purchase_payment"):
                    alt = (f"SELECT {', '.join(proj + mexp)} FROM {fact} AS {ALIAS[fact]} {joins[2]} {joins[0]} {joins[1]}"
                           + (f" WHERE {' AND '.join(where)}" if where else "") + f" GROUP BY {', '.join(grp)};")
                else:
                    alt = (f"SELECT {', '.join(proj + mexp)} FROM {fact} AS {ALIAS[fact]} {joins[1]} {joins[0]}"
                           + (f" WHERE {' AND '.join(where)}" if where else "") + f" GROUP BY {', '.join(grp)};")
                # incorrecta: una unión sin su condición correcta (atribución a la entidad equivocada)
                if fact == "sales_payment":
                    wrong = sql.replace("pt.id = sp.payment_type_id", "pt.id = si.customer_id")
                elif fact == "purchase_payment":
                    wrong = sql.replace("pt.id = pp.payment_type_id", "pt.id = pi.supplier_id")
                elif fact == "journal_entry_detail":
                    wrong = sql.replace("je.id = jed.entry_id", "je.id = jed.account_id")
                else:
                    wrong = sql.replace("d.id = oi.dish_id", "d.id = oi.order_id")
                ev = [M[m][3] for m in metrics] + [ev_links[fact]]
                r = req("aggregate", fact, metrics, dims, dims, [], [], tobj(concept, p) if concept else None,
                        domain="cross_domain" if fact == "journal_entry_detail" else DOMAIN[fact])
                out.append({"categoria": "JOIN3", "request": r, "evidence": " ".join(ev), "sql": sql, "alt": alt,
                            "wrong": wrong})
    return out


# =========================================================================== pasos

def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def step_generate():
    rng = random.Random(20261108)
    cands = []
    for g in (gen_exists, gen_groupby_list, gen_cte_multi, gen_hierarchy, gen_having, gen_join3):
        cands += g(rng)
    counts = Counter()
    for c in cands:
        counts[c["categoria"]] += 1
        c["id"] = f"LB-XSTR-{c['categoria'].replace('_', '')[:6]}-{counts[c['categoria']]:03d}"
        c["tables"] = tables_of(c["sql"])
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / "candidatos.jsonl"
    with p.open("x", encoding="utf-8") as fh:
        fh.write("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cands))
    print("candidatos por categoría:", dict(counts), "->", p)


def skeleton_of(sql):
    import re
    import sqlglot
    s = re.sub(r"'[^']*'", "'?'", sql)
    s = re.sub(r"\b\d+(\.\d+)?\b", "0", s)
    return sqlglot.parse_one(s, read="postgres").sql(normalize=True)


def step_validate():
    from benchmarks.dev_v2_pilot.run_pilot import mschema, union_schema
    from data.audit_contract_sql_consistency import Case, audit_case, case_class, load_catalogs, parse_prompt, \
        parse_schema
    from data.audit_sql_hints_v2 import scan, scan_request, verdict
    from data.leakage_audit_v20 import collect, keys
    from evaluation.contract_parity import mschema_ok, parts, render, serialization_ok
    from evaluation.evaluate_dev_v2 import validate_sql
    from evaluation.generate_dev_v2 import training_template
    from evaluation.pg_equivalence.runner import assert_local_dsn, run_detailed
    dsn = os.environ.get("XIYAN_LOCAL_PG_DSN", "")
    assert_local_dsn(dsn)
    cands = [json.loads(l) for l in (OUT / "candidatos.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    tables, fks = union_schema()
    cat = load_catalogs()
    tmpl = training_template()
    sets, _ = collect()
    P = {lvl: {k[lvl] for _, k in sets["P"]} for lvl in ("sql_exacto", "sql_normalizado", "esqueleto",
                                                           "firma_solicitud", "firma_plantilla")}
    V = {lvl: {k[lvl] for _, k in sets["V"]} for lvl in ("sql_exacto", "sql_normalizado", "esqueleto", "firma_solicitud")}
    H = {lvl: {k[lvl] for _, k in sets["H"]} for lvl in ("sql_exacto", "sql_normalizado")}
    train_rows = [json.loads(l) for l in TRAIN.read_text(encoding="utf-8").splitlines() if l.strip()]
    train_sk = {skeleton_of(r["messages"][1]["content"]) for r in train_rows}
    res, plan = {}, []
    for c in cands:
        why = []
        for k in ("sql", "alt", "wrong"):
            if validate_sql(c[k])[1]:
                why.append(f"validate_sql({k}): {validate_sql(c[k])[2]}")
        names = [t for t in c["tables"] if t in tables]  # sin nombres de CTE
        schema_text = mschema(tables, fks, names)
        prompt = render(tmpl, c["request"], schema_text, c["evidence"])
        pp = parts(prompt)
        if not (serialization_ok(pp) and mschema_ok(pp["schema"]) and pp["termina_en_sql"]):
            why.append("prompt fuera del formato de entrenamiento")
        q2, ev2, _, _ = parse_prompt(prompt)
        if q2 != c["request"] or ev2 != c["evidence"]:
            why.append("el prompt no reproduce solicitud/evidencia")
        if not why:
            findings = audit_case(Case(c["id"], "struct_v20x", c["id"], "generado", c["request"], c["evidence"],
                                       parse_schema(prompt), c["sql"]), cat)
            worst = case_class(findings)
            if worst != "CORRECTO":
                why.append("consistencia " + worst + ": " + "; ".join(sorted({f.rule + " " + f.causa for f in findings
                                                                             if f.clasificacion != "CORRECTO"}))[:300])
            if verdict(scan(c["evidence"])) != "ACEPTABLE" or scan_request(c["request"]):
                why.append("pista SQL en evidencia/solicitud")
            kk = keys(c["request"], c["sql"])
            hitp = [l for l in P if kk[l] in P[l]]
            hitv = [l for l in V if kk[l] in V[l]]
            hith = [l for l in H if kk[l] in H[l]]
            if hitp:
                why.append(f"coincide con DEV (firmas {hitp})")
            if hitv:
                why.append(f"coincide con validación histórica (firmas {hitv})")
            if hith:
                why.append(f"duplicado del TRAIN ({hith})")
            c["_keys"] = kk
        c["_prompt"], c["_schema_text"] = prompt, schema_text
        res[c["id"]] = why
        if not why:
            plan.append({"id": c["id"] + "::alt", "tipo_cambio": "NINGUNO", "sql_original": c["sql"],
                         "sql_propuesto": c["alt"], "schema_text": schema_text, "order_keys": []})
            plan.append({"id": c["id"] + "::wrong", "tipo_cambio": "NINGUNO", "sql_original": c["sql"],
                         "sql_propuesto": c["wrong"], "schema_text": schema_text, "order_keys": []})
    # Una ejecución por candidato: los escenarios genéricos cosechan solo SUS fechas y literales (filas concentradas).
    eq = {}
    for i in range(0, len(plan), 2):
        eq.update(run_detailed(plan[i:i + 2], dsn))
    for c in cands:
        if res[c["id"]]:
            continue
        a, w = eq[c["id"] + "::alt"]["estado"], eq[c["id"] + "::wrong"]["estado"]
        c["_equivalencia"] = {"alternativa": a, "incorrecta": w}
        if a != "EQUIVALENTE_EN_ESCENARIOS":
            res[c["id"]].append(f"positiva: alternativa {a}")
        if w != "NO_EQUIVALENTE":
            res[c["id"]].append(f"negativa: incorrecta {w}")
    # duplicados internos y tope por esqueleto
    seen_norm, sk_count = set(), Counter()
    ok = [c for c in cands if not res[c["id"]]]
    for c in ok:
        n = c["_keys"]["sql_normalizado"]
        sk = skeleton_of(c["sql"])
        c["_skeleton"] = sk
        if n in seen_norm:
            res[c["id"]].append("duplicado interno")
        elif sk_count[sk] >= 2:
            res[c["id"]].append("más de 2 ejemplos con el mismo esqueleto")
        else:
            seen_norm.add(n)
            sk_count[sk] += 1
    approved = [c for c in cands if not res[c["id"]]]
    by_cat = defaultdict(list)
    for c in approved:
        by_cat[c["categoria"]].append(c)
    final = []
    for k, n in TARGETS.items():
        final += by_cat[k][:n]
    rng = random.Random(20261108)
    sample = sorted(rng.sample([c["id"] for c in final], math.ceil(0.1 * len(final)))) if final else []
    rej = Counter()
    for i, w in res.items():
        for x in w:
            rej[x.split(":")[0].split(" (")[0]] += 1
    report = {"fecha_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "certificacion": TAG,
              "candidatos": len(cands), "aprobados_verificacion": len(approved), "seleccionados": len(final),
              "objetivo": TARGETS,
              "por_categoria": {k: {"candidatos": sum(1 for c in cands if c["categoria"] == k),
                                    "aprobados": len(by_cat[k]), "seleccionados": min(len(by_cat[k]), TARGETS[k])}
                                for k in TARGETS},
              "motivos_rechazo": dict(rej.most_common()),
              "esqueletos": {"distintos_en_seleccion": len({c["_skeleton"] for c in final}),
                             "max_por_esqueleto": max(Counter(c["_skeleton"] for c in final).values()) if final else 0,
                             "seleccion_con_esqueleto_del_TRAIN": sum(1 for c in final if c["_skeleton"] in train_sk)},
              "muestra_revision_manual": {"semilla": 20261108, "n": len(sample), "ids": sample,
                                          "estado": "PENDIENTE_REVISION_MANUAL"},
              "entradas_sha256": {"candidatos.jsonl": sha(OUT / "candidatos.jsonl"), "train_v17": sha(TRAIN)},
              "rechazos": {i: w for i, w in res.items() if w}}
    with (OUT / "validacion.json").open("x", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    with (OUT / "aprobados.jsonl").open("x", encoding="utf-8") as fh:
        for c in final:
            fh.write(json.dumps({"id": c["id"], "categoria": c["categoria"], "dialect": "postgresql",
                                 "contract_version": "1.0", "certificacion": TAG,
                                 "messages": [{"role": "user", "content": c["_prompt"]},
                                              {"role": "assistant", "content": c["sql"]}],
                                 "equivalencia": c["_equivalencia"]}, ensure_ascii=False) + "\n")
    with (OUT / "muestra_revision_manual.jsonl").open("x", encoding="utf-8") as fh:
        for c in final:
            if c["id"] in sample:
                fh.write(json.dumps({"id": c["id"], "categoria": c["categoria"], "request": c["request"],
                                     "evidence": c["evidence"], "sql": c["sql"], "estado": "PENDIENTE_REVISION_MANUAL",
                                     "revisor": "", "veredicto": "", "notas": ""}, ensure_ascii=False) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "rechazos"}, ensure_ascii=False, indent=1))


def step_build():
    from data.prepare_training_data import load_split
    val = json.loads((OUT / "validacion.json").read_text(encoding="utf-8"))
    if val["entradas_sha256"]["train_v17"] != sha(TRAIN):
        raise SystemExit("El TRAIN v1.7 cambió desde la validación")
    new = [json.loads(l) for l in (OUT / "aprobados.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    orig = TRAIN.read_text(encoding="utf-8")
    rows = [json.loads(l) for l in orig.splitlines() if l.strip()]
    lines = [json.dumps({"id": r["id"], "dialect": rows[0]["dialect"], "contract_version": rows[0]["contract_version"],
                         "messages": r["messages"]}, ensure_ascii=False) for r in new]
    out = OUT / f"train_v17_400_mas_{len(new)}.jsonl"
    with out.open("x", encoding="utf-8") as fh:
        fh.write(orig if orig.endswith("\n") else orig + "\n")
        fh.write("\n".join(lines) + "\n")
    data = load_split("train", out, "1.0")  # tokenización en CPU (mismas reglas que el entrenamiento)
    lens = [len(x["input_ids"]) for x in data]
    lab = [sum(1 for t in x["labels"] if t != -100) for x in data]
    man = {"fecha_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "certificacion": TAG,
           "archivo": str(out.relative_to(ROOT)) if out.is_relative_to(ROOT) else str(out), "sha256": sha(out), "registros": len(rows) + len(new),
           "originales": len(rows), "nuevos": len(new), "originales_intactos_sha256": sha(TRAIN),
           "primeras_400_lineas_identicas": out.read_text(encoding="utf-8").splitlines()[:len(rows)] == orig.splitlines(),
           "tokens": {"max": max(lens), "media": round(sum(lens) / len(lens), 1), "max_nuevos": max(lens[len(rows):]),
                      "etiquetados_max": max(lab)},
           "aprobados_sha256": sha(OUT / "aprobados.jsonl"), "validacion_sha256": sha(OUT / "validacion.json")}
    with (OUT / "manifest_train.json").open("x", encoding="utf-8") as fh:
        json.dump(man, fh, ensure_ascii=False, indent=2)
    print(json.dumps(man, ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--step", choices=("generate", "validate", "build"), required=True)
    {"generate": step_generate, "validate": step_validate, "build": step_build}[ap.parse_args().step]()


if __name__ == "__main__":
    main()
