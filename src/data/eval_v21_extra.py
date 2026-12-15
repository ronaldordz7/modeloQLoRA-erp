#!/usr/bin/env python3
"""Conjunto de evaluación ADICIONAL v2.1 (30 casos, NO_CERTIFICADO, sin revisión humana).

  XIYAN_LOCAL_PG_DSN=... ./venvQLoRA/bin/python src/data/eval_v21_extra.py --step freeze

Casos redactados a mano (pregunta, solicitud, evidencia con la SALIDA EXPLÍCITA, SQL Gold, escenarios con el resultado
esperado calculado a mano y errores habituales). No proceden del generador de TRAIN ni de los 20 casos DEV, y no leen el
test congelado. `freeze` comprueba en PostgreSQL local aislado que:
  - el Gold es un único SELECT válido y en cada escenario devuelve exactamente las filas esperadas (calculadas fuera de
    SQL) con las columnas declaradas, y al menos un escenario tiene filas;
  - cada error habitual se distingue del Gold en al menos un escenario (resultado distinto o error);
  - no coincide con el DEV (ninguna firma) ni con el TRAIN v2.0x (SQL exacto, normalizado ni esqueleto);
y congela registros + fixtures (formato de evaluate_dev_v2 --exploratorio) con manifiesto SHA-256.
USO: solo evaluación. Prohibido usar estos Gold o escenarios para construir, seleccionar o corregir TRAIN; el
generador v2.1 solo consulta sus FIRMAS HASH para EXCLUIR coincidencias.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

OUT = ROOT / "data/candidates/v2.1_eval_extra"
RECORDS, FIXTURES, MANIFEST = OUT / "eval_30.jsonl", OUT / "eval_30_fixtures.json", OUT / "manifest.json"
TAG = "NO_CERTIFICADA"
TRAIN_V20X = ROOT / "data/candidates/v2.0_struct_exploratory/train_v17_400_mas_235.jsonl"


def R(intent, subject, metrics, dims, group_by=(), conditions=(), filters=(), time=None, order_by=(), domain=None):
    return {"comparison": None, "conditions": list(conditions), "dimensions": list(dims), "domain": domain,
            "filters": list(filters), "group_by": list(group_by), "intent": intent, "limit": None,
            "metrics": list(metrics), "order_by": list(order_by), "subject": subject, "time": time}


def T(concept, a, b, grain=None):
    return {"concept": concept, "start": a, "end_exclusive": b, "grain": grain}


def out_sentence(cols):
    return "Output columns, in this order: " + ", ".join(cols) + "."


# --------------------------------------------------------------------------- datos sintéticos
ACC = [{"id": 1, "parent_id": None, "code": "60", "name": "Compras"},
       {"id": 2, "parent_id": 1, "code": "601", "name": "Mercaderias"},
       {"id": 3, "parent_id": 1, "code": "602", "name": "Insumos"},
       {"id": 4, "parent_id": None, "code": "70", "name": "Ventas"},
       {"id": 5, "parent_id": 4, "code": "701", "name": "Ventas platos"},
       {"id": 6, "parent_id": None, "code": "10", "name": "Caja"}]
JE_H = [{"id": 1, "entry_date": "2028-01-10"}, {"id": 2, "entry_date": "2028-02-05"},
        {"id": 3, "entry_date": "2028-03-31"}, {"id": 4, "entry_date": "2028-04-01"},
        {"id": 5, "entry_date": "2027-12-31"}]


def _jed(i, e, a, d, c):
    return {"id": i, "entry_id": e, "account_id": a, "debit": d, "credit": c}


JED_H = [_jed(1, 1, 2, "100.00", "0.00"), _jed(2, 1, 6, "0.00", "100.00"), _jed(3, 2, 3, "50.00", "0.00"),
         _jed(4, 2, 2, "30.00", "0.00"), _jed(5, 2, 6, "0.00", "80.00"), _jed(6, 3, 5, "0.00", "200.00"),
         _jed(7, 3, 6, "200.00", "0.00"), _jed(8, 4, 2, "999.00", "0.00"), _jed(9, 5, 5, "0.00", "777.00")]
HIER = {"accounting_account": ACC, "journal_entry": JE_H, "journal_entry_detail": JED_H}

SUP = [{"id": 1, "ruc": "20100000001", "business_name": "Alfa SAC"},
       {"id": 2, "ruc": "20100000002", "business_name": "Beta EIRL"},
       {"id": 3, "ruc": "20100000003", "business_name": "Gamma SA"}]
PI = [{"id": 1, "supplier_id": 1, "series": "F001", "number": 1, "issued_at": "2028-05-03", "total_amount": "100.00"},
      {"id": 2, "supplier_id": 1, "series": "F001", "number": 2, "issued_at": "2028-06-10", "total_amount": "50.00"},
      {"id": 3, "supplier_id": 2, "series": "F002", "number": 1, "issued_at": "2028-04-20", "total_amount": "80.00"},
      {"id": 4, "supplier_id": 2, "series": "F002", "number": 2, "issued_at": "2028-05-15", "total_amount": "70.00"}]


def _pp(i, inv, amt, at, pt):
    return {"id": i, "purchase_invoice_id": inv, "amount": amt, "paid_at": at, "payment_type_id": pt}


PP = [_pp(1, 1, "60.00", "2028-05-20 00:00:00", 1), _pp(2, 3, "80.00", "2028-05-02 10:00:00", 2),
      _pp(4, 2, "50.00", "2028-06-30 23:00:00", 2), _pp(6, 4, "15.00", "2028-06-01 00:00:00", 1),
      _pp(7, 1, "40.00", "2028-07-01 00:00:00", 1), _pp(8, 1, "10.00", "2028-06-02 00:00:00", 1)]
JE_P = [{"id": 1, "entry_date": "2028-05-04", "purchase_invoice_id": 1},
        {"id": 2, "entry_date": "2028-05-16", "purchase_invoice_id": 4},
        {"id": 3, "entry_date": "2028-04-21", "purchase_invoice_id": 3},
        {"id": 4, "entry_date": "2028-06-11", "purchase_invoice_id": 2},
        {"id": 5, "entry_date": "2028-06-15", "purchase_invoice_id": 1},
        {"id": 6, "entry_date": "2028-05-05", "purchase_invoice_id": 3}]

CUS = [{"id": 1, "document_number": "40000001", "first_name": "Ana", "last_name": "Rios"},
       {"id": 2, "document_number": "40000002", "first_name": "Luis", "last_name": "Vega"},
       {"id": 3, "document_number": "40000003", "first_name": "Rosa", "last_name": "Paz"}]


def _si(i, c, at, tot, vt="FAC"):
    return {"id": i, "customer_id": c, "voucher_type": vt, "series": "F010", "number": i, "issued_at": at,
            "total_amount": tot}


SI = [_si(1, 1, "2028-08-02", "200.00"), _si(2, 1, "2028-08-20", "100.00"), _si(3, 2, "2028-07-30", "90.00"),
      _si(4, 2, "2028-09-01", "60.00")]


def _sp(i, inv, amt, at, pt=1):
    return {"id": i, "sales_invoice_id": inv, "amount": amt, "paid_at": at, "payment_type_id": pt}


SP = [_sp(1, 1, "150.00", "2028-08-05 00:00:00", 1), _sp(2, 3, "90.00", "2028-08-01 00:00:00", 2),
      _sp(3, 2, "100.00", "2028-09-02 00:00:00", 2), _sp(4, 1, "50.00", "2028-08-31 23:59:59", 2)]
JE_S = [{"id": 11, "entry_date": "2028-08-03", "sales_invoice_id": 1},
        {"id": 12, "entry_date": "2028-08-10", "sales_invoice_id": 3},
        {"id": 13, "entry_date": "2028-09-05", "sales_invoice_id": 2}]
PT = [{"id": 1, "name": "Efectivo"}, {"id": 2, "name": "Tarjeta"}]


def fx(**tables):
    return copy.deepcopy(tables)


MJ = T("purchase_payment_date", "2028-05-01", "2028-07-01")
PERIOD_PUR = ("TIMESTAMP '2028-05-01 00:00:00'", "TIMESTAMP '2028-07-01 00:00:00'")
Q1 = T("journal_entry_date", "2028-01-01", "2028-04-01")
AUG_SP = T("sales_payment_date", "2028-08-01", "2028-09-01")
AUG_SI = T("sales_invoice_date", "2028-08-01", "2028-09-01")
JE_Q1 = "e.entry_date >= DATE '2028-01-01' AND e.entry_date < DATE '2028-04-01'"
FROM_HIER = ("FROM journal_entry_detail AS d JOIN journal_entry AS e ON e.id = d.entry_id "
             "JOIN accounting_account AS a ON a.id = d.account_id")
PP_MJ = "pp.paid_at >= TIMESTAMP '2028-05-01 00:00:00' AND pp.paid_at < TIMESTAMP '2028-07-01 00:00:00'"
PI_MJ = "pi.issued_at >= DATE '2028-05-01' AND pi.issued_at < DATE '2028-07-01'"
SP_AUG = "sp.paid_at >= TIMESTAMP '2028-08-01 00:00:00' AND sp.paid_at < TIMESTAMP '2028-09-01 00:00:00'"
SI_AUG = "si.issued_at >= DATE '2028-08-01' AND si.issued_at < DATE '2028-09-01'"
JE_AUG = "e.entry_date >= DATE '2028-08-01' AND e.entry_date < DATE '2028-09-01'"
JE_MJ = "e.entry_date >= DATE '2028-05-01' AND e.entry_date < DATE '2028-07-01'"

HIER_EV = ("An accounting account may have a parent account, given by accounting_account.parent_id; an account with "
           "no parent has nothing above it.")
CASES = []


def case(cid, fam, pregunta, request, evidence, sql, salida, escenarios, errores):
    CASES.append({"id": cid, "familia": fam, "pregunta": pregunta, "request": request,
                  "evidence": evidence + " " + out_sentence(salida), "sql": sql, "salida": salida,
                  "escenarios": escenarios, "errores": errores})


# =========================================================================== F1 jerarquía padre-hija
case("EV21-JER-01", "JERARQUIA_PADRE",
     "¿Cuánto se abonó en el primer trimestre de 2028 en las subcuentas de la cuenta 70?",
     R("aggregate", "parent_account_activity", ["total_credit"], ["parent_account"], ["parent_account"],
       filters=[{"field": "parent_account_code", "operator": "eq", "value": "70"}], time=Q1, domain="accounting"),
     HIER_EV + " Credits are journal_entry_detail.credit and belong to the date journal_entry.entry_date of their "
               "entry. The credits posted to a sub-account are added to its parent, and the requested code identifies "
               "that parent by accounting_account.code.",
     f"SELECT p.id AS parent_account_id, p.code AS parent_code, p.name AS parent_name, SUM(d.credit) AS total_credit "
     f"{FROM_HIER} JOIN accounting_account AS p ON p.id = a.parent_id WHERE {JE_Q1} AND p.code = '70' GROUP BY p.id, "
     f"p.code, p.name;",
     ["parent_account_id", "parent_code", "parent_name", "total_credit"],
     [(fx(**HIER), [[4, "70", "Ventas", "200.00"]])],
     [f"SELECT a.id AS parent_account_id, a.code AS parent_code, a.name AS parent_name, SUM(d.credit) AS total_credit "
      f"{FROM_HIER} JOIN accounting_account AS p ON p.id = a.parent_id WHERE {JE_Q1} AND p.code = '70' GROUP BY a.id, "
      f"a.code, a.name;",
      f"SELECT p.id AS parent_account_id, p.code AS parent_code, p.name AS parent_name, SUM(d.credit) AS total_credit "
      f"{FROM_HIER} JOIN accounting_account AS p ON p.id = a.parent_id WHERE {JE_Q1} AND a.code = '70' GROUP BY p.id, "
      f"p.code, p.name;"])

case("EV21-JER-02", "JERARQUIA_PADRE", "¿Qué subcuentas cuelgan de la cuenta 60?",
     R("list", "account_tree", [], ["child_account", "parent_account"],
       filters=[{"field": "parent_account_code", "operator": "eq", "value": "60"}], domain="accounting"),
     HIER_EV + " The requested code identifies the parent account by accounting_account.code; list the accounts "
               "directly below it.",
     "SELECT a.id AS child_account_id, a.code AS child_code, a.name AS child_name, p.code AS parent_code "
     "FROM accounting_account AS a JOIN accounting_account AS p ON p.id = a.parent_id WHERE p.code = '60';",
     ["child_account_id", "child_code", "child_name", "parent_code"],
     [(fx(accounting_account=ACC), [[2, "601", "Mercaderias", "60"], [3, "602", "Insumos", "60"]])],
     ["SELECT a.id AS child_account_id, a.code AS child_code, a.name AS child_name, p.code AS parent_code "
      "FROM accounting_account AS a JOIN accounting_account AS p ON p.id = a.parent_id WHERE a.code = '60';",
      "SELECT a.id AS child_account_id, a.code AS child_code, a.name AS child_name, p.code AS parent_code "
      "FROM accounting_account AS a JOIN accounting_account AS p ON a.id = p.parent_id WHERE p.code = '60';"])

case("EV21-JER-03", "JERARQUIA_PADRE",
     "En el primer trimestre de 2028, ¿en cuántos asientos distintos intervino alguna subcuenta de cada cuenta padre y "
     "cuánto se abonó en ellas?",
     R("aggregate", "parent_account_activity", ["journal_entry_count", "total_credit"], ["parent_account"],
       ["parent_account"], time=Q1, domain="accounting"),
     HIER_EV + " An entry is one row of journal_entry dated by journal_entry.entry_date; an entry that touches "
               "several sub-accounts of the same parent counts once for that parent. Credits are "
               "journal_entry_detail.credit. Accounts without a parent are not reported.",
     f"SELECT p.id AS parent_account_id, p.code AS parent_code, p.name AS parent_name, COUNT(DISTINCT e.id) AS "
     f"journal_entry_count, SUM(d.credit) AS total_credit {FROM_HIER} JOIN accounting_account AS p ON p.id = "
     f"a.parent_id WHERE {JE_Q1} GROUP BY p.id, p.code, p.name;",
     ["parent_account_id", "parent_code", "parent_name", "journal_entry_count", "total_credit"],
     [(fx(**HIER), [[1, "60", "Compras", 2, "0.00"], [4, "70", "Ventas", 1, "200.00"]])],
     [f"SELECT p.id AS parent_account_id, p.code AS parent_code, p.name AS parent_name, COUNT(d.id) AS "
      f"journal_entry_count, SUM(d.credit) AS total_credit {FROM_HIER} JOIN accounting_account AS p ON p.id = "
      f"a.parent_id WHERE {JE_Q1} GROUP BY p.id, p.code, p.name;"])

case("EV21-JER-04", "JERARQUIA_PADRE",
     "En febrero de 2028, ¿cuánto se abonó y cuánto se cargó en las subcuentas de cada cuenta padre?",
     R("aggregate", "parent_account_activity", ["total_credit", "total_debit"], ["parent_account"],
       ["parent_account"], time=T("journal_entry_date", "2028-02-01", "2028-03-01"), domain="accounting"),
     HIER_EV + " Credits are journal_entry_detail.credit and debits journal_entry_detail.debit, dated by "
               "journal_entry.entry_date of their entry. Amounts of a sub-account are added to its parent; accounts "
               "without a parent are not reported.",
     f"SELECT p.id AS parent_account_id, p.code AS parent_code, p.name AS parent_name, SUM(d.credit) AS total_credit, "
     f"SUM(d.debit) AS total_debit {FROM_HIER} JOIN accounting_account AS p ON p.id = a.parent_id WHERE "
     f"e.entry_date >= DATE '2028-02-01' AND e.entry_date < DATE '2028-03-01' GROUP BY p.id, p.code, p.name;",
     ["parent_account_id", "parent_code", "parent_name", "total_credit", "total_debit"],
     [(fx(**HIER), [[1, "60", "Compras", "0.00", "80.00"]])],
     [f"SELECT a.id AS parent_account_id, a.code AS parent_code, a.name AS parent_name, SUM(d.credit) AS total_credit, "
      f"SUM(d.debit) AS total_debit {FROM_HIER} WHERE e.entry_date >= DATE '2028-02-01' AND e.entry_date < "
      f"DATE '2028-03-01' AND a.parent_id IS NOT NULL GROUP BY a.id, a.code, a.name;",
      f"SELECT p.id AS parent_account_id, p.code AS parent_code, p.name AS parent_name, SUM(d.credit) AS total_credit, "
      f"SUM(d.debit) AS total_debit {FROM_HIER} JOIN accounting_account AS p ON p.id = a.parent_id WHERE {JE_Q1} "
      f"GROUP BY p.id, p.code, p.name;"])

case("EV21-JER-05", "JERARQUIA_PADRE",
     "En el primer trimestre de 2028, ¿cuánto suman los cargos mayores de 40 por subcuenta, junto con su cuenta padre?",
     R("aggregate", "account_tree_activity", ["total_debit"], ["child_account", "parent_account"],
       ["child_account", "parent_account"], filters=[{"field": "debit", "operator": "gt", "value": 40}], time=Q1,
       domain="accounting"),
     HIER_EV + " Debits are journal_entry_detail.debit, dated by journal_entry.entry_date of their entry; only "
               "individual lines whose debit exceeds the threshold take part. Each sub-account is shown with its "
               "parent; accounts without a parent are not reported.",
     f"SELECT a.id AS child_account_id, a.code AS child_code, p.id AS parent_account_id, p.code AS parent_code, "
     f"SUM(d.debit) AS total_debit {FROM_HIER} JOIN accounting_account AS p ON p.id = a.parent_id WHERE {JE_Q1} AND "
     f"d.debit > 40 GROUP BY a.id, a.code, p.id, p.code;",
     ["child_account_id", "child_code", "parent_account_id", "parent_code", "total_debit"],
     [(fx(**HIER), [[2, "601", 1, "60", "100.00"], [3, "602", 1, "60", "50.00"]])],
     [f"SELECT a.id AS child_account_id, a.code AS child_code, p.id AS parent_account_id, p.code AS parent_code, "
      f"SUM(d.debit) AS total_debit {FROM_HIER} JOIN accounting_account AS p ON p.id = a.parent_id WHERE {JE_Q1} "
      f"GROUP BY a.id, a.code, p.id, p.code HAVING SUM(d.debit) > 40;",
      f"SELECT a.id AS child_account_id, a.code AS child_code, p.id AS parent_account_id, p.code AS parent_code, "
      f"SUM(d.debit) AS total_debit {FROM_HIER} LEFT JOIN accounting_account AS p ON p.id = a.parent_id WHERE {JE_Q1} "
      f"AND d.debit > 40 GROUP BY a.id, a.code, p.id, p.code;"])

# =========================================================================== F2 CTE con dos rutas de JOIN
PUR = dict(supplier=SUP, purchase_invoice=PI, purchase_payment=PP)
SUP_EV = ("A supplier invoice is a row of purchase_invoice issued on purchase_invoice.issued_at for the supplier "
          "purchase_invoice.supplier_id. A supplier payment is a row of purchase_payment paid on "
          "purchase_payment.paid_at and belongs to the supplier of the invoice it pays.")
case("EV21-CTE2-01", "CTE_DOS_RUTAS",
     "Entre mayo y junio de 2028, ¿cuánto facturó cada proveedor y cuántos pagos se le hicieron?",
     R("aggregate", "supplier_activity_mix", ["purchase_invoiced_total", "purchase_payment_count"], ["supplier"],
       ["supplier"], time=T("date", "2028-05-01", "2028-07-01"), domain="purchases"),
     SUP_EV + " Invoiced purchases are purchase_invoice.total_amount. Invoices are dated by their issue date and "
              "payments by their payment date, each within the period; a supplier active on only one side shows 0 "
              "on the other, and suppliers with no activity are omitted.",
     f"WITH inv AS (SELECT pi.supplier_id, SUM(pi.total_amount) AS purchase_invoiced_total FROM purchase_invoice AS pi "
     f"WHERE {PI_MJ} GROUP BY pi.supplier_id), pay AS (SELECT pi2.supplier_id, COUNT(pp.id) AS purchase_payment_count "
     f"FROM purchase_payment AS pp JOIN purchase_invoice AS pi2 ON pi2.id = pp.purchase_invoice_id WHERE {PP_MJ} "
     f"GROUP BY pi2.supplier_id) SELECT s.id AS supplier_id, s.business_name, COALESCE(inv.purchase_invoiced_total, 0) "
     f"AS purchase_invoiced_total, COALESCE(pay.purchase_payment_count, 0) AS purchase_payment_count FROM supplier AS s "
     f"LEFT JOIN inv ON inv.supplier_id = s.id LEFT JOIN pay ON pay.supplier_id = s.id WHERE inv.supplier_id IS NOT "
     f"NULL OR pay.supplier_id IS NOT NULL;",
     ["supplier_id", "business_name", "purchase_invoiced_total", "purchase_payment_count"],
     [(fx(**PUR), [[1, "Alfa SAC", "150.00", 3], [2, "Beta EIRL", "70.00", 2]])],
     [f"SELECT s.id AS supplier_id, s.business_name, SUM(pi.total_amount) AS purchase_invoiced_total, COUNT(pp.id) AS "
      f"purchase_payment_count FROM supplier AS s JOIN purchase_invoice AS pi ON pi.supplier_id = s.id JOIN "
      f"purchase_payment AS pp ON pp.purchase_invoice_id = pi.id WHERE {PI_MJ} AND {PP_MJ} GROUP BY s.id, "
      f"s.business_name;",
      f"WITH inv AS (SELECT pi.supplier_id, SUM(pi.total_amount) AS purchase_invoiced_total, COUNT(pp.id) AS "
      f"purchase_payment_count FROM purchase_invoice AS pi LEFT JOIN purchase_payment AS pp ON pp.purchase_invoice_id = "
      f"pi.id WHERE {PI_MJ} GROUP BY pi.supplier_id) SELECT s.id AS supplier_id, s.business_name, "
      f"inv.purchase_invoiced_total, inv.purchase_payment_count FROM supplier AS s JOIN inv ON inv.supplier_id = s.id;"])

SAL = dict(customer=CUS, sales_invoice=SI, sales_payment=SP)
CUS_EV = ("A customer invoice is a row of sales_invoice issued on sales_invoice.issued_at for the customer "
          "sales_invoice.customer_id. A customer payment is a row of sales_payment paid on sales_payment.paid_at and "
          "belongs to the customer of the invoice it pays.")
case("EV21-CTE2-02", "CTE_DOS_RUTAS",
     "En agosto de 2028, ¿cuántas facturas se emitieron a cada cliente y cuánto pagó cada uno?",
     R("aggregate", "customer_activity_mix", ["sales_invoice_count", "sales_payments_total"], ["customer"],
       ["customer"], time=T("date", "2028-08-01", "2028-09-01"), domain="sales"),
     CUS_EV + " Money received is sales_payment.amount. Invoices are dated by their issue date and payments by their "
              "payment date, each within the period; a customer active on only one side shows 0 on the other, and "
              "customers with no activity are omitted.",
     f"WITH inv AS (SELECT si.customer_id, COUNT(si.id) AS sales_invoice_count FROM sales_invoice AS si WHERE {SI_AUG} "
     f"GROUP BY si.customer_id), pay AS (SELECT si2.customer_id, SUM(sp.amount) AS sales_payments_total FROM "
     f"sales_payment AS sp JOIN sales_invoice AS si2 ON si2.id = sp.sales_invoice_id WHERE {SP_AUG} GROUP BY "
     f"si2.customer_id) SELECT c.id AS customer_id, c.first_name, c.last_name, COALESCE(inv.sales_invoice_count, 0) AS "
     f"sales_invoice_count, COALESCE(pay.sales_payments_total, 0) AS sales_payments_total FROM customer AS c LEFT JOIN "
     f"inv ON inv.customer_id = c.id LEFT JOIN pay ON pay.customer_id = c.id WHERE inv.customer_id IS NOT NULL OR "
     f"pay.customer_id IS NOT NULL;",
     ["customer_id", "first_name", "last_name", "sales_invoice_count", "sales_payments_total"],
     [(fx(**SAL), [[1, "Ana", "Rios", 2, "200.00"], [2, "Luis", "Vega", 0, "90.00"]])],
     [f"WITH inv AS (SELECT si.customer_id, COUNT(si.id) AS sales_invoice_count FROM sales_invoice AS si WHERE {SI_AUG} "
      f"GROUP BY si.customer_id), pay AS (SELECT si2.customer_id, SUM(sp.amount) AS sales_payments_total FROM "
      f"sales_payment AS sp JOIN sales_invoice AS si2 ON si2.id = sp.sales_invoice_id WHERE {SP_AUG} GROUP BY "
      f"si2.customer_id) SELECT c.id AS customer_id, c.first_name, c.last_name, inv.sales_invoice_count, "
      f"pay.sales_payments_total FROM customer AS c JOIN inv ON inv.customer_id = c.id JOIN pay ON pay.customer_id = "
      f"c.id;",
      f"SELECT c.id AS customer_id, c.first_name, c.last_name, COUNT(DISTINCT si.id) AS sales_invoice_count, "
      f"COALESCE(SUM(sp.amount), 0) AS sales_payments_total FROM customer AS c JOIN sales_invoice AS si ON "
      f"si.customer_id = c.id LEFT JOIN sales_payment AS sp ON sp.sales_invoice_id = si.id WHERE {SI_AUG} GROUP BY "
      f"c.id, c.first_name, c.last_name;"])

case("EV21-CTE2-03", "CTE_DOS_RUTAS",
     "Entre mayo y junio de 2028, ¿cuántos asientos contables tocaron facturas de cada proveedor y cuánto se le pagó?",
     R("aggregate", "supplier_accounting_and_payments", ["journal_entry_count", "purchase_payments_total"],
       ["supplier"], ["supplier"], time=T("date", "2028-05-01", "2028-07-01"), domain="cross_domain"),
     SUP_EV + " An accounting entry is a row of journal_entry dated by journal_entry.entry_date that belongs to the "
              "supplier of the invoice in journal_entry.purchase_invoice_id. Money paid is purchase_payment.amount. "
              "Entries are dated by their entry date and payments by their payment date, each within the period; a "
              "supplier active on only one side shows 0 on the other, and suppliers with no activity are omitted.",
     f"WITH ent AS (SELECT pi.supplier_id, COUNT(DISTINCT e.id) AS journal_entry_count FROM journal_entry AS e JOIN "
     f"purchase_invoice AS pi ON pi.id = e.purchase_invoice_id WHERE {JE_MJ} GROUP BY pi.supplier_id), pay AS (SELECT "
     f"pi2.supplier_id, SUM(pp.amount) AS purchase_payments_total FROM purchase_payment AS pp JOIN purchase_invoice AS "
     f"pi2 ON pi2.id = pp.purchase_invoice_id WHERE {PP_MJ} GROUP BY pi2.supplier_id) SELECT s.id AS supplier_id, "
     f"s.business_name, COALESCE(ent.journal_entry_count, 0) AS journal_entry_count, "
     f"COALESCE(pay.purchase_payments_total, 0) AS purchase_payments_total FROM supplier AS s LEFT JOIN ent ON "
     f"ent.supplier_id = s.id LEFT JOIN pay ON pay.supplier_id = s.id WHERE ent.supplier_id IS NOT NULL OR "
     f"pay.supplier_id IS NOT NULL;",
     ["supplier_id", "business_name", "journal_entry_count", "purchase_payments_total"],
     [(fx(journal_entry=JE_P, **PUR), [[1, "Alfa SAC", 3, "120.00"], [2, "Beta EIRL", 2, "95.00"]])],
     [f"WITH ent AS (SELECT pi.supplier_id, COUNT(DISTINCT e.id) AS journal_entry_count FROM journal_entry AS e JOIN "
      f"purchase_invoice AS pi ON pi.id = e.purchase_invoice_id WHERE {PI_MJ} GROUP BY pi.supplier_id), pay AS (SELECT "
      f"pi2.supplier_id, SUM(pp.amount) AS purchase_payments_total FROM purchase_payment AS pp JOIN purchase_invoice AS "
      f"pi2 ON pi2.id = pp.purchase_invoice_id WHERE {PP_MJ} GROUP BY pi2.supplier_id) SELECT s.id AS supplier_id, "
      f"s.business_name, COALESCE(ent.journal_entry_count, 0) AS journal_entry_count, "
      f"COALESCE(pay.purchase_payments_total, 0) AS purchase_payments_total FROM supplier AS s LEFT JOIN ent ON "
      f"ent.supplier_id = s.id LEFT JOIN pay ON pay.supplier_id = s.id WHERE ent.supplier_id IS NOT NULL OR "
      f"pay.supplier_id IS NOT NULL;",
      f"SELECT s.id AS supplier_id, s.business_name, COUNT(DISTINCT e.id) AS journal_entry_count, SUM(pp.amount) AS "
      f"purchase_payments_total FROM supplier AS s JOIN purchase_invoice AS pi ON pi.supplier_id = s.id JOIN "
      f"journal_entry AS e ON e.purchase_invoice_id = pi.id JOIN purchase_payment AS pp ON pp.purchase_invoice_id = "
      f"pi.id WHERE {JE_MJ} AND {PP_MJ} GROUP BY s.id, s.business_name;"])

case("EV21-CTE2-04", "CTE_DOS_RUTAS",
     "En agosto de 2028, ¿cuántos asientos contables se registraron para facturas de cada cliente y cuánto se le facturó?",
     R("aggregate", "customer_accounting_and_billing", ["journal_entry_count", "invoiced_sales_total"], ["customer"],
       ["customer"], time=T("date", "2028-08-01", "2028-09-01"), domain="cross_domain"),
     CUS_EV + " An accounting entry is a row of journal_entry dated by journal_entry.entry_date that belongs to the "
              "customer of the invoice in journal_entry.sales_invoice_id. Invoiced sales are "
              "sales_invoice.total_amount. Entries are dated by their entry date and invoices by their issue date, "
              "each within the period; a customer active on only one side shows 0 on the other, and customers with no "
              "activity are omitted.",
     f"WITH ent AS (SELECT si.customer_id, COUNT(DISTINCT e.id) AS journal_entry_count FROM journal_entry AS e JOIN "
     f"sales_invoice AS si ON si.id = e.sales_invoice_id WHERE {JE_AUG} GROUP BY si.customer_id), inv AS (SELECT "
     f"si2.customer_id, SUM(si2.total_amount) AS invoiced_sales_total FROM sales_invoice AS si2 WHERE si2.issued_at >= "
     f"DATE '2028-08-01' AND si2.issued_at < DATE '2028-09-01' GROUP BY si2.customer_id) SELECT c.id AS customer_id, "
     f"c.first_name, c.last_name, COALESCE(ent.journal_entry_count, 0) AS journal_entry_count, "
     f"COALESCE(inv.invoiced_sales_total, 0) AS invoiced_sales_total FROM customer AS c LEFT JOIN ent ON "
     f"ent.customer_id = c.id LEFT JOIN inv ON inv.customer_id = c.id WHERE ent.customer_id IS NOT NULL OR "
     f"inv.customer_id IS NOT NULL;",
     ["customer_id", "first_name", "last_name", "journal_entry_count", "invoiced_sales_total"],
     [(fx(journal_entry=JE_S, customer=CUS, sales_invoice=SI), [[1, "Ana", "Rios", 1, "300.00"],
                                                               [2, "Luis", "Vega", 1, "0.00"]])],
     [f"SELECT c.id AS customer_id, c.first_name, c.last_name, COUNT(DISTINCT e.id) AS journal_entry_count, "
      f"SUM(si.total_amount) AS invoiced_sales_total FROM customer AS c JOIN sales_invoice AS si ON si.customer_id = "
      f"c.id JOIN journal_entry AS e ON e.sales_invoice_id = si.id WHERE {JE_AUG} AND {SI_AUG} GROUP BY c.id, "
      f"c.first_name, c.last_name;"])

case("EV21-CTE2-05", "CTE_DOS_RUTAS",
     "En agosto de 2028, ¿cuántos pagos hizo cada cliente y en cuántos asientos aparecen sus facturas?",
     R("aggregate", "customer_payments_and_accounting", ["sales_payment_count", "journal_entry_count"], ["customer"],
       ["customer"], time=T("date", "2028-08-01", "2028-09-01"), domain="cross_domain"),
     CUS_EV + " An accounting entry is a row of journal_entry dated by journal_entry.entry_date that belongs to the "
              "customer of the invoice in journal_entry.sales_invoice_id. Payments are dated by their payment date and "
              "entries by their entry date, each within the period, whatever the issue date of the invoice; a "
              "customer active on only one side shows 0 on the other, and customers with no activity are omitted.",
     f"WITH pay AS (SELECT si.customer_id, COUNT(sp.id) AS sales_payment_count FROM sales_payment AS sp JOIN "
     f"sales_invoice AS si ON si.id = sp.sales_invoice_id WHERE {SP_AUG} GROUP BY si.customer_id), ent AS (SELECT "
     f"si2.customer_id, COUNT(DISTINCT e.id) AS journal_entry_count FROM journal_entry AS e JOIN sales_invoice AS si2 "
     f"ON si2.id = e.sales_invoice_id WHERE {JE_AUG} GROUP BY si2.customer_id) SELECT c.id AS customer_id, "
     f"c.first_name, c.last_name, COALESCE(pay.sales_payment_count, 0) AS sales_payment_count, "
     f"COALESCE(ent.journal_entry_count, 0) AS journal_entry_count FROM customer AS c LEFT JOIN pay ON pay.customer_id "
     f"= c.id LEFT JOIN ent ON ent.customer_id = c.id WHERE pay.customer_id IS NOT NULL OR ent.customer_id IS NOT "
     f"NULL;",
     ["customer_id", "first_name", "last_name", "sales_payment_count", "journal_entry_count"],
     [(fx(journal_entry=JE_S, **SAL), [[1, "Ana", "Rios", 2, 1], [2, "Luis", "Vega", 1, 1]])],
     [f"WITH pay AS (SELECT si.customer_id, COUNT(sp.id) AS sales_payment_count FROM sales_payment AS sp JOIN "
      f"sales_invoice AS si ON si.id = sp.sales_invoice_id WHERE {SI_AUG} GROUP BY si.customer_id), ent AS (SELECT "
      f"si2.customer_id, COUNT(DISTINCT e.id) AS journal_entry_count FROM journal_entry AS e JOIN sales_invoice AS si2 "
      f"ON si2.id = e.sales_invoice_id WHERE {JE_AUG} GROUP BY si2.customer_id) SELECT c.id AS customer_id, "
      f"c.first_name, c.last_name, COALESCE(pay.sales_payment_count, 0) AS sales_payment_count, "
      f"COALESCE(ent.journal_entry_count, 0) AS journal_entry_count FROM customer AS c LEFT JOIN pay ON "
      f"pay.customer_id = c.id LEFT JOIN ent ON ent.customer_id = c.id WHERE pay.customer_id IS NOT NULL OR "
      f"ent.customer_id IS NOT NULL;"])

# =========================================================================== F3 dimensiones temporales derivadas
DAY_EV = "The calendar day of a payment is the date part of sales_payment.paid_at; days without payments are not listed."


def _spt(i, amt, at, pt=1):
    return {"id": i, "amount": amt, "paid_at": at, "payment_type_id": pt}


case("EV21-TMP-01", "TEMPORAL_DERIVADA", "¿Cuánto se cobró cada día entre el 1 y el 4 de marzo de 2028?",
     R("timeseries", "daily_collections", ["sales_payments_total"], ["payment_day"], ["payment_day"],
       time=T("sales_payment_date", "2028-03-01", "2028-03-05", "day"),
       order_by=[{"direction": "asc", "field": "payment_day"}], domain="sales"),
     "Money received is sales_payment.amount. " + DAY_EV + " Days are listed from the earliest.",
     "SELECT CAST(sp.paid_at AS DATE) AS payment_day, SUM(sp.amount) AS sales_payments_total FROM sales_payment AS sp "
     "WHERE sp.paid_at >= TIMESTAMP '2028-03-01 00:00:00' AND sp.paid_at < TIMESTAMP '2028-03-05 00:00:00' "
     "GROUP BY CAST(sp.paid_at AS DATE) ORDER BY payment_day ASC;",
     ["payment_day", "sales_payments_total"],
     [(fx(sales_payment=[_spt(1, "100.00", "2028-03-01 09:00:00"), _spt(2, "50.00", "2028-03-01 18:30:00"),
                         _spt(3, "70.00", "2028-03-03 00:00:00"), _spt(4, "20.00", "2028-03-04 23:59:59"),
                         _spt(5, "999.00", "2028-03-05 00:00:00"), _spt(6, "5.00", "2028-02-29 23:59:00")]),
       [["2028-03-01", "150.00"], ["2028-03-03", "70.00"], ["2028-03-04", "20.00"]])],
     ["SELECT sp.paid_at AS payment_day, SUM(sp.amount) AS sales_payments_total FROM sales_payment AS sp WHERE "
      "sp.paid_at >= TIMESTAMP '2028-03-01 00:00:00' AND sp.paid_at < TIMESTAMP '2028-03-05 00:00:00' GROUP BY "
      "sp.paid_at ORDER BY payment_day ASC;",
      "SELECT DATE_TRUNC('day', sp.paid_at) AS payment_day, SUM(sp.amount) AS sales_payments_total FROM sales_payment "
      "AS sp WHERE sp.paid_at >= TIMESTAMP '2028-03-01 00:00:00' AND sp.paid_at < TIMESTAMP '2028-03-05 00:00:00' "
      "GROUP BY DATE_TRUNC('day', sp.paid_at) ORDER BY payment_day ASC;"])

case("EV21-TMP-02", "TEMPORAL_DERIVADA",
     "Del 1 al 3 de marzo de 2028, ¿cuántos cobros hubo por día y por medio de pago?",
     R("aggregate", "daily_collections_by_method", ["sales_payment_count"], ["payment_day", "payment_type"],
       ["payment_day", "payment_type"], time=T("sales_payment_date", "2028-03-01", "2028-03-04", "day"),
       domain="sales"),
     "Each customer payment is one row of sales_payment; its method is sales_payment.payment_type_id. " + DAY_EV,
     "SELECT CAST(sp.paid_at AS DATE) AS payment_day, pt.id AS payment_type_id, pt.name, COUNT(sp.id) AS "
     "sales_payment_count FROM sales_payment AS sp JOIN payment_type AS pt ON pt.id = sp.payment_type_id WHERE "
     "sp.paid_at >= TIMESTAMP '2028-03-01 00:00:00' AND sp.paid_at < TIMESTAMP '2028-03-04 00:00:00' GROUP BY "
     "CAST(sp.paid_at AS DATE), pt.id, pt.name;",
     ["payment_day", "payment_type_id", "name", "sales_payment_count"],
     [(fx(payment_type=PT, sales_payment=[_spt(1, "10.00", "2028-03-01 09:00:00", 1),
                                          _spt(2, "10.00", "2028-03-01 18:30:00", 2),
                                          _spt(3, "10.00", "2028-03-01 20:00:00", 1),
                                          _spt(4, "10.00", "2028-03-03 10:00:00", 2),
                                          _spt(5, "10.00", "2028-03-04 00:00:00", 1)]),
       [["2028-03-01", 1, "Efectivo", 2], ["2028-03-01", 2, "Tarjeta", 1], ["2028-03-03", 2, "Tarjeta", 1]])],
     ["SELECT sp.paid_at AS payment_day, pt.id AS payment_type_id, pt.name, COUNT(sp.id) AS sales_payment_count FROM "
      "sales_payment AS sp JOIN payment_type AS pt ON pt.id = sp.payment_type_id WHERE sp.paid_at >= TIMESTAMP "
      "'2028-03-01 00:00:00' AND sp.paid_at < TIMESTAMP '2028-03-04 00:00:00' GROUP BY sp.paid_at, pt.id, pt.name;"])

JE_OCT = [{"id": 1, "entry_date": "2028-10-01"}, {"id": 2, "entry_date": "2028-10-01"},
          {"id": 3, "entry_date": "2028-10-03"}, {"id": 4, "entry_date": "2028-10-04"}]
case("EV21-TMP-03", "TEMPORAL_DERIVADA", "¿Cuánto se cargó por fecha contable del 1 al 3 de octubre de 2028?",
     R("timeseries", "daily_debits", ["total_debit"], ["journal_entry_date"], ["journal_entry_date"],
       time=T("journal_entry_date", "2028-10-01", "2028-10-04", "day"),
       order_by=[{"direction": "asc", "field": "journal_entry_date"}], domain="accounting"),
     "Debits are journal_entry_detail.debit; a line takes the accounting date journal_entry.entry_date of its entry. "
     "Dates without entries are not listed; dates are listed from the earliest.",
     "SELECT e.entry_date AS journal_entry_date, SUM(d.debit) AS total_debit FROM journal_entry_detail AS d JOIN "
     "journal_entry AS e ON e.id = d.entry_id WHERE e.entry_date >= DATE '2028-10-01' AND e.entry_date < "
     "DATE '2028-10-04' GROUP BY e.entry_date ORDER BY journal_entry_date ASC;",
     ["journal_entry_date", "total_debit"],
     [(fx(journal_entry=JE_OCT, journal_entry_detail=[_jed(1, 1, 1, "100.00", "0.00"), _jed(2, 1, 2, "0.00", "100.00"),
                                                      _jed(3, 2, 1, "40.00", "0.00"), _jed(4, 3, 1, "25.00", "0.00"),
                                                      _jed(5, 4, 1, "500.00", "0.00")]),
       [["2028-10-01", "140.00"], ["2028-10-03", "25.00"]])],
     ["SELECT e.entry_date AS journal_entry_date, SUM(d.debit) AS total_debit FROM journal_entry_detail AS d JOIN "
      "journal_entry AS e ON e.id = d.entry_id WHERE e.entry_date >= DATE '2028-10-01' AND e.entry_date <= "
      "DATE '2028-10-04' GROUP BY e.entry_date ORDER BY journal_entry_date ASC;",
      "SELECT e.entry_date AS journal_entry_date, SUM(d.debit) AS total_debit FROM journal_entry_detail AS d JOIN "
      "journal_entry AS e ON e.id = d.entry_id WHERE e.entry_date >= DATE '2028-10-01' AND e.entry_date < "
      "DATE '2028-10-04' GROUP BY e.id, e.entry_date ORDER BY journal_entry_date ASC;"])

JE_NOV = [{"id": 1, "entry_date": "2028-11-01"}, {"id": 2, "entry_date": "2028-11-01"},
          {"id": 3, "entry_date": "2028-11-02"}, {"id": 4, "entry_date": "2028-11-03"}]
case("EV21-TMP-04", "TEMPORAL_DERIVADA",
     "Para el 1 y el 2 de noviembre de 2028, ¿cuánto se abonó y cuántos asientos hubo por fecha contable?",
     R("timeseries", "daily_credits_and_entries", ["total_credit", "journal_entry_count"], ["journal_entry_date"],
       ["journal_entry_date"], time=T("journal_entry_date", "2028-11-01", "2028-11-03", "day"),
       order_by=[{"direction": "asc", "field": "journal_entry_date"}], domain="accounting"),
     "Credits are journal_entry_detail.credit; a line takes the accounting date journal_entry.entry_date of its entry. "
     "An entry is one row of journal_entry, however many lines it has. Dates are listed from the earliest.",
     "SELECT e.entry_date AS journal_entry_date, SUM(d.credit) AS total_credit, COUNT(DISTINCT e.id) AS "
     "journal_entry_count FROM journal_entry_detail AS d JOIN journal_entry AS e ON e.id = d.entry_id WHERE "
     "e.entry_date >= DATE '2028-11-01' AND e.entry_date < DATE '2028-11-03' GROUP BY e.entry_date ORDER BY "
     "journal_entry_date ASC;",
     ["journal_entry_date", "total_credit", "journal_entry_count"],
     [(fx(journal_entry=JE_NOV, journal_entry_detail=[_jed(1, 1, 1, "0.00", "30.00"), _jed(2, 1, 2, "0.00", "20.00"),
                                                      _jed(3, 2, 1, "0.00", "10.00"), _jed(4, 3, 1, "5.00", "0.00"),
                                                      _jed(5, 4, 1, "0.00", "99.00")]),
       [["2028-11-01", "60.00", 2], ["2028-11-02", "0.00", 1]])],
     ["SELECT e.entry_date AS journal_entry_date, SUM(d.credit) AS total_credit, COUNT(d.id) AS journal_entry_count "
      "FROM journal_entry_detail AS d JOIN journal_entry AS e ON e.id = d.entry_id WHERE e.entry_date >= "
      "DATE '2028-11-01' AND e.entry_date < DATE '2028-11-03' GROUP BY e.entry_date ORDER BY journal_entry_date ASC;"])

case("EV21-TMP-05", "TEMPORAL_DERIVADA",
     "Del 30 de diciembre de 2028 al 1 de enero de 2029, ¿cuántos cobros hubo y cuánto sumaron por día?",
     R("timeseries", "daily_collections", ["sales_payment_count", "sales_payments_total"], ["payment_day"],
       ["payment_day"], time=T("sales_payment_date", "2028-12-30", "2029-01-02", "day"),
       order_by=[{"direction": "asc", "field": "payment_day"}], domain="sales"),
     "Each customer payment is one row of sales_payment and its amount is sales_payment.amount. " + DAY_EV +
     " Days are listed from the earliest.",
     "SELECT CAST(sp.paid_at AS DATE) AS payment_day, COUNT(sp.id) AS sales_payment_count, SUM(sp.amount) AS "
     "sales_payments_total FROM sales_payment AS sp WHERE sp.paid_at >= TIMESTAMP '2028-12-30 00:00:00' AND "
     "sp.paid_at < TIMESTAMP '2029-01-02 00:00:00' GROUP BY CAST(sp.paid_at AS DATE) ORDER BY payment_day ASC;",
     ["payment_day", "sales_payment_count", "sales_payments_total"],
     [(fx(sales_payment=[_spt(1, "100.00", "2028-12-30 10:00:00"), _spt(2, "40.00", "2028-12-31 23:59:59"),
                         _spt(3, "60.00", "2028-12-31 00:00:00"), _spt(4, "10.00", "2029-01-01 12:00:00"),
                         _spt(5, "77.00", "2029-01-02 00:00:00")]),
       [["2028-12-30", 1, "100.00"], ["2028-12-31", 2, "100.00"], ["2029-01-01", 1, "10.00"]])],
     ["SELECT CAST(sp.paid_at AS DATE) AS payment_day, COUNT(sp.id) AS sales_payment_count, SUM(sp.amount) AS "
      "sales_payments_total FROM sales_payment AS sp WHERE sp.paid_at >= TIMESTAMP '2028-12-30 00:00:00' AND "
      "sp.paid_at < TIMESTAMP '2029-01-02 00:00:00' GROUP BY CAST(sp.paid_at AS DATE) ORDER BY payment_day DESC;",
      "SELECT CAST(sp.paid_at AS DATE) AS payment_day, COUNT(sp.id) AS sales_payment_count, SUM(sp.amount) AS "
      "sales_payments_total FROM sales_payment AS sp WHERE sp.paid_at >= TIMESTAMP '2028-12-30 00:00:00' AND "
      "sp.paid_at < TIMESTAMP '2029-01-02 00:00:00' GROUP BY sp.paid_at ORDER BY payment_day ASC;"])

# =========================================================================== F4 EXISTS / NOT EXISTS con métricas
JE_E = [{"id": 1, "entry_date": "2028-05-04", "purchase_invoice_id": 1},
        {"id": 2, "entry_date": "2028-05-16", "purchase_invoice_id": 4},
        {"id": 5, "entry_date": "2028-06-15", "purchase_invoice_id": 1}]
PAY_ACC_EV = ("A supplier payment is a row of purchase_payment paid on purchase_payment.paid_at for the invoice "
              "purchase_payment.purchase_invoice_id, whose supplier is purchase_invoice.supplier_id. An invoice is "
              "accounted when at least one row of journal_entry carries its id in journal_entry.purchase_invoice_id; "
              "an invoice with several entries is still one accounted invoice.")
case("EV21-EXI-01", "EXISTS_METRICA",
     "Entre mayo y junio de 2028, ¿cuánto se pagó a cada proveedor por facturas que ya están contabilizadas?",
     R("aggregate", "supplier_payments_on_accounted_invoices", ["purchase_payments_total"], ["supplier"], ["supplier"],
       conditions=["has_accounting_entry"], time=MJ, domain="purchases"),
     PAY_ACC_EV + " Only payments of accounted invoices count; money paid is purchase_payment.amount.",
     f"SELECT s.id AS supplier_id, s.business_name, SUM(pp.amount) AS purchase_payments_total FROM purchase_payment AS "
     f"pp JOIN purchase_invoice AS pi ON pi.id = pp.purchase_invoice_id JOIN supplier AS s ON s.id = pi.supplier_id "
     f"WHERE {PP_MJ} AND EXISTS (SELECT 1 FROM journal_entry AS e WHERE e.purchase_invoice_id = pi.id) GROUP BY s.id, "
     f"s.business_name;",
     ["supplier_id", "business_name", "purchase_payments_total"],
     [(fx(journal_entry=JE_E, **PUR), [[1, "Alfa SAC", "70.00"], [2, "Beta EIRL", "15.00"]])],
     [f"SELECT s.id AS supplier_id, s.business_name, SUM(pp.amount) AS purchase_payments_total FROM purchase_payment AS "
      f"pp JOIN purchase_invoice AS pi ON pi.id = pp.purchase_invoice_id JOIN supplier AS s ON s.id = pi.supplier_id "
      f"JOIN journal_entry AS e ON e.purchase_invoice_id = pi.id WHERE {PP_MJ} GROUP BY s.id, s.business_name;",
      f"SELECT s.id AS supplier_id, s.business_name, SUM(pp.amount) AS purchase_payments_total FROM purchase_payment AS "
      f"pp JOIN purchase_invoice AS pi ON pi.id = pp.purchase_invoice_id JOIN supplier AS s ON s.id = pi.supplier_id "
      f"WHERE {PP_MJ} AND NOT EXISTS (SELECT 1 FROM journal_entry AS e WHERE e.purchase_invoice_id = pi.id) GROUP BY "
      f"s.id, s.business_name;"])

case("EV21-EXI-02", "EXISTS_METRICA",
     "Entre mayo y junio de 2028, ¿cuántos pagos se hicieron a cada proveedor por facturas aún sin contabilizar?",
     R("aggregate", "supplier_payments_on_unaccounted_invoices", ["purchase_payment_count"], ["supplier"],
       ["supplier"], conditions=["no_accounting_entry"], time=MJ, domain="purchases"),
     PAY_ACC_EV + " Only payments of invoices that are not accounted count; each payment is one row.",
     f"SELECT s.id AS supplier_id, s.business_name, COUNT(pp.id) AS purchase_payment_count FROM purchase_payment AS pp "
     f"JOIN purchase_invoice AS pi ON pi.id = pp.purchase_invoice_id JOIN supplier AS s ON s.id = pi.supplier_id WHERE "
     f"{PP_MJ} AND NOT EXISTS (SELECT 1 FROM journal_entry AS e WHERE e.purchase_invoice_id = pi.id) GROUP BY s.id, "
     f"s.business_name;",
     ["supplier_id", "business_name", "purchase_payment_count"],
     [(fx(journal_entry=JE_E, **PUR), [[1, "Alfa SAC", 1], [2, "Beta EIRL", 1]])],
     [f"SELECT s.id AS supplier_id, s.business_name, COUNT(pp.id) AS purchase_payment_count FROM purchase_payment AS pp "
      f"JOIN purchase_invoice AS pi ON pi.id = pp.purchase_invoice_id JOIN supplier AS s ON s.id = pi.supplier_id WHERE "
      f"{PP_MJ} AND EXISTS (SELECT 1 FROM journal_entry AS e WHERE e.purchase_invoice_id = pi.id) GROUP BY s.id, "
      f"s.business_name;",
      f"SELECT s.id AS supplier_id, s.business_name, COUNT(pp.id) AS purchase_payment_count FROM purchase_payment AS pp "
      f"JOIN purchase_invoice AS pi ON pi.id = pp.purchase_invoice_id JOIN supplier AS s ON s.id = pi.supplier_id LEFT "
      f"JOIN journal_entry AS e ON e.purchase_invoice_id = pi.id WHERE {PP_MJ} GROUP BY s.id, s.business_name;"])

SP_E = SP + [_sp(5, 2, "30.00", "2028-08-15 00:00:00", 1)]
JE_S3 = JE_S[:2] + [{"id": 14, "entry_date": "2028-08-04", "sales_invoice_id": 1}]
case("EV21-EXI-03", "EXISTS_METRICA",
     "En agosto de 2028, ¿cuántos pagos y cuánto dinero recibió cada cliente por facturas contabilizadas?",
     R("aggregate", "customer_payments_on_accounted_invoices", ["sales_payment_count", "sales_payments_total"],
       ["customer"], ["customer"], conditions=["has_accounting_entry"], time=AUG_SP, domain="sales"),
     "A customer payment is a row of sales_payment paid on sales_payment.paid_at for the invoice "
     "sales_payment.sales_invoice_id, whose customer is sales_invoice.customer_id; money received is "
     "sales_payment.amount. An invoice is accounted when at least one row of journal_entry carries its id in "
     "journal_entry.sales_invoice_id, however many entries it has. Only payments of accounted invoices count.",
     f"SELECT c.id AS customer_id, c.first_name, c.last_name, COUNT(sp.id) AS sales_payment_count, SUM(sp.amount) AS "
     f"sales_payments_total FROM sales_payment AS sp JOIN sales_invoice AS si ON si.id = sp.sales_invoice_id JOIN "
     f"customer AS c ON c.id = si.customer_id WHERE {SP_AUG} AND EXISTS (SELECT 1 FROM journal_entry AS e WHERE "
     f"e.sales_invoice_id = si.id) GROUP BY c.id, c.first_name, c.last_name;",
     ["customer_id", "first_name", "last_name", "sales_payment_count", "sales_payments_total"],
     [(fx(customer=CUS, sales_invoice=SI, sales_payment=SP_E, journal_entry=JE_S3),
       [[1, "Ana", "Rios", 2, "200.00"], [2, "Luis", "Vega", 1, "90.00"]])],
     [f"SELECT c.id AS customer_id, c.first_name, c.last_name, COUNT(sp.id) AS sales_payment_count, SUM(sp.amount) AS "
      f"sales_payments_total FROM sales_payment AS sp JOIN sales_invoice AS si ON si.id = sp.sales_invoice_id JOIN "
      f"customer AS c ON c.id = si.customer_id JOIN journal_entry AS e ON e.sales_invoice_id = si.id WHERE {SP_AUG} "
      f"GROUP BY c.id, c.first_name, c.last_name;",
      f"SELECT c.id AS customer_id, c.first_name, c.last_name, COUNT(sp.id) AS sales_payment_count, SUM(sp.amount) AS "
      f"sales_payments_total FROM sales_payment AS sp JOIN sales_invoice AS si ON si.id = sp.sales_invoice_id JOIN "
      f"customer AS c ON c.id = si.customer_id WHERE {SP_AUG} GROUP BY c.id, c.first_name, c.last_name;"])

SI_E4 = [_si(1, 1, "2028-08-02", "200.00", "FAC"), _si(2, 1, "2028-08-20", "100.00", "BOL"),
         _si(3, 2, "2028-07-30", "90.00", "FAC"), _si(5, 2, "2028-08-12", "40.00", "FAC"),
         _si(6, 1, "2028-08-25", "25.00", "BOL")]
case("EV21-EXI-04", "EXISTS_METRICA",
     "¿Cuánto suman, por tipo de comprobante, las facturas de agosto de 2028 que no tienen ningún pago registrado?",
     R("aggregate", "unpaid_sales_by_voucher_type", ["invoiced_sales_total"], ["voucher_type"], ["voucher_type"],
       conditions=["no_payment_rows"], time=AUG_SI, domain="sales"),
     "Sales invoices are rows of sales_invoice issued on sales_invoice.issued_at; their amount is "
     "sales_invoice.total_amount and their type is sales_invoice.voucher_type. An invoice is unpaid when no row of "
     "sales_payment carries its id in sales_payment.sales_invoice_id, whenever that payment happened.",
     f"SELECT si.voucher_type, SUM(si.total_amount) AS invoiced_sales_total FROM sales_invoice AS si WHERE {SI_AUG} AND "
     f"NOT EXISTS (SELECT 1 FROM sales_payment AS sp WHERE sp.sales_invoice_id = si.id) GROUP BY si.voucher_type;",
     ["voucher_type", "invoiced_sales_total"],
     [(fx(sales_invoice=SI_E4, sales_payment=[SP[0], SP[1], SP[2]]), [["FAC", "40.00"], ["BOL", "25.00"]])],
     [f"SELECT si.voucher_type, SUM(si.total_amount) AS invoiced_sales_total FROM sales_invoice AS si WHERE {SI_AUG} AND "
      f"NOT EXISTS (SELECT 1 FROM sales_payment AS sp WHERE sp.sales_invoice_id = si.id AND {SP_AUG}) GROUP BY "
      f"si.voucher_type;",
      f"SELECT si.voucher_type, SUM(si.total_amount) AS invoiced_sales_total FROM sales_invoice AS si WHERE {SI_AUG} AND "
      f"EXISTS (SELECT 1 FROM sales_payment AS sp WHERE sp.sales_invoice_id = si.id) GROUP BY si.voucher_type;"])

SP_E5 = [_sp(1, 1, "150.00", "2028-08-05 00:00:00", 1), _sp(2, 3, "90.00", "2028-08-01 00:00:00", 2),
         _sp(4, 1, "50.00", "2028-08-31 23:59:59", 2), _sp(5, 2, "30.00", "2028-08-15 00:00:00", 1)]
case("EV21-EXI-05", "EXISTS_METRICA",
     "En agosto de 2028, ¿cuánto se cobró por medio de pago considerando solo facturas contabilizadas?",
     R("aggregate", "collections_on_accounted_invoices_by_method", ["sales_payments_total"], ["payment_type"],
       ["payment_type"], conditions=["has_accounting_entry"], time=AUG_SP, domain="sales"),
     "A customer payment is a row of sales_payment paid on sales_payment.paid_at with method "
     "sales_payment.payment_type_id; money received is sales_payment.amount. A payment counts only when its invoice "
     "sales_payment.sales_invoice_id is accounted, that is, at least one row of journal_entry carries that id in "
     "journal_entry.sales_invoice_id, however many entries it has.",
     f"SELECT pt.id AS payment_type_id, pt.name, SUM(sp.amount) AS sales_payments_total FROM sales_payment AS sp JOIN "
     f"payment_type AS pt ON pt.id = sp.payment_type_id WHERE {SP_AUG} AND EXISTS (SELECT 1 FROM journal_entry AS e "
     f"WHERE e.sales_invoice_id = sp.sales_invoice_id) GROUP BY pt.id, pt.name;",
     ["payment_type_id", "name", "sales_payments_total"],
     [(fx(payment_type=PT, sales_payment=SP_E5, journal_entry=JE_S3), [[1, "Efectivo", "150.00"],
                                                                       [2, "Tarjeta", "140.00"]])],
     [f"SELECT pt.id AS payment_type_id, pt.name, SUM(sp.amount) AS sales_payments_total FROM sales_payment AS sp JOIN "
      f"payment_type AS pt ON pt.id = sp.payment_type_id WHERE {SP_AUG} GROUP BY pt.id, pt.name;",
      f"SELECT pt.id AS payment_type_id, pt.name, SUM(sp.amount) AS sales_payments_total FROM sales_payment AS sp JOIN "
      f"payment_type AS pt ON pt.id = sp.payment_type_id JOIN journal_entry AS e ON e.sales_invoice_id = "
      f"sp.sales_invoice_id WHERE {SP_AUG} GROUP BY pt.id, pt.name;"])

# =========================================================================== F5 CTE escalares con COALESCE
ZERO_EV = "A total with no rows in the period is 0. Each figure uses its own date column within the period."


def _pi_s(i, at, tot):
    return {"id": i, "issued_at": at, "total_amount": tot}


case("EV21-ESC-01", "CTE_ESCALAR_COALESCE",
     "En febrero de 2028, ¿cuánto se pagó a proveedores y cuánto se facturó en ventas?",
     R("aggregate", "supplier_payments_vs_sales_billing", ["purchase_payments_total", "invoiced_sales_total"], [],
       time=T("date", "2028-02-01", "2028-03-01"), domain="cross_domain"),
     "Money paid to suppliers is purchase_payment.amount, dated by purchase_payment.paid_at. Invoiced sales are "
     "sales_invoice.total_amount, dated by sales_invoice.issued_at. " + ZERO_EV,
     "WITH paid AS (SELECT COALESCE(SUM(pp.amount), 0) AS purchase_payments_total FROM purchase_payment AS pp WHERE "
     "pp.paid_at >= TIMESTAMP '2028-02-01 00:00:00' AND pp.paid_at < TIMESTAMP '2028-03-01 00:00:00'), billed AS "
     "(SELECT COALESCE(SUM(si.total_amount), 0) AS invoiced_sales_total FROM sales_invoice AS si WHERE si.issued_at >= "
     "DATE '2028-02-01' AND si.issued_at < DATE '2028-03-01') SELECT paid.purchase_payments_total, "
     "billed.invoiced_sales_total FROM paid CROSS JOIN billed;",
     ["purchase_payments_total", "invoiced_sales_total"],
     [(fx(purchase_payment=[{"id": 1, "amount": "40.00", "paid_at": "2028-01-31 23:59:59"},
                            {"id": 2, "amount": "25.00", "paid_at": "2028-03-01 00:00:00"}],
          sales_invoice=[_pi_s(1, "2028-02-01", "120.00"), _pi_s(2, "2028-02-29", "80.00"),
                         _pi_s(3, "2028-03-01", "500.00")]), [["0.00", "200.00"]]),
      (fx(purchase_payment=[{"id": 1, "amount": "33.50", "paid_at": "2028-02-14 12:00:00"}], sales_invoice=[]),
       [["33.50", "0.00"]])],
     ["WITH paid AS (SELECT SUM(pp.amount) AS purchase_payments_total FROM purchase_payment AS pp WHERE pp.paid_at >= "
      "TIMESTAMP '2028-02-01 00:00:00' AND pp.paid_at < TIMESTAMP '2028-03-01 00:00:00'), billed AS (SELECT "
      "SUM(si.total_amount) AS invoiced_sales_total FROM sales_invoice AS si WHERE si.issued_at >= DATE '2028-02-01' AND "
      "si.issued_at < DATE '2028-03-01') SELECT paid.purchase_payments_total, billed.invoiced_sales_total FROM paid "
      "CROSS JOIN billed;",
      "WITH paid AS (SELECT COALESCE(SUM(pp.amount), 0) AS purchase_payments_total FROM purchase_payment AS pp WHERE "
      "pp.paid_at >= TIMESTAMP '2028-02-01 00:00:00' AND pp.paid_at < TIMESTAMP '2028-03-01 00:00:00'), billed AS "
      "(SELECT COALESCE(SUM(si.total_amount), 0) AS invoiced_sales_total FROM sales_invoice AS si WHERE si.issued_at >= "
      "DATE '2028-02-01' AND si.issued_at < DATE '2028-03-01') SELECT billed.invoiced_sales_total AS "
      "purchase_payments_total, paid.purchase_payments_total AS invoiced_sales_total FROM paid CROSS JOIN billed;"])

case("EV21-ESC-02", "CTE_ESCALAR_COALESCE",
     "En junio de 2028, ¿cuánto se cobró a clientes y cuánto facturaron los proveedores?",
     R("aggregate", "collections_vs_purchase_billing", ["sales_payments_total", "purchase_invoiced_total"], [],
       time=T("date", "2028-06-01", "2028-07-01"), domain="cross_domain"),
     "Money received from customers is sales_payment.amount, dated by sales_payment.paid_at. Invoiced purchases are "
     "purchase_invoice.total_amount, dated by purchase_invoice.issued_at. " + ZERO_EV,
     "WITH got AS (SELECT COALESCE(SUM(sp.amount), 0) AS sales_payments_total FROM sales_payment AS sp WHERE sp.paid_at "
     ">= TIMESTAMP '2028-06-01 00:00:00' AND sp.paid_at < TIMESTAMP '2028-07-01 00:00:00'), bought AS (SELECT "
     "COALESCE(SUM(pi.total_amount), 0) AS purchase_invoiced_total FROM purchase_invoice AS pi WHERE pi.issued_at >= "
     "DATE '2028-06-01' AND pi.issued_at < DATE '2028-07-01') SELECT got.sales_payments_total, "
     "bought.purchase_invoiced_total FROM got CROSS JOIN bought;",
     ["sales_payments_total", "purchase_invoiced_total"],
     [(fx(sales_payment=[_spt(1, "75.00", "2028-06-10 00:00:00"), _spt(2, "25.00", "2028-06-30 23:00:00"),
                         _spt(3, "100.00", "2028-07-01 00:00:00")],
          purchase_invoice=[_pi_s(1, "2028-05-31", "300.00")]), [["100.00", "0.00"]]),
      (fx(sales_payment=[], purchase_invoice=[_pi_s(1, "2028-06-15", "210.00")]), [["0.00", "210.00"]])],
     ["WITH got AS (SELECT SUM(sp.amount) AS sales_payments_total FROM sales_payment AS sp WHERE sp.paid_at >= "
      "TIMESTAMP '2028-06-01 00:00:00' AND sp.paid_at < TIMESTAMP '2028-07-01 00:00:00'), bought AS (SELECT "
      "SUM(pi.total_amount) AS purchase_invoiced_total FROM purchase_invoice AS pi WHERE pi.issued_at >= "
      "DATE '2028-06-01' AND pi.issued_at < DATE '2028-07-01') SELECT got.sales_payments_total, "
      "bought.purchase_invoiced_total FROM got CROSS JOIN bought;",
      "WITH got AS (SELECT COALESCE(SUM(sp.amount), 0) AS sales_payments_total FROM sales_payment AS sp WHERE "
      "sp.paid_at >= TIMESTAMP '2028-06-01 00:00:00' AND sp.paid_at < TIMESTAMP '2028-07-01 00:00:00'), bought AS "
      "(SELECT COALESCE(SUM(pi.total_amount), 0) AS purchase_invoiced_total FROM purchase_invoice AS pi WHERE "
      "pi.issued_at >= DATE '2028-05-01' AND pi.issued_at < DATE '2028-07-01') SELECT got.sales_payments_total, "
      "bought.purchase_invoiced_total FROM got CROSS JOIN bought;"])

case("EV21-ESC-03", "CTE_ESCALAR_COALESCE",
     "Del 1 al 7 de septiembre de 2028, ¿cuántas unidades de platos se pidieron y cuánto se cobró?",
     R("aggregate", "units_vs_collections", ["dish_units_sold", "sales_payments_total"], [],
       time=T("date", "2028-09-01", "2028-09-08"), domain="sales"),
     "Units ordered are order_item.quantity; a line takes sales_order.ordered_at of its order. Money received is "
     "sales_payment.amount, dated by sales_payment.paid_at. " + ZERO_EV,
     "WITH units AS (SELECT COALESCE(SUM(oi.quantity), 0) AS dish_units_sold FROM order_item AS oi JOIN sales_order AS "
     "so ON so.id = oi.order_id WHERE so.ordered_at >= TIMESTAMP '2028-09-01 00:00:00' AND so.ordered_at < TIMESTAMP "
     "'2028-09-08 00:00:00'), cash AS (SELECT COALESCE(SUM(sp.amount), 0) AS sales_payments_total FROM sales_payment AS "
     "sp WHERE sp.paid_at >= TIMESTAMP '2028-09-01 00:00:00' AND sp.paid_at < TIMESTAMP '2028-09-08 00:00:00') SELECT "
     "units.dish_units_sold, cash.sales_payments_total FROM units CROSS JOIN cash;",
     ["dish_units_sold", "sales_payments_total"],
     [(fx(sales_order=[{"id": 1, "ordered_at": "2028-09-02 10:00:00"}, {"id": 2, "ordered_at": "2028-09-08 00:00:00"}],
          order_item=[{"id": 1, "order_id": 1, "quantity": 3, "subtotal": "30.00"},
                      {"id": 2, "order_id": 1, "quantity": 2, "subtotal": "20.00"},
                      {"id": 3, "order_id": 2, "quantity": 9, "subtotal": "90.00"}],
          sales_payment=[_spt(1, "50.00", "2028-09-08 00:00:00")]), [[5, "0.00"]]),
      (fx(sales_order=[], order_item=[], sales_payment=[_spt(1, "12.50", "2028-09-03 00:00:00")]), [[0, "12.50"]])],
     ["WITH units AS (SELECT SUM(oi.quantity) AS dish_units_sold FROM order_item AS oi JOIN sales_order AS so ON so.id = "
      "oi.order_id WHERE so.ordered_at >= TIMESTAMP '2028-09-01 00:00:00' AND so.ordered_at < TIMESTAMP "
      "'2028-09-08 00:00:00'), cash AS (SELECT SUM(sp.amount) AS sales_payments_total FROM sales_payment AS sp WHERE "
      "sp.paid_at >= TIMESTAMP '2028-09-01 00:00:00' AND sp.paid_at < TIMESTAMP '2028-09-08 00:00:00') SELECT "
      "units.dish_units_sold, cash.sales_payments_total FROM units CROSS JOIN cash;",
      "WITH units AS (SELECT COUNT(oi.id) AS dish_units_sold FROM order_item AS oi JOIN sales_order AS so ON so.id = "
      "oi.order_id WHERE so.ordered_at >= TIMESTAMP '2028-09-01 00:00:00' AND so.ordered_at < TIMESTAMP "
      "'2028-09-08 00:00:00'), cash AS (SELECT COALESCE(SUM(sp.amount), 0) AS sales_payments_total FROM sales_payment "
      "AS sp WHERE sp.paid_at >= TIMESTAMP '2028-09-01 00:00:00' AND sp.paid_at < TIMESTAMP '2028-09-08 00:00:00') "
      "SELECT units.dish_units_sold, cash.sales_payments_total FROM units CROSS JOIN cash;"])

case("EV21-ESC-04", "CTE_ESCALAR_COALESCE",
     "En abril de 2028, ¿cuánto se pagó a proveedores, cuánto se cobró a clientes y cuánto se facturó en ventas?",
     R("aggregate", "cash_and_billing_overview",
       ["purchase_payments_total", "sales_payments_total", "invoiced_sales_total"], [],
       time=T("date", "2028-04-01", "2028-05-01"), domain="cross_domain"),
     "Money paid to suppliers is purchase_payment.amount, dated by purchase_payment.paid_at. Money received from "
     "customers is sales_payment.amount, dated by sales_payment.paid_at. Invoiced sales are sales_invoice.total_amount, "
     "dated by sales_invoice.issued_at. " + ZERO_EV,
     "WITH a AS (SELECT COALESCE(SUM(pp.amount), 0) AS purchase_payments_total FROM purchase_payment AS pp WHERE "
     "pp.paid_at >= TIMESTAMP '2028-04-01 00:00:00' AND pp.paid_at < TIMESTAMP '2028-05-01 00:00:00'), b AS (SELECT "
     "COALESCE(SUM(sp.amount), 0) AS sales_payments_total FROM sales_payment AS sp WHERE sp.paid_at >= TIMESTAMP "
     "'2028-04-01 00:00:00' AND sp.paid_at < TIMESTAMP '2028-05-01 00:00:00'), c AS (SELECT COALESCE(SUM(si.total_amount), "
     "0) AS invoiced_sales_total FROM sales_invoice AS si WHERE si.issued_at >= DATE '2028-04-01' AND si.issued_at < "
     "DATE '2028-05-01') SELECT a.purchase_payments_total, b.sales_payments_total, c.invoiced_sales_total FROM a CROSS "
     "JOIN b CROSS JOIN c;",
     ["purchase_payments_total", "sales_payments_total", "invoiced_sales_total"],
     [(fx(purchase_payment=[{"id": 1, "amount": "10.00", "paid_at": "2028-04-02 00:00:00"}],
          sales_payment=[{**_spt(1, "15.00", "2028-03-31 23:59:59"), "sales_invoice_id": 1}],
          sales_invoice=[_pi_s(1, "2028-04-30", "90.00")]), [["10.00", "0.00", "90.00"]]),
      (fx(purchase_payment=[], sales_payment=[], sales_invoice=[]), [["0.00", "0.00", "0.00"]])],
     ["WITH a AS (SELECT SUM(pp.amount) AS purchase_payments_total FROM purchase_payment AS pp WHERE pp.paid_at >= "
      "TIMESTAMP '2028-04-01 00:00:00' AND pp.paid_at < TIMESTAMP '2028-05-01 00:00:00'), b AS (SELECT SUM(sp.amount) "
      "AS sales_payments_total FROM sales_payment AS sp WHERE sp.paid_at >= TIMESTAMP '2028-04-01 00:00:00' AND "
      "sp.paid_at < TIMESTAMP '2028-05-01 00:00:00'), c AS (SELECT SUM(si.total_amount) AS invoiced_sales_total FROM "
      "sales_invoice AS si WHERE si.issued_at >= DATE '2028-04-01' AND si.issued_at < DATE '2028-05-01') SELECT "
      "a.purchase_payments_total, b.sales_payments_total, c.invoiced_sales_total FROM a CROSS JOIN b CROSS JOIN c;",
      "SELECT COALESCE(SUM(pp.amount), 0) AS purchase_payments_total, COALESCE(SUM(sp.amount), 0) AS "
      "sales_payments_total, COALESCE(SUM(si.total_amount), 0) AS invoiced_sales_total FROM purchase_payment AS pp "
      "CROSS JOIN sales_payment AS sp CROSS JOIN sales_invoice AS si WHERE pp.paid_at >= TIMESTAMP '2028-04-01 00:00:00' "
      "AND pp.paid_at < TIMESTAMP '2028-05-01 00:00:00' AND sp.paid_at >= TIMESTAMP '2028-04-01 00:00:00' AND "
      "sp.paid_at < TIMESTAMP '2028-05-01 00:00:00' AND si.issued_at >= DATE '2028-04-01' AND si.issued_at < "
      "DATE '2028-05-01';"])

case("EV21-ESC-05", "CTE_ESCALAR_COALESCE",
     "En octubre de 2028, ¿cuánto se abonó en contabilidad y cuánto se vendió en platos?",
     R("aggregate", "credits_vs_dish_sales", ["total_credit", "dish_sales_amount"], [],
       time=T("date", "2028-10-01", "2028-11-01"), domain="cross_domain"),
     "Credits are journal_entry_detail.credit; a line takes journal_entry.entry_date of its entry. The amount of an "
     "ordered line is order_item.subtotal; the line takes sales_order.ordered_at of its order. " + ZERO_EV,
     "WITH cr AS (SELECT COALESCE(SUM(d.credit), 0) AS total_credit FROM journal_entry_detail AS d JOIN journal_entry AS "
     "e ON e.id = d.entry_id WHERE e.entry_date >= DATE '2028-10-01' AND e.entry_date < DATE '2028-11-01'), ds AS "
     "(SELECT COALESCE(SUM(oi.subtotal), 0) AS dish_sales_amount FROM order_item AS oi JOIN sales_order AS so ON so.id "
     "= oi.order_id WHERE so.ordered_at >= TIMESTAMP '2028-10-01 00:00:00' AND so.ordered_at < TIMESTAMP "
     "'2028-11-01 00:00:00') SELECT cr.total_credit, ds.dish_sales_amount FROM cr CROSS JOIN ds;",
     ["total_credit", "dish_sales_amount"],
     [(fx(journal_entry=[{"id": 1, "entry_date": "2028-10-05"}, {"id": 2, "entry_date": "2028-11-01"}],
          journal_entry_detail=[_jed(1, 1, 1, "0.00", "70.00"), _jed(2, 1, 2, "70.00", "0.00"),
                                _jed(3, 2, 1, "0.00", "5.00")], sales_order=[], order_item=[]), [["70.00", "0.00"]]),
      (fx(journal_entry=[], journal_entry_detail=[], sales_order=[{"id": 1, "ordered_at": "2028-10-31 23:59:59"}],
          order_item=[{"id": 1, "order_id": 1, "quantity": 1, "subtotal": "45.00"}]), [["0.00", "45.00"]])],
     ["WITH cr AS (SELECT SUM(d.credit) AS total_credit FROM journal_entry_detail AS d JOIN journal_entry AS e ON e.id "
      "= d.entry_id WHERE e.entry_date >= DATE '2028-10-01' AND e.entry_date < DATE '2028-11-01'), ds AS (SELECT "
      "SUM(oi.subtotal) AS dish_sales_amount FROM order_item AS oi JOIN sales_order AS so ON so.id = oi.order_id WHERE "
      "so.ordered_at >= TIMESTAMP '2028-10-01 00:00:00' AND so.ordered_at < TIMESTAMP '2028-11-01 00:00:00') SELECT "
      "cr.total_credit, ds.dish_sales_amount FROM cr CROSS JOIN ds;",
      "WITH cr AS (SELECT COALESCE(SUM(d.credit), 0) AS total_credit FROM journal_entry_detail AS d JOIN journal_entry "
      "AS e ON e.id = d.entry_id WHERE e.entry_date >= DATE '2028-10-01' AND e.entry_date <= DATE '2028-11-01'), ds AS "
      "(SELECT COALESCE(SUM(oi.subtotal), 0) AS dish_sales_amount FROM order_item AS oi JOIN sales_order AS so ON so.id "
      "= oi.order_id WHERE so.ordered_at >= TIMESTAMP '2028-10-01 00:00:00' AND so.ordered_at < TIMESTAMP "
      "'2028-11-01 00:00:00') SELECT cr.total_credit, ds.dish_sales_amount FROM cr CROSS JOIN ds;"])

# =========================================================================== F6 proyecciones con métricas ordenadas
DISH = [{"id": 1, "name": "Ceviche"}, {"id": 2, "name": "Lomo"}, {"id": 3, "name": "Arroz"}]
SO_P = [{"id": 1, "ordered_at": "2028-09-03 12:00:00"}, {"id": 2, "ordered_at": "2028-09-20 13:00:00"},
        {"id": 3, "ordered_at": "2028-10-01 00:00:00"}]
OI_P = [{"id": 1, "order_id": 1, "dish_id": 1, "quantity": 2, "subtotal": "50.00"},
        {"id": 2, "order_id": 1, "dish_id": 2, "quantity": 1, "subtotal": "35.00"},
        {"id": 3, "order_id": 2, "dish_id": 1, "quantity": 1, "subtotal": "25.00"},
        {"id": 4, "order_id": 3, "dish_id": 2, "quantity": 5, "subtotal": "175.00"}]
SO_SEP = "so.ordered_at >= TIMESTAMP '2028-09-01 00:00:00' AND so.ordered_at < TIMESTAMP '2028-10-01 00:00:00'"
case("EV21-PRO-01", "PROYECCION_ORDENADA",
     "En septiembre de 2028, por plato: importe vendido, unidades y número de líneas de pedido.",
     R("aggregate", "dish_sales_profile", ["dish_sales_amount", "dish_units_sold", "item_line_count"], ["dish"],
       ["dish"], time=T("sales_order_date", "2028-09-01", "2028-10-01"), domain="sales"),
     "An ordered line is a row of order_item for the dish order_item.dish_id; its amount is order_item.subtotal and "
     "its units order_item.quantity, and it takes sales_order.ordered_at of its order.",
     f"SELECT d.id AS dish_id, d.name, SUM(oi.subtotal) AS dish_sales_amount, SUM(oi.quantity) AS dish_units_sold, "
     f"COUNT(oi.id) AS item_line_count FROM order_item AS oi JOIN sales_order AS so ON so.id = oi.order_id JOIN dish AS "
     f"d ON d.id = oi.dish_id WHERE {SO_SEP} GROUP BY d.id, d.name;",
     ["dish_id", "name", "dish_sales_amount", "dish_units_sold", "item_line_count"],
     [(fx(dish=DISH, sales_order=SO_P, order_item=OI_P), [[1, "Ceviche", "75.00", 3, 2], [2, "Lomo", "35.00", 1, 1]])],
     [f"SELECT d.id AS dish_id, d.name, SUM(oi.quantity) AS dish_units_sold, SUM(oi.subtotal) AS dish_sales_amount, "
      f"COUNT(oi.id) AS item_line_count FROM order_item AS oi JOIN sales_order AS so ON so.id = oi.order_id JOIN dish AS "
      f"d ON d.id = oi.dish_id WHERE {SO_SEP} GROUP BY d.id, d.name;"])

case("EV21-PRO-02", "PROYECCION_ORDENADA",
     "Entre mayo y junio de 2028, por proveedor: total pagado y número de pagos.",
     R("aggregate", "supplier_payment_profile", ["purchase_payments_total", "purchase_payment_count"], ["supplier"],
       ["supplier"], time=MJ, domain="purchases"),
     "A supplier payment is a row of purchase_payment paid on purchase_payment.paid_at; its amount is "
     "purchase_payment.amount and it belongs to the supplier of the invoice it pays (purchase_invoice.supplier_id).",
     f"SELECT s.id AS supplier_id, s.business_name, SUM(pp.amount) AS purchase_payments_total, COUNT(pp.id) AS "
     f"purchase_payment_count FROM purchase_payment AS pp JOIN purchase_invoice AS pi ON pi.id = pp.purchase_invoice_id "
     f"JOIN supplier AS s ON s.id = pi.supplier_id WHERE {PP_MJ} GROUP BY s.id, s.business_name;",
     ["supplier_id", "business_name", "purchase_payments_total", "purchase_payment_count"],
     [(fx(**PUR), [[1, "Alfa SAC", "120.00", 3], [2, "Beta EIRL", "95.00", 2]])],
     [f"SELECT s.id AS supplier_id, s.business_name, COUNT(pp.id) AS purchase_payment_count, SUM(pp.amount) AS "
      f"purchase_payments_total FROM purchase_payment AS pp JOIN purchase_invoice AS pi ON pi.id = pp.purchase_invoice_id "
      f"JOIN supplier AS s ON s.id = pi.supplier_id WHERE {PP_MJ} GROUP BY s.id, s.business_name;",
      f"SELECT s.id AS supplier_id, s.business_name, SUM(pp.amount) AS purchase_payments_total, COUNT(pp.id) AS "
      f"purchase_payment_count FROM purchase_payment AS pp JOIN purchase_invoice AS pi ON pi.id = pp.purchase_invoice_id "
      f"JOIN supplier AS s ON s.id = pi.supplier_id WHERE {PI_MJ} GROUP BY s.id, s.business_name;"])

case("EV21-PRO-03", "PROYECCION_ORDENADA",
     "En el primer trimestre de 2028, por cuenta contable: abonos, cargos y número de asientos.",
     R("aggregate", "account_activity_profile", ["total_credit", "total_debit", "journal_entry_count"],
       ["accounting_account"], ["accounting_account"], time=Q1, domain="accounting"),
     "Debits are journal_entry_detail.debit and credits journal_entry_detail.credit of the account "
     "journal_entry_detail.account_id; a line takes journal_entry.entry_date of its entry, and an entry with several "
     "lines on the same account counts once.",
     f"SELECT a.id AS account_id, a.code, a.name, SUM(d.credit) AS total_credit, SUM(d.debit) AS total_debit, "
     f"COUNT(DISTINCT e.id) AS journal_entry_count {FROM_HIER} WHERE {JE_Q1} GROUP BY a.id, a.code, a.name;",
     ["account_id", "code", "name", "total_credit", "total_debit", "journal_entry_count"],
     [(fx(**HIER), [[2, "601", "Mercaderias", "0.00", "130.00", 2], [3, "602", "Insumos", "0.00", "50.00", 1],
                    [5, "701", "Ventas platos", "200.00", "0.00", 1], [6, "10", "Caja", "180.00", "200.00", 3]])],
     [f"SELECT a.id AS account_id, a.code, a.name, SUM(d.debit) AS total_debit, SUM(d.credit) AS total_credit, "
      f"COUNT(DISTINCT e.id) AS journal_entry_count {FROM_HIER} WHERE {JE_Q1} GROUP BY a.id, a.code, a.name;"])

SI_P4 = [_si(1, 1, "2028-08-02", "200.00", "FAC"), _si(2, 1, "2028-08-20", "100.00", "BOL"),
         _si(3, 2, "2028-07-30", "90.00", "FAC"), _si(4, 2, "2028-09-01", "60.00", "FAC"),
         _si(5, 2, "2028-08-25", "45.50", "FAC")]
case("EV21-PRO-04", "PROYECCION_ORDENADA",
     "En agosto de 2028, por cliente y tipo de comprobante: importe facturado y número de facturas.",
     R("aggregate", "customer_billing_profile", ["invoiced_sales_total", "sales_invoice_count"],
       ["customer", "voucher_type"], ["customer", "voucher_type"], time=AUG_SI, domain="sales"),
     "A sales invoice is a row of sales_invoice issued on sales_invoice.issued_at for the customer "
     "sales_invoice.customer_id; its amount is sales_invoice.total_amount and its type sales_invoice.voucher_type.",
     f"SELECT c.id AS customer_id, c.first_name, c.last_name, si.voucher_type, SUM(si.total_amount) AS "
     f"invoiced_sales_total, COUNT(si.id) AS sales_invoice_count FROM sales_invoice AS si JOIN customer AS c ON c.id = "
     f"si.customer_id WHERE {SI_AUG} GROUP BY c.id, c.first_name, c.last_name, si.voucher_type;",
     ["customer_id", "first_name", "last_name", "voucher_type", "invoiced_sales_total", "sales_invoice_count"],
     [(fx(customer=CUS, sales_invoice=SI_P4), [[1, "Ana", "Rios", "FAC", "200.00", 1],
                                              [1, "Ana", "Rios", "BOL", "100.00", 1],
                                              [2, "Luis", "Vega", "FAC", "45.50", 1]])],
     [f"SELECT c.id AS customer_id, c.first_name, c.last_name, si.voucher_type, COUNT(si.id) AS sales_invoice_count, "
      f"SUM(si.total_amount) AS invoiced_sales_total FROM sales_invoice AS si JOIN customer AS c ON c.id = "
      f"si.customer_id WHERE {SI_AUG} GROUP BY c.id, c.first_name, c.last_name, si.voucher_type;",
      f"SELECT c.id AS customer_id, c.first_name, c.last_name, SUM(si.total_amount) AS invoiced_sales_total, "
      f"COUNT(si.id) AS sales_invoice_count FROM sales_invoice AS si JOIN customer AS c ON c.id = si.customer_id WHERE "
      f"{SI_AUG} GROUP BY c.id, c.first_name, c.last_name;"])

PT_P = [{"id": 1, "name": "Efectivo"}, {"id": 2, "name": "Transferencia"}]
case("EV21-PRO-05", "PROYECCION_ORDENADA",
     "Entre mayo y junio de 2028, por medio de pago y proveedor: número de pagos y total pagado.",
     R("aggregate", "supplier_payment_methods", ["purchase_payment_count", "purchase_payments_total"],
       ["payment_type", "supplier"], ["payment_type", "supplier"], time=MJ, domain="purchases"),
     "A supplier payment is a row of purchase_payment paid on purchase_payment.paid_at with method "
     "purchase_payment.payment_type_id; its amount is purchase_payment.amount, and it belongs to the supplier of the "
     "invoice it pays (purchase_invoice.supplier_id).",
     f"SELECT pt.id AS payment_type_id, pt.name, s.id AS supplier_id, s.business_name, COUNT(pp.id) AS "
     f"purchase_payment_count, SUM(pp.amount) AS purchase_payments_total FROM purchase_payment AS pp JOIN payment_type "
     f"AS pt ON pt.id = pp.payment_type_id JOIN purchase_invoice AS pi ON pi.id = pp.purchase_invoice_id JOIN supplier "
     f"AS s ON s.id = pi.supplier_id WHERE {PP_MJ} GROUP BY pt.id, pt.name, s.id, s.business_name;",
     ["payment_type_id", "name", "supplier_id", "business_name", "purchase_payment_count", "purchase_payments_total"],
     [(fx(payment_type=PT_P, **PUR), [[1, "Efectivo", 1, "Alfa SAC", 2, "70.00"], [1, "Efectivo", 2, "Beta EIRL", 1, "15.00"],
                                      [2, "Transferencia", 1, "Alfa SAC", 1, "50.00"],
                                      [2, "Transferencia", 2, "Beta EIRL", 1, "80.00"]])],
     [f"SELECT pt.id AS payment_type_id, pt.name, s.id AS supplier_id, s.business_name, SUM(pp.amount) AS "
      f"purchase_payments_total, COUNT(pp.id) AS purchase_payment_count FROM purchase_payment AS pp JOIN payment_type "
      f"AS pt ON pt.id = pp.payment_type_id JOIN purchase_invoice AS pi ON pi.id = pp.purchase_invoice_id JOIN supplier "
      f"AS s ON s.id = pi.supplier_id WHERE {PP_MJ} GROUP BY pt.id, pt.name, s.id, s.business_name;",
      f"SELECT pt.id AS payment_type_id, pt.name, s.id AS supplier_id, s.business_name, COUNT(pp.id) AS "
      f"purchase_payment_count, SUM(pp.amount) AS purchase_payments_total FROM purchase_payment AS pp JOIN payment_type "
      f"AS pt ON pt.id = pp.payment_type_id JOIN purchase_invoice AS pi ON pi.id = pp.purchase_invoice_id JOIN supplier "
      f"AS s ON s.id = pi.supplier_id WHERE pp.paid_at >= TIMESTAMP '2028-05-01 00:00:00' AND pp.paid_at <= TIMESTAMP "
      f"'2028-07-01 00:00:00' GROUP BY pt.id, pt.name, s.id, s.business_name;"])


# =========================================================================== congelación
def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def train_v20x_keys():
    """Firmas del TRAIN v2.0x completo (400 v1.7 + 235 estructurales)."""
    from data.audit_contract_sql_consistency import parse_prompt
    from data.leakage_audit_v20 import keys
    rows = [json.loads(l) for l in TRAIN_V20X.read_text(encoding="utf-8").splitlines() if l.strip()]
    return [keys(parse_prompt(r["messages"][0]["content"])[0], r["messages"][1]["content"]) for r in rows]


def step_freeze():
    import psycopg
    from benchmarks.dev_v2_pilot.review_import import same_result
    from benchmarks.dev_v2_pilot.run_pilot import mschema, union_schema
    from data.leakage_audit_v20 import collect, keys
    from data.struct_v20_exploratory import tables_of
    from evaluation import evaluate_dev_v2 as ev
    from evaluation.contract_parity import render
    from evaluation.generate_dev_v2 import training_template
    from evaluation.pg_equivalence.runner import assert_local_dsn
    from evaluation.pg_equivalence.schema import parse_mschema
    dsn = os.environ.get("XIYAN_LOCAL_PG_DSN", "")
    assert_local_dsn(dsn)
    if any(p.exists() for p in (RECORDS, FIXTURES, MANIFEST)):
        raise SystemExit("El conjunto ya está congelado; no se sobrescribe")
    tables, fks = union_schema()
    tmpl = training_template()
    sets, _ = collect()
    dev = {lvl: {k[lvl] for _, k in sets["P"]} for lvl in ("sql_exacto", "sql_normalizado", "esqueleto",
                                                             "firma_solicitud", "firma_plantilla")}
    trk = train_v20x_keys()
    tr = {lvl: {k[lvl] for k in trk} for lvl in ("sql_exacto", "sql_normalizado", "esqueleto", "firma_plantilla")}
    problems, records, fixtures, report = {}, [], {}, {}
    ids = [c["id"] for c in CASES]
    if len(ids) != 30 or len(set(ids)) != 30:
        raise SystemExit("Se esperan 30 casos con ids únicos")
    with ev.IsolatedExecutor(dsn) as ex:
        for c in CASES:
            why = []
            for s in [c["sql"]] + c["errores"]:
                if ev.validate_sql(s)[1]:
                    why.append(f"SQL inválido: {ev.validate_sql(s)[2]}")
            names = [t for t in tables_of(c["sql"]) if t in tables]
            schema_text = mschema(tables, fks, names)
            prompt = render(tmpl, c["request"], schema_text, c["evidence"])
            k = keys(c["request"], c["sql"])
            hit_dev = [l for l in dev if k[l] in dev[l]]
            hit_tr = [l for l in ("sql_exacto", "sql_normalizado", "esqueleto") if k[l] in tr[l]]
            if hit_dev:
                why.append(f"coincide con el DEV ({hit_dev})")
            if hit_tr:
                why.append(f"coincide con el TRAIN v2.0x ({hit_tr})")
            tabs, tfks = parse_mschema(schema_text)
            ex.setup(tabs, tfks)
            rows_any, killed = False, set()
            scen = []
            for k_i, (fixture, expected) in enumerate(c["escenarios"]):
                if set(fixture) - set(tabs):
                    why.append(f"escenario {k_i}: tablas fuera del esquema {sorted(set(fixture) - set(tabs))}")
                    continue
                try:
                    ex.load(ev._fixture_data(tabs, tfks, fixture))
                except (ValueError, psycopg.Error) as e:
                    why.append(f"escenario {k_i}: fixture inválido: {e}")
                    continue
                try:
                    g = ex.query(c["sql"])
                except (psycopg.Error, RuntimeError) as e:
                    why.append(f"escenario {k_i}: el Gold falla: {e}")
                    continue
                ordered = bool(c["request"].get("order_by"))
                if list(g[0]) != c["salida"]:
                    why.append(f"escenario {k_i}: columnas {g[0]} ≠ salida declarada")
                if not same_result(g[0], g[1], c["salida"], expected, ordered):
                    why.append(f"escenario {k_i}: Gold ≠ esperado calculado a mano: {g[1]} vs {expected}")
                rows_any |= bool(g[1])
                for j, w in enumerate(c["errores"]):
                    try:
                        if not ev.compare_results(g, ex.query(w), ordered)["ex"]:
                            killed.add(j)
                    except (psycopg.Error, RuntimeError):
                        killed.add(j)
                scen.append({"fixture": fixture, "expected_cols": c["salida"], "expected": expected,
                             "ordered": ordered})
            if not rows_any:
                why.append("ningún escenario con filas")
            if len(killed) != len(c["errores"]):
                why.append(f"errores habituales no distinguidos: {sorted(set(range(len(c['errores']))) - killed)}")
            report[c["id"]] = {"familia": c["familia"], "escenarios": len(scen), "errores_distinguidos":
                               f"{len(killed)}/{len(c['errores'])}", "firma_plantilla_en_train_v20x":
                               k["firma_plantilla"] in tr["firma_plantilla"]}
            if why:
                problems[c["id"]] = why
            records.append({"id": c["id"], "familia": c["familia"], "pregunta": c["pregunta"], "request": c["request"],
                            "evidence": c["evidence"], "db_schema": schema_text, "sql": c["sql"],
                            "tablas_esperadas": names, "salida": c["salida"], "errores_habituales": c["errores"],
                            "certificacion": TAG, "revision_humana": "PENDIENTE", "prompt": prompt})
            fixtures[c["id"]] = scen
    if problems:
        print(json.dumps(problems, ensure_ascii=False, indent=1))
        raise SystemExit(f"{len(problems)} casos no superan la validación; no se congela nada")
    # Autocomprobación con el evaluador existente: el Gold como predicción debe dar EX en los 30.
    cases = [{"id": r["id"], "request": r["request"], "sql": r["sql"], "db_schema": r["db_schema"],
              "fixtures": fixtures[r["id"]], "ordered": bool(r["request"].get("order_by"))} for r in records]
    self_eval = ev.evaluate(cases, {r["id"]: r["sql"] for r in records}, dsn, with_mutants=True)
    ex_ok = self_eval["resumen"]["EX"]["aciertos"]
    if ex_ok != 30:
        raise SystemExit(f"El evaluador no reproduce el Gold en todos los casos ({ex_ok}/30)")
    OUT.mkdir(parents=True, exist_ok=True)
    with RECORDS.open("x", encoding="utf-8") as fh:
        fh.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records))
    with FIXTURES.open("x", encoding="utf-8") as fh:
        json.dump(fixtures, fh, ensure_ascii=False, indent=1)
    man = {"fecha_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "certificacion": TAG,
           "revision_humana": "PENDIENTE — ninguna certificación humana declarada",
           "uso": "solo evaluación; prohibido construir/seleccionar/corregir TRAIN con estos Gold o escenarios "
                  "(el generador v2.1 solo usa sus firmas hash para excluir coincidencias)",
           "casos": {r["id"]: ev.case_hash(r["sql"], r["request"]) for r in records},
           "familias": {f: sum(1 for r in records if r["familia"] == f) for f in dict.fromkeys(c["familia"] for c in CASES)},
           "archivos": {RECORDS.name: sha(RECORDS), FIXTURES.name: sha(FIXTURES)},
           "huella_exploratoria": ev.pilot_fingerprint(RECORDS, FIXTURES),
           "generador_sha256": sha(Path(__file__)),
           "autocomprobacion_evaluador": {"EX_gold": f"{ex_ok}/30",
                                          "mutantes_no_distinguidos": self_eval["resumen"]["EX"]
                                          .get("casos_con_mutantes_no_distinguidos")},
           "separacion": {"coincidencias_DEV": 0, "coincidencias_TRAIN_v20x_sql": 0,
                          "firma_plantilla_compartida_con_TRAIN_v20x": sorted(i for i, v in report.items()
                                                                               if v["firma_plantilla_en_train_v20x"])},
           "por_caso": report}
    with MANIFEST.open("x", encoding="utf-8") as fh:
        json.dump(man, fh, ensure_ascii=False, indent=2)
    print(json.dumps({k: v for k, v in man.items() if k != "por_caso"}, ensure_ascii=False, indent=1))


def load_frozen():
    """Verifica el manifiesto y devuelve los registros congelados (solo para firmas/evaluación)."""
    man = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for name, h in man["archivos"].items():
        if sha(OUT / name) != h:
            raise SystemExit(f"{name} no coincide con el manifiesto congelado")
    return [json.loads(l) for l in RECORDS.read_text(encoding="utf-8").splitlines() if l.strip()]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--step", choices=("freeze",), required=True)
    ap.parse_args()
    step_freeze()


if __name__ == "__main__":
    main()
