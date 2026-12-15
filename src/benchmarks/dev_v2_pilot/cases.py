"""Piloto dev_v2: 20 casos candidatos de familias nuevas (NO certificados).

Autoría: generados por una IA (Claude). Revisión independiente: PENDIENTE. Los resultados esperados de cada
fixture se calculan aquí en Python a partir de las filas del fixture (aserciones independientes del motor SQL).
Diseño a partir del catálogo de métricas/condiciones y del esquema; no derivados de la validación ni del test.
"""
from __future__ import annotations

from datetime import date, datetime as dt
from decimal import Decimal as D

AUTHOR = "IA:claude-opus-5.5"
REVIEWER = "PENDIENTE_REVISION_INDEPENDIENTE"
BASE_REQ = {"comparison": None, "conditions": [], "dimensions": [], "domain": None, "filters": [], "group_by": [],
            "intent": None, "limit": None, "metrics": [], "order_by": [], "subject": None, "time": None}


def T(concept, start, end, grain=None):
    return {"concept": concept, "start": start, "end_exclusive": end, "grain": grain}


def req(**kw):
    return {**BASE_REQ, **kw}


def inside(v, start, end):
    return start <= v < end


# ------------------------------------------------------------------ fixtures reutilizables
PT = [{"id": i, "name": n, "active": True} for i, n in enumerate(["Efectivo", "Tarjeta", "Yape", "Plin", "Transf"], 1)]
CUST = [{"id": 1, "document_number": "10000001", "first_name": "Ana", "last_name": "Rios"},
        {"id": 2, "document_number": "10000002", "first_name": "Luis", "last_name": "Vega"},
        {"id": 3, "document_number": "10000003", "first_name": "Rosa", "last_name": "Paz"}]
SUPPLIERS = [{"id": i, "ruc": f"2050000000{i}", "business_name": f"Proveedor {i}", "active": True} for i in range(1, 5)]


def sinv(i, cust=1, issued=date(2027, 1, 1), total="10.00", vt="FAC", series="F001", number=None):
    return {"id": i, "order_id": 1, "customer_id": cust, "voucher_type": vt, "series": series,
            "number": number or i, "issued_at": issued, "subtotal": D(total), "igv": D("0"), "total_amount": D(total),
            "status": "EMITIDA"}


def pinv(i, sup=1, issued=date(2027, 1, 1), total="10.00", vt="FAC", series="E001"):
    return {"id": i, "supplier_id": sup, "purchase_order_id": 1, "voucher_type": vt, "series": series, "number": i,
            "issued_at": issued, "subtotal": D(total), "igv": D("0"), "total_amount": D(total),
            "created_at": dt(2027, 1, 1), "active": True}


def je(i, d, code=None, book="Diario", si=None, pi=None):
    return {"id": i, "entry_date": d, "description": "asiento", "book": book, "status": True,
            "code": code or f"AS-{i:04d}", "sales_invoice_id": si, "purchase_invoice_id": pi}


def supply(i, **kw):
    base = {"id": i, "name": f"Insumo {i}", "type": "Insumo", "affectation_igv": "Gravado", "unit_of_measure": "kg",
            "current_stock": D("10"), "minimum_stock": D("1"), "last_cost": D("1"), "average_cost": D("1"),
            "active": True}
    base.update(kw)
    return base


CASES = []


def case(**kw):
    CASES.append(kw)


# ============================================================ SALES
P01_FX = {"payment_type": PT[:1], "customer": CUST, "sales_invoice": [sinv(1, 1), sinv(2, 2), sinv(3, 3)],
          "sales_payment": [
              {"id": 1, "sales_invoice_id": 1, "payment_type_id": 1, "amount": D("300.00"), "paid_at": dt(2027, 1, 1)},
              {"id": 2, "sales_invoice_id": 1, "payment_type_id": 1, "amount": D("250.00"),
               "paid_at": dt(2027, 3, 31, 23, 59, 59)},
              {"id": 3, "sales_invoice_id": 2, "payment_type_id": 1, "amount": D("500.00"), "paid_at": dt(2027, 2, 10)},
              {"id": 4, "sales_invoice_id": 3, "payment_type_id": 1, "amount": D("400.00"), "paid_at": dt(2027, 2, 1)},
              {"id": 5, "sales_invoice_id": 3, "payment_type_id": 1, "amount": D("200.00"), "paid_at": dt(2027, 4, 1)},
              {"id": 6, "sales_invoice_id": 3, "payment_type_id": 1, "amount": D("300.00"),
               "paid_at": dt(2026, 12, 31, 23, 59, 59)}]}


def exp_p01(fx):
    inv = {r["id"]: r for r in fx["sales_invoice"]}
    cust = {r["id"]: r for r in fx["customer"]}
    agg = {}
    for p in fx["sales_payment"]:
        if inside(p["paid_at"], dt(2027, 1, 1), dt(2027, 4, 1)):
            c = inv[p["sales_invoice_id"]]["customer_id"]
            a = agg.setdefault(c, [D(0), 0])
            a[0] += p["amount"]
            a[1] += 1
    return [(c, cust[c]["first_name"], cust[c]["last_name"], cust[c]["document_number"], s, n)
            for c, (s, n) in agg.items() if s > 500]


case(id="BDEV2-0001", family_id="FAM-SAL-CUSTPAY-HAVING", tables=["sales_payment", "sales_invoice", "customer"],
     request=req(domain="sales", intent="aggregate", subject="customer_payment_activity",
                 metrics=["sales_payments_total", "sales_payment_count"], dimensions=["customer"],
                 group_by=["customer"], filters=[{"field": "sales_payments_total", "operator": "gt", "value": 500}],
                 time=T("sales_payment_date", "2027-01-01", "2027-04-01")),
     evidence="Collected sales money is sales_payment.amount, dated by sales_payment.paid_at. A payment belongs to "
              "the customer of its sales invoice (sales_invoice.customer_id). Only customers whose collected amount "
              "in the period is greater than the requested threshold are reported.",
     sql="SELECT c.id AS customer_id, c.first_name, c.last_name, c.document_number, SUM(sp.amount) AS "
         "sales_payments_total, COUNT(sp.id) AS sales_payment_count FROM sales_payment AS sp JOIN sales_invoice AS si "
         "ON si.id = sp.sales_invoice_id JOIN customer AS c ON c.id = si.customer_id WHERE sp.paid_at >= TIMESTAMP "
         "'2027-01-01 00:00:00' AND sp.paid_at < TIMESTAMP '2027-04-01 00:00:00' GROUP BY c.id, c.first_name, "
         "c.last_name, c.document_number HAVING SUM(sp.amount) > 500;",
     fixtures=[P01_FX], expected=exp_p01, ordered=False,
     expected_cols=["customer_id", "first_name", "last_name", "document_number", "sales_payments_total",
                    "sales_payment_count"])

_p02 = [(1, 3, 2), (2, 3, 3), (3, 3, 2), (4, 3, 2), (5, 3, 1)]  # (tipo, mes, n)
P02_FX = {"payment_type": PT, "customer": CUST[:1], "sales_invoice": [sinv(1)], "sales_payment": []}
_k = 0
for t, m, n in _p02:
    for j in range(n):
        _k += 1
        # límite inicial exacto en el tipo 3 (distingue >= de >)
        ts = dt(2027, 3, 1) if (t == 3 and j == 0) else dt(2027, 3, 1 + j, 10)
        P02_FX["sales_payment"].append({"id": _k, "sales_invoice_id": 1, "payment_type_id": t, "amount": D("5.00"),
                                        "paid_at": ts})
# fin exclusivo exacto en el tipo 4 (distingue < de <=) y pagos fuera del período
for j, (t, ts) in enumerate([(4, dt(2027, 4, 1)), (5, dt(2027, 4, 2)), (5, dt(2027, 4, 3)),
                             (5, dt(2027, 2, 28, 23, 59, 59))]):
    P02_FX["sales_payment"].append({"id": 100 + j, "sales_invoice_id": 1, "payment_type_id": t, "amount": D("5.00"),
                                    "paid_at": ts})


def exp_p02(fx):
    cnt = {}
    for p in fx["sales_payment"]:
        if inside(p["paid_at"], dt(2027, 3, 1), dt(2027, 4, 1)):
            cnt[p["payment_type_id"]] = cnt.get(p["payment_type_id"], 0) + 1
    names = {r["id"]: r["name"] for r in fx["payment_type"]}
    ranked = sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    return [(t, names[t], n) for t, n in ranked]


case(id="BDEV2-0002", family_id="FAM-SAL-PAYTYPE-RANK", tables=["sales_payment", "payment_type"],
     request=req(domain="sales", intent="ranking", subject="payment_type_usage_ranking",
                 metrics=["sales_payment_count"], dimensions=["payment_type"], group_by=["payment_type"],
                 order_by=[{"direction": "desc", "field": "sales_payment_count"}], limit=3,
                 time=T("sales_payment_date", "2027-03-01", "2027-04-01")),
     evidence="Each collected sales payment is a row of sales_payment with its payment_type_id and its paid_at "
              "timestamp. Ties in the number of payments are broken by the payment type identifier.",
     sql="SELECT pt.id AS payment_type_id, pt.name, COUNT(sp.id) AS sales_payment_count FROM sales_payment AS sp "
         "JOIN payment_type AS pt ON pt.id = sp.payment_type_id WHERE sp.paid_at >= TIMESTAMP '2027-03-01 00:00:00' "
         "AND sp.paid_at < TIMESTAMP '2027-04-01 00:00:00' GROUP BY pt.id, pt.name ORDER BY sales_payment_count DESC, "
         "pt.id ASC LIMIT 3;",
     fixtures=[P02_FX], expected=exp_p02, ordered=True, expected_cols=["payment_type_id", "name",
                                                                       "sales_payment_count"])

P03_FX = {"payment_type": PT[:1], "customer": CUST[:1], "sales_invoice": [sinv(1)], "sales_payment": [
    {"id": i, "sales_invoice_id": 1, "payment_type_id": 1, "amount": D("1.00"), "paid_at": ts}
    for i, ts in enumerate([dt(2027, 2, 1), dt(2027, 2, 1, 18), dt(2027, 2, 3, 15), dt(2027, 2, 7, 23, 59, 59),
                            dt(2027, 2, 8), dt(2027, 1, 31, 23, 59, 59)], 1)]}


def exp_p03(fx):
    cnt = {}
    for p in fx["sales_payment"]:
        if inside(p["paid_at"], dt(2027, 2, 1), dt(2027, 2, 8)):
            cnt[p["paid_at"].date()] = cnt.get(p["paid_at"].date(), 0) + 1
    return sorted(cnt.items())


case(id="BDEV2-0003", family_id="FAM-SAL-PAYDAY-COUNT", tables=["sales_payment"],
     request=req(domain="sales", intent="timeseries", subject="sales_payment", metrics=["sales_payment_count"],
                 dimensions=["payment_day"], group_by=["payment_day"],
                 order_by=[{"direction": "asc", "field": "payment_day"}],
                 time=T("sales_payment_date", "2027-02-01", "2027-02-08", "day")),
     evidence="A sales payment is a row of sales_payment; its calendar day is the date part of "
              "sales_payment.paid_at. Days without payments are not listed.",
     sql="SELECT CAST(sp.paid_at AS DATE) AS payment_day, COUNT(sp.id) AS sales_payment_count FROM sales_payment AS sp "
         "WHERE sp.paid_at >= TIMESTAMP '2027-02-01 00:00:00' AND sp.paid_at < TIMESTAMP '2027-02-08 00:00:00' "
         "GROUP BY CAST(sp.paid_at AS DATE) ORDER BY payment_day ASC;",
     fixtures=[P03_FX], expected=exp_p03, ordered=True, expected_cols=["payment_day", "sales_payment_count"])

P04_FX = {"sales_order": [{"id": 1, "ordered_at": dt(2027, 1, 5), "status": "OK", "code": "PED-27-042",
                           "order_type": "MESA"},
                          {"id": 2, "ordered_at": dt(2027, 1, 5), "status": "OK", "code": "PED-27-043",
                           "order_type": "MESA"}],
          "dish": [{"id": i, "name": f"Plato {i}", "price": D("10"), "active": True} for i in (1, 2, 3)],
          "order_item": [
              {"id": 1, "order_id": 1, "dish_id": 1, "quantity": 2, "unit_price": D("10"), "subtotal": D("20.00"),
               "dish_status": "OK"},
              {"id": 2, "order_id": 1, "dish_id": 1, "quantity": 1, "unit_price": D("10"), "subtotal": D("10.00"),
               "dish_status": "OK"},
              {"id": 3, "order_id": 1, "dish_id": 2, "quantity": 3, "unit_price": D("15"), "subtotal": D("45.00"),
               "dish_status": "OK"},
              {"id": 4, "order_id": 2, "dish_id": 1, "quantity": 5, "unit_price": D("10"), "subtotal": D("50.00"),
               "dish_status": "OK"},
              {"id": 5, "order_id": 2, "dish_id": 3, "quantity": 1, "unit_price": D("8"), "subtotal": D("8.00"),
               "dish_status": "OK"}]}


def exp_p04(fx):
    oid = next(o["id"] for o in fx["sales_order"] if o["code"] == "PED-27-042")
    names = {d["id"]: d["name"] for d in fx["dish"]}
    agg = {}
    for it in fx["order_item"]:
        if it["order_id"] == oid:
            a = agg.setdefault(it["dish_id"], [0, D(0)])
            a[0] += it["quantity"]
            a[1] += it["subtotal"]
    return [(d, names[d], q, s) for d, (q, s) in agg.items()]


case(id="BDEV2-0004", family_id="FAM-SAL-ORDER-DISH-DETAIL", tables=["order_item", "sales_order", "dish"],
     request=req(domain="sales", intent="detail", subject="sales_order_dish_breakdown",
                 metrics=["item_quantity", "order_items_subtotal"], dimensions=["dish"], group_by=["dish"],
                 filters=[{"field": "sales_order_code", "operator": "eq", "value": "PED-27-042"}]),
     evidence="Ordered lines are rows of order_item linked to sales_order by order_id and to dish by dish_id; quantity "
              "and subtotal are stored per line. The order is identified by sales_order.code.",
     sql="SELECT d.id AS dish_id, d.name, SUM(oi.quantity) AS item_quantity, SUM(oi.subtotal) AS order_items_subtotal "
         "FROM order_item AS oi JOIN sales_order AS so ON so.id = oi.order_id JOIN dish AS d ON d.id = oi.dish_id "
         "WHERE so.code = 'PED-27-042' GROUP BY d.id, d.name;",
     fixtures=[P04_FX], expected=exp_p04, ordered=False,
     expected_cols=["dish_id", "name", "item_quantity", "order_items_subtotal"])

# ============================================================ PURCHASES
P05_FX = {"supplier": SUPPLIERS[:2], "payment_type": PT[:1],
          "purchase_invoice": [pinv(1, 1, date(2027, 1, 1)), pinv(2, 1, date(2027, 1, 15)), pinv(3, 2, date(2027, 1, 31)),
                               pinv(4, 2, date(2027, 2, 1)), pinv(5, 2, date(2026, 12, 31))],
          "purchase_payment": [{"id": 1, "purchase_invoice_id": 2, "payment_type_id": 1, "amount": D("10.00"),
                                "paid_at": dt(2027, 3, 1)}]}


def exp_p05(fx):
    paid = {p["purchase_invoice_id"] for p in fx["purchase_payment"]}
    sup = {s["id"]: s for s in fx["supplier"]}
    return [(i["id"], i["series"], i["number"], i["voucher_type"], i["supplier_id"],
             sup[i["supplier_id"]]["business_name"], sup[i["supplier_id"]]["ruc"])
            for i in fx["purchase_invoice"]
            if inside(i["issued_at"], date(2027, 1, 1), date(2027, 2, 1)) and i["id"] not in paid]


case(id="BDEV2-0005", family_id="FAM-PUR-UNPAID-INVOICES", tables=["purchase_invoice", "supplier", "purchase_payment"],
     request=req(domain="purchases", intent="list", subject="purchase_invoice", dimensions=["purchase_invoice",
                                                                                            "supplier"],
                 conditions=["no_payment_rows"], time=T("purchase_invoice_date", "2027-01-01", "2027-02-01")),
     evidence="Purchase invoices are rows of purchase_invoice dated by issued_at; payments are rows of "
              "purchase_payment linked by purchase_invoice_id. An invoice without any payment row is unpaid, "
              "regardless of when other payments happened.",
     sql="SELECT pi.id AS purchase_invoice_id, pi.series, pi.number, pi.voucher_type, s.id AS supplier_id, "
         "s.business_name, s.ruc FROM purchase_invoice AS pi JOIN supplier AS s ON s.id = pi.supplier_id WHERE "
         "pi.issued_at >= DATE '2027-01-01' AND pi.issued_at < DATE '2027-02-01' AND NOT EXISTS (SELECT 1 FROM "
         "purchase_payment AS pp WHERE pp.purchase_invoice_id = pi.id);",
     fixtures=[P05_FX], expected=exp_p05, ordered=False,
     expected_cols=["purchase_invoice_id", "series", "number", "voucher_type", "supplier_id", "business_name", "ruc"])

P06_FX = {"supplier": SUPPLIERS[:3], "payment_type": PT[:1],
          "purchase_invoice": [pinv(1, 1, date(2027, 1, 10), "100.00"), pinv(2, 1, date(2026, 12, 20), "50.00"),
                               pinv(3, 2, date(2027, 3, 31), "70.00"), pinv(4, 3, date(2027, 4, 1), "40.00")],
          "purchase_payment": [
              {"id": 1, "purchase_invoice_id": 2, "payment_type_id": 1, "amount": D("50.00"), "paid_at": dt(2027, 1, 5)},
              {"id": 2, "purchase_invoice_id": 1, "payment_type_id": 1, "amount": D("30.00"), "paid_at": dt(2027, 4, 1)},
              {"id": 3, "purchase_invoice_id": 3, "payment_type_id": 1, "amount": D("20.00"),
               "paid_at": dt(2027, 2, 1)}]}


def exp_p06(fx):
    inv = {i["id"]: i for i in fx["purchase_invoice"]}
    a, b = {}, {}
    for i in fx["purchase_invoice"]:
        if inside(i["issued_at"], date(2027, 1, 1), date(2027, 4, 1)):
            a[i["supplier_id"]] = a.get(i["supplier_id"], D(0)) + i["total_amount"]
    for p in fx["purchase_payment"]:
        if inside(p["paid_at"], dt(2027, 1, 1), dt(2027, 4, 1)):
            s = inv[p["purchase_invoice_id"]]["supplier_id"]
            b[s] = b.get(s, D(0)) + p["amount"]
    sup = {s["id"]: s for s in fx["supplier"]}
    return [(s, sup[s]["business_name"], sup[s]["ruc"], a.get(s, D(0)), b.get(s, D(0))) for s in set(a) | set(b)]


case(id="BDEV2-0006", family_id="FAM-PUR-SUPPLIER-INVOICED-VS-PAID",
     tables=["purchase_invoice", "purchase_payment", "supplier"],
     request=req(domain="purchases", intent="comparison", subject="supplier_invoicing_vs_payments",
                 metrics=["purchase_invoiced_total", "purchase_payments_total"], dimensions=["supplier"],
                 group_by=["supplier"],
                 comparison={"metrics": ["purchase_invoiced_total", "purchase_payments_total"],
                             "type": "grouped_side_by_side_comparison"},
                 time=T("date", "2027-01-01", "2027-04-01")),
     evidence="Invoiced purchases are purchase_invoice.total_amount dated by issued_at; supplier payments are "
              "purchase_payment.amount dated by paid_at and attributed to the supplier of the paid invoice. Each "
              "amount uses its own date column within the period, and suppliers with activity on only one side "
              "return 0 for the other side.",
     sql="WITH invoiced AS (SELECT pi.supplier_id, SUM(pi.total_amount) AS purchase_invoiced_total FROM "
         "purchase_invoice AS pi WHERE pi.issued_at >= DATE '2027-01-01' AND pi.issued_at < DATE '2027-04-01' GROUP BY "
         "pi.supplier_id), paid AS (SELECT pi.supplier_id, SUM(pp.amount) AS purchase_payments_total FROM "
         "purchase_payment AS pp JOIN purchase_invoice AS pi ON pi.id = pp.purchase_invoice_id WHERE pp.paid_at >= "
         "TIMESTAMP '2027-01-01 00:00:00' AND pp.paid_at < TIMESTAMP '2027-04-01 00:00:00' GROUP BY pi.supplier_id) "
         "SELECT s.id AS supplier_id, s.business_name, s.ruc, COALESCE(i.purchase_invoiced_total, 0) AS "
         "purchase_invoiced_total, COALESCE(p.purchase_payments_total, 0) AS purchase_payments_total FROM supplier "
         "AS s LEFT JOIN invoiced AS i ON i.supplier_id = s.id LEFT JOIN paid AS p ON p.supplier_id = s.id WHERE "
         "i.supplier_id IS NOT NULL OR p.supplier_id IS NOT NULL;",
     fixtures=[P06_FX], expected=exp_p06, ordered=False,
     expected_cols=["supplier_id", "business_name", "ruc", "purchase_invoiced_total", "purchase_payments_total"])

P07_FX = {"supply": [supply(1), supply(2), supply(3)], "purchase_order_item": [
    {"id": 1, "purchase_order_id": 1, "supply_id": 1, "quantity_ordered": D("10"), "quantity_received": None,
     "unit_price": D("2.00")},
    {"id": 2, "purchase_order_id": 1, "supply_id": 1, "quantity_ordered": D("5"), "quantity_received": None,
     "unit_price": D("4.00")},
    {"id": 3, "purchase_order_id": 2, "supply_id": 1, "quantity_ordered": D("7"), "quantity_received": D("7"),
     "unit_price": D("9.99")},
    {"id": 4, "purchase_order_id": 2, "supply_id": 2, "quantity_ordered": D("3"), "quantity_received": D("0"),
     "unit_price": D("1.50")},
    {"id": 5, "purchase_order_id": 3, "supply_id": 3, "quantity_ordered": D("4"), "quantity_received": None,
     "unit_price": D("3.00")}]}


def exp_p07(fx):
    sup = {s["id"]: s for s in fx["supply"]}
    agg = {}
    for l in fx["purchase_order_item"]:
        if l["quantity_received"] is None:
            a = agg.setdefault(l["supply_id"], [D(0), []])
            a[0] += l["quantity_ordered"]
            a[1].append(l["unit_price"])
    return [(s, sup[s]["name"], sup[s]["unit_of_measure"], q, sum(p) / len(p)) for s, (q, p) in agg.items()]


case(id="BDEV2-0007", family_id="FAM-PUR-PENDING-RECEPTION", tables=["purchase_order_item", "supply"],
     request=req(domain="purchases", intent="list", subject="purchase_order_item",
                 metrics=["ordered_quantity", "average_purchase_unit_price"], dimensions=["supply"],
                 group_by=["supply"], conditions=["quantity_received_not_recorded"]),
     evidence="Purchase order lines are rows of purchase_order_item; quantity_ordered is the requested quantity, "
              "unit_price the agreed price, and quantity_received stays NULL until a reception is recorded. A NULL "
              "received quantity is not zero.",
     sql="SELECT s.id AS supply_id, s.name, s.unit_of_measure, SUM(poi.quantity_ordered) AS ordered_quantity, "
         "AVG(poi.unit_price) AS average_purchase_unit_price FROM purchase_order_item AS poi JOIN supply AS s ON s.id "
         "= poi.supply_id WHERE poi.quantity_received IS NULL GROUP BY s.id, s.name, s.unit_of_measure;",
     fixtures=[P07_FX], expected=exp_p07, ordered=False,
     expected_cols=["supply_id", "name", "unit_of_measure", "ordered_quantity", "average_purchase_unit_price"])

P08_FX = {"supplier": SUPPLIERS, "purchase_invoice": []}
_n = 0
for s, k in [(1, 2), (2, 3), (3, 2), (4, 1)]:
    for j in range(k):
        _n += 1
        P08_FX["purchase_invoice"].append(pinv(_n, s, date(2027, 1 + j, 1)))
for s, d in ((3, date(2027, 7, 1)), (4, date(2027, 7, 2)), (4, date(2026, 12, 31))):  # 07-01: fin exclusivo
    _n += 1
    P08_FX["purchase_invoice"].append(pinv(_n, s, d))


def exp_p08(fx):
    cnt = {}
    for i in fx["purchase_invoice"]:
        if inside(i["issued_at"], date(2027, 1, 1), date(2027, 7, 1)):
            cnt[i["supplier_id"]] = cnt.get(i["supplier_id"], 0) + 1
    sup = {s["id"]: s for s in fx["supplier"]}
    return [(s, sup[s]["business_name"], sup[s]["ruc"], n)
            for s, n in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))[:2]]


case(id="BDEV2-0008", family_id="FAM-PUR-SUPPLIER-INVCOUNT-RANK", tables=["purchase_invoice", "supplier"],
     request=req(domain="purchases", intent="ranking", subject="supplier_invoice_volume_ranking",
                 metrics=["purchase_invoice_count"], dimensions=["supplier"], group_by=["supplier"],
                 order_by=[{"direction": "desc", "field": "purchase_invoice_count"}], limit=2,
                 time=T("purchase_invoice_date", "2027-01-01", "2027-07-01")),
     evidence="Purchase invoices are rows of purchase_invoice dated by issued_at and linked to the supplier by "
              "supplier_id. Ties in the number of invoices are broken by the supplier identifier.",
     sql="SELECT s.id AS supplier_id, s.business_name, s.ruc, COUNT(pi.id) AS purchase_invoice_count FROM "
         "purchase_invoice AS pi JOIN supplier AS s ON s.id = pi.supplier_id WHERE pi.issued_at >= DATE '2027-01-01' "
         "AND pi.issued_at < DATE '2027-07-01' GROUP BY s.id, s.business_name, s.ruc ORDER BY purchase_invoice_count "
         "DESC, s.id ASC LIMIT 2;",
     fixtures=[P08_FX], expected=exp_p08, ordered=True,
     expected_cols=["supplier_id", "business_name", "ruc", "purchase_invoice_count"])

# ============================================================ INVENTORY
# Sustituye al borrador inicial FAM-INV-SUPPLYTYPE-HAVING, descartado por coincidir en firma de solicitud con una
# familia del entrenamiento (detectado por el validador de novedad).
_p09 = [(1, "Adjustment", dt(2027, 4, 1)), (1, "Adjustment", dt(2027, 5, 2)), (1, "Adjustment", dt(2027, 6, 30, 23)),
        (1, "Purchase", dt(2027, 5, 5)), (2, "Adjustment", dt(2027, 4, 9)), (2, "Adjustment", dt(2027, 5, 9)),
        (2, "Adjustment", dt(2027, 7, 1)), (3, "Adjustment", dt(2027, 4, 2)), (3, "Adjustment", dt(2027, 4, 3)),
        (3, "Adjustment", dt(2027, 6, 1)), (3, "Adjustment", dt(2027, 3, 31, 23, 59, 59))]
P09_FX = {"supply": [supply(1), supply(2), supply(3)], "inventory_movement": [
    {"id": i, "supply_id": s, "movement_type": t, "quantity": D("-1"), "unit_cost": None, "reason": "ajuste",
     "moved_at": ts} for i, (s, t, ts) in enumerate(_p09, 1)]}


def exp_p09(fx):
    sup = {s["id"]: s for s in fx["supply"]}
    cnt = {}
    for m in fx["inventory_movement"]:
        if m["movement_type"] == "Adjustment" and inside(m["moved_at"], dt(2027, 4, 1), dt(2027, 7, 1)):
            cnt[m["supply_id"]] = cnt.get(m["supply_id"], 0) + 1
    return [(s, sup[s]["name"], sup[s]["unit_of_measure"], n) for s, n in cnt.items() if n > 2]


case(id="BDEV2-0009", family_id="FAM-INV-ADJUSTMENT-FREQUENCY-HAVING", tables=["inventory_movement", "supply"],
     request=req(domain="inventory", intent="aggregate", subject="inventory_movement",
                 metrics=["inventory_movement_count"], dimensions=["supply"], group_by=["supply"],
                 conditions=["adjustment_movement"],
                 filters=[{"field": "inventory_movement_count", "operator": "gt", "value": 2}],
                 time=T("inventory_movement_date", "2027-04-01", "2027-07-01")),
     evidence="Inventory movements are rows of inventory_movement dated by moved_at; adjustment movements have "
              "movement type Adjustment. Only supplies with more than the requested number of adjustments in the "
              "period are reported.",
     sql="SELECT s.id AS supply_id, s.name, s.unit_of_measure, COUNT(im.id) AS inventory_movement_count FROM "
         "inventory_movement AS im JOIN supply AS s ON s.id = im.supply_id WHERE im.movement_type = 'Adjustment' AND "
         "im.moved_at >= TIMESTAMP '2027-04-01 00:00:00' AND im.moved_at < TIMESTAMP '2027-07-01 00:00:00' GROUP BY "
         "s.id, s.name, s.unit_of_measure HAVING COUNT(im.id) > 2;",
     fixtures=[P09_FX], expected=exp_p09, ordered=False,
     expected_cols=["supply_id", "name", "unit_of_measure", "inventory_movement_count"])

P10_FX = {"supply": [supply(1, current_stock=D("0"), last_cost=D("3.10")),
                     supply(2, current_stock=D("-2"), last_cost=D("4.00")),
                     supply(3, current_stock=D("0.01"), last_cost=D("5.00")),
                     supply(4, current_stock=D("5"), last_cost=D("6.00"))]}


def exp_p10(fx):
    return [(s["id"], s["name"], s["unit_of_measure"], s["last_cost"]) for s in fx["supply"] if s["current_stock"] <= 0]


case(id="BDEV2-0010", family_id="FAM-INV-OUTOFSTOCK-LASTCOST", tables=["supply"],
     request=req(domain="inventory", intent="list", subject="supply", metrics=["last_cost"], dimensions=["supply"],
                 conditions=["out_of_stock"]),
     evidence="Current stock is supply.current_stock and the latest registered cost is supply.last_cost. A supply is "
              "out of stock when its current stock is zero or below.",
     sql="SELECT s.id AS supply_id, s.name, s.unit_of_measure, s.last_cost FROM supply AS s WHERE s.current_stock <= 0;",
     fixtures=[P10_FX], expected=exp_p10, ordered=False,
     expected_cols=["supply_id", "name", "unit_of_measure", "last_cost"])

P11_FX = {"supply": [
    supply(1, current_stock=D("2"), minimum_stock=D("5"), last_cost=D("10"), average_cost=D("8")),
    supply(2, current_stock=D("5"), minimum_stock=D("5"), last_cost=D("4"), average_cost=D("6")),
    supply(3, current_stock=D("0"), minimum_stock=D("5"), last_cost=D("9"), average_cost=D("1")),
    supply(4, current_stock=D("6"), minimum_stock=D("5"), last_cost=D("9"), average_cost=D("1")),
    supply(5, current_stock=D("1"), minimum_stock=D("3"), last_cost=D("7"), average_cost=D("2"))]}


def exp_p11(fx):
    rows = [(s["id"], s["name"], s["unit_of_measure"], s["last_cost"], s["average_cost"],
             s["last_cost"] - s["average_cost"]) for s in fx["supply"]
            if 0 < s["current_stock"] <= s["minimum_stock"]]
    return sorted(rows, key=lambda r: -r[5])


case(id="BDEV2-0011", family_id="FAM-INV-COSTS-COMPARISON", tables=["supply"],
     request=req(domain="inventory", intent="comparison", subject="supply",
                 metrics=["last_cost", "average_cost", "cost_difference"], dimensions=["supply"],
                 conditions=["positive_low_stock"], order_by=[{"direction": "desc", "field": "cost_difference"}],
                 comparison={"metrics": ["last_cost", "average_cost"], "type": "side_by_side_metric_comparison"}),
     evidence="The latest registered cost is supply.last_cost and the registered average cost is supply.average_cost; "
              "their difference is last cost minus average cost. Positive low stock means current stock above zero "
              "and at or below the minimum stock.",
     sql="SELECT s.id AS supply_id, s.name, s.unit_of_measure, s.last_cost, s.average_cost, s.last_cost - "
         "s.average_cost AS cost_difference FROM supply AS s WHERE s.current_stock > 0 AND s.current_stock <= "
         "s.minimum_stock ORDER BY cost_difference DESC;",
     fixtures=[P11_FX], expected=exp_p11, ordered=True,
     expected_cols=["supply_id", "name", "unit_of_measure", "last_cost", "average_cost", "cost_difference"])

P12_FX = {"supply": [supply(1), supply(2)], "inventory_movement": [
    {"id": i, "supply_id": s, "movement_type": t, "quantity": D("1"), "unit_cost": c, "reason": None, "moved_at": ts}
    for i, (s, t, c, ts) in enumerate([
        (1, "Purchase", D("10"), dt(2027, 1, 1)), (1, "Purchase", D("14"), dt(2027, 3, 31, 23)),
        (1, "Purchase", None, dt(2027, 2, 1)), (1, "Adjustment", D("99"), dt(2027, 2, 1)),
        (1, "Purchase", D("50"), dt(2027, 4, 1)), (2, "Purchase", D("5"), dt(2027, 2, 2))], 1)]}


def exp_p12(fx):
    sup = {s["id"]: s for s in fx["supply"]}
    agg = {}
    for m in fx["inventory_movement"]:
        if m["movement_type"] == "Purchase" and m["unit_cost"] is not None and inside(m["moved_at"], dt(2027, 1, 1),
                                                                                       dt(2027, 4, 1)):
            agg.setdefault(m["supply_id"], []).append(m["unit_cost"])
    return [(s, sup[s]["name"], sup[s]["unit_of_measure"], sum(c) / len(c), len(c)) for s, c in agg.items()]


case(id="BDEV2-0012", family_id="FAM-INV-PURCHASE-MOVCOST", tables=["inventory_movement", "supply"],
     request=req(domain="inventory", intent="aggregate", subject="inventory_movement",
                 metrics=["average_movement_unit_cost", "inventory_movement_count"], dimensions=["supply"],
                 group_by=["supply"], conditions=["purchase_movement", "unit_cost_recorded"],
                 time=T("inventory_movement_date", "2027-01-01", "2027-04-01")),
     evidence="Inventory movements are rows of inventory_movement with movement_type, unit_cost and moved_at. Purchase "
              "movements have movement type Purchase; only movements with a recorded unit cost are considered.",
     sql="SELECT s.id AS supply_id, s.name, s.unit_of_measure, AVG(im.unit_cost) AS average_movement_unit_cost, "
         "COUNT(im.id) AS inventory_movement_count FROM inventory_movement AS im JOIN supply AS s ON s.id = "
         "im.supply_id WHERE im.movement_type = 'Purchase' AND im.unit_cost IS NOT NULL AND im.moved_at >= TIMESTAMP "
         "'2027-01-01 00:00:00' AND im.moved_at < TIMESTAMP '2027-04-01 00:00:00' GROUP BY s.id, s.name, "
         "s.unit_of_measure;",
     fixtures=[P12_FX], expected=exp_p12, ordered=False,
     expected_cols=["supply_id", "name", "unit_of_measure", "average_movement_unit_cost", "inventory_movement_count"])

# ============================================================ ACCOUNTING
ACC = [{"id": 1, "parent_id": None, "code": "10", "name": "Caja y bancos", "type": "ACTIVO", "active": True},
       {"id": 2, "parent_id": 1, "code": "101", "name": "Caja", "type": "ACTIVO", "active": True},
       {"id": 3, "parent_id": 1, "code": "102", "name": "Bancos", "type": "ACTIVO", "active": True},
       {"id": 4, "parent_id": None, "code": "20", "name": "Mercaderias", "type": "ACTIVO", "active": True},
       {"id": 5, "parent_id": 4, "code": "201", "name": "Insumos", "type": "ACTIVO", "active": True}]


def jed(i, e, a, debit="0", credit="0"):
    return {"id": i, "entry_id": e, "account_id": a, "description": None, "debit": D(debit), "credit": D(credit)}


P13_FX = {"accounting_account": ACC,
          "journal_entry": [je(1, date(2027, 1, 1)), je(2, date(2027, 3, 31)), je(3, date(2027, 4, 1)),
                            je(4, date(2026, 12, 31))],
          "journal_entry_detail": [jed(1, 1, 2, "100"), jed(2, 2, 3, "50"), jed(3, 1, 1, "999"), jed(4, 2, 5, "30"),
                                   jed(5, 3, 2, "70"), jed(6, 4, 5, "5")]}


def exp_p13(fx):
    acc = {a["id"]: a for a in fx["accounting_account"]}
    ent = {e["id"]: e for e in fx["journal_entry"]}
    agg = {}
    for l in fx["journal_entry_detail"]:
        parent = acc[l["account_id"]]["parent_id"]
        if parent is not None and inside(ent[l["entry_id"]]["entry_date"], date(2027, 1, 1), date(2027, 4, 1)):
            agg[parent] = agg.get(parent, D(0)) + l["debit"]
    return [(p, acc[p]["code"], acc[p]["name"], v) for p, v in agg.items()]


case(id="BDEV2-0013", family_id="FAM-ACC-PARENT-DEBIT", tables=["journal_entry_detail", "journal_entry",
                                                                "accounting_account"],
     request=req(domain="accounting", intent="aggregate", subject="accounting_account_hierarchy",
                 metrics=["total_debit"], dimensions=["parent_account"], group_by=["parent_account"],
                 time=T("journal_entry_date", "2027-01-01", "2027-04-01")),
     evidence="Debit amounts are journal_entry_detail.debit, dated by journal_entry.entry_date of their journal entry. "
              "The debit of an account is attributed to its parent account, referenced by accounting_account.parent_id; "
              "lines of accounts without a parent are not reported.",
     sql="SELECT p.id AS parent_account_id, p.code AS parent_account_code, p.name AS parent_account_name, "
         "SUM(jed.debit) AS total_debit FROM journal_entry_detail AS jed JOIN journal_entry AS je ON je.id = "
         "jed.entry_id JOIN accounting_account AS c ON c.id = jed.account_id JOIN accounting_account AS p ON p.id = "
         "c.parent_id WHERE je.entry_date >= DATE '2027-01-01' AND je.entry_date < DATE '2027-04-01' GROUP BY p.id, "
         "p.code, p.name;",
     fixtures=[P13_FX], expected=exp_p13, ordered=False,
     expected_cols=["parent_account_id", "parent_account_code", "parent_account_name", "total_debit"])

P14_FX = {"accounting_account": ACC[:4],
          "journal_entry": [je(i, date(2027, 4, i)) for i in range(1, 6)] + [je(6, date(2027, 7, 1))],
          "journal_entry_detail": [jed(1, 1, 1, "1"), jed(2, 1, 1, "2"), jed(3, 2, 1, "1"),
                                   jed(4, 1, 2, "1"), jed(5, 3, 2, "1"), jed(6, 4, 2, "1"),
                                   jed(7, 2, 3, "1"), jed(8, 5, 3, "1"), jed(9, 5, 4, "1"), jed(10, 6, 3, "1"),
                                   jed(11, 6, 3, "1"), jed(12, 6, 4, "1")]}  # asiento 6 = fin exclusivo


def exp_p14(fx):
    acc = {a["id"]: a for a in fx["accounting_account"]}
    ent = {e["id"]: e for e in fx["journal_entry"]}
    seen = {}
    for l in fx["journal_entry_detail"]:
        if inside(ent[l["entry_id"]]["entry_date"], date(2027, 4, 1), date(2027, 7, 1)):
            seen.setdefault(l["account_id"], set()).add(l["entry_id"])
    ranked = sorted(((a, len(e)) for a, e in seen.items()), key=lambda kv: (-kv[1], kv[0]))[:2]
    return [(a, acc[a]["code"], acc[a]["name"], n) for a, n in ranked]


case(id="BDEV2-0014", family_id="FAM-ACC-ACCOUNT-ENTRIES-RANK", tables=["journal_entry_detail", "journal_entry",
                                                                        "accounting_account"],
     request=req(domain="accounting", intent="ranking", subject="accounting_account_activity_ranking",
                 metrics=["journal_entry_count"], dimensions=["accounting_account"], group_by=["accounting_account"],
                 order_by=[{"direction": "desc", "field": "journal_entry_count"}], limit=2,
                 time=T("journal_entry_date", "2027-04-01", "2027-07-01")),
     evidence="Journal entries are rows of journal_entry dated by entry_date; an entry touches an account when one of "
              "its journal_entry_detail lines references the account, and an entry with several lines on the same "
              "account counts once. Ties are broken by the account identifier.",
     sql="SELECT aa.id AS account_id, aa.code, aa.name, COUNT(DISTINCT je.id) AS journal_entry_count FROM "
         "journal_entry_detail AS jed JOIN journal_entry AS je ON je.id = jed.entry_id JOIN accounting_account AS aa "
         "ON aa.id = jed.account_id WHERE je.entry_date >= DATE '2027-04-01' AND je.entry_date < DATE '2027-07-01' "
         "GROUP BY aa.id, aa.code, aa.name ORDER BY journal_entry_count DESC, aa.id ASC LIMIT 2;",
     fixtures=[P14_FX], expected=exp_p14, ordered=True,
     expected_cols=["account_id", "code", "name", "journal_entry_count"])

P15_FX = {"journal_entry": [je(1, date(2027, 3, 1)), je(2, date(2027, 3, 1)), je(3, date(2027, 3, 5)),
                            je(4, date(2027, 3, 7)), je(5, date(2027, 3, 8)), je(6, date(2027, 3, 2), book="Ventas"),
                            je(7, date(2027, 2, 28))]}


def exp_p15(fx):
    cnt = {}
    for e in fx["journal_entry"]:
        if e["book"] == "Diario" and inside(e["entry_date"], date(2027, 3, 1), date(2027, 3, 8)):
            cnt[e["entry_date"]] = cnt.get(e["entry_date"], 0) + 1
    return sorted(cnt.items())


case(id="BDEV2-0015", family_id="FAM-ACC-BOOK-DAILY-COUNT", tables=["journal_entry"],
     request=req(domain="accounting", intent="timeseries", subject="journal_entry", metrics=["journal_entry_count"],
                 dimensions=["journal_entry_date"], group_by=["journal_entry_date"],
                 filters=[{"field": "book", "operator": "eq", "value": "Diario"}],
                 order_by=[{"direction": "asc", "field": "journal_entry_date"}],
                 time=T("journal_entry_date", "2027-03-01", "2027-03-08", "day")),
     evidence="Journal entries are rows of journal_entry; the accounting date is journal_entry.entry_date and "
              "journal_entry.book names the accounting book. Days without entries are not listed.",
     sql="SELECT je.entry_date AS journal_entry_date, COUNT(je.id) AS journal_entry_count FROM journal_entry AS je "
         "WHERE je.book = 'Diario' AND je.entry_date >= DATE '2027-03-01' AND je.entry_date < DATE '2027-03-08' GROUP "
         "BY je.entry_date ORDER BY journal_entry_date ASC;",
     fixtures=[P15_FX], expected=exp_p15, ordered=True, expected_cols=["journal_entry_date", "journal_entry_count"])

P16_FX = {"accounting_account": ACC[:3],
          "journal_entry": [je(1, date(2027, 5, 2), code="AS-27-0103"), je(2, date(2027, 5, 3), code="AS-27-0104")],
          "journal_entry_detail": [jed(1, 1, 1, "100"), jed(2, 1, 1, "20"), jed(3, 1, 2, "0", "120"),
                                   jed(4, 2, 3, "5")]}


def exp_p16(fx):
    acc = {a["id"]: a for a in fx["accounting_account"]}
    eid = next(e["id"] for e in fx["journal_entry"] if e["code"] == "AS-27-0103")
    agg = {}
    for l in fx["journal_entry_detail"]:
        if l["entry_id"] == eid:
            a = agg.setdefault(l["account_id"], [D(0), D(0)])
            a[0] += l["debit"]
            a[1] += l["credit"]
    return [(a, acc[a]["code"], acc[a]["name"], d, c) for a, (d, c) in agg.items()]


case(id="BDEV2-0016", family_id="FAM-ACC-ENTRY-ACCOUNT-DETAIL", tables=["journal_entry_detail", "journal_entry",
                                                                        "accounting_account"],
     request=req(domain="accounting", intent="detail", subject="journal_entry_account_breakdown",
                 metrics=["total_debit", "total_credit"], dimensions=["accounting_account"],
                 group_by=["accounting_account"],
                 filters=[{"field": "journal_entry_code", "operator": "eq", "value": "AS-27-0103"}]),
     evidence="Debit and credit amounts are journal_entry_detail.debit and journal_entry_detail.credit; each line "
              "belongs to a journal entry, identified by journal_entry.code, and to an accounting account.",
     sql="SELECT aa.id AS account_id, aa.code, aa.name, SUM(jed.debit) AS total_debit, SUM(jed.credit) AS total_credit "
         "FROM journal_entry_detail AS jed JOIN journal_entry AS je ON je.id = jed.entry_id JOIN accounting_account AS "
         "aa ON aa.id = jed.account_id WHERE je.code = 'AS-27-0103' GROUP BY aa.id, aa.code, aa.name;",
     fixtures=[P16_FX], expected=exp_p16, ordered=False,
     expected_cols=["account_id", "code", "name", "total_debit", "total_credit"])

# ============================================================ CROSS-DOMAIN
_dish = [{"id": 1, "name": "Plato 1", "price": D("10"), "active": True}]
_orders = [{"id": 1, "ordered_at": dt(2027, 5, 1), "status": "OK", "code": "PED-1", "order_type": "MESA"},
           {"id": 2, "ordered_at": dt(2027, 6, 1), "status": "OK", "code": "PED-2", "order_type": "MESA"}]
_items = [{"id": 1, "order_id": 1, "dish_id": 1, "quantity": 1, "unit_price": D("30"), "subtotal": D("30.00"),
           "dish_status": "OK"},
          {"id": 2, "order_id": 1, "dish_id": 1, "quantity": 1, "unit_price": D("20"), "subtotal": D("20.00"),
           "dish_status": "OK"},
          {"id": 3, "order_id": 2, "dish_id": 1, "quantity": 1, "unit_price": D("99"), "subtotal": D("99.00"),
           "dish_status": "OK"}]
P17_FX1 = {"dish": _dish, "sales_order": _orders, "order_item": _items, "customer": CUST[:1],
           "sales_invoice": [sinv(1, issued=date(2027, 5, 31), total="45.00"),
                             sinv(2, issued=date(2027, 6, 1), total="10.00"),
                             sinv(3, issued=date(2027, 5, 1), total="5.00")]}  # inicio exacto
P17_FX2 = {**P17_FX1, "sales_invoice": [sinv(2, issued=date(2027, 6, 1), total="10.00"),
                                        sinv(3, issued=date(2027, 4, 30), total="7.00")]}


def exp_p17(fx):
    orders = {o["id"]: o for o in fx["sales_order"]}
    a = sum((i["subtotal"] for i in fx["order_item"]
             if inside(orders[i["order_id"]]["ordered_at"], dt(2027, 5, 1), dt(2027, 6, 1))), D(0))
    b = sum((s["total_amount"] for s in fx["sales_invoice"]
             if inside(s["issued_at"], date(2027, 5, 1), date(2027, 6, 1))), D(0))
    return [(a, b)]


case(id="BDEV2-0017", family_id="FAM-X-ORDERED-VS-INVOICED",
     tables=["order_item", "sales_order", "sales_invoice"],
     request=req(domain="cross_domain", intent="comparison", subject="ordered_vs_invoiced_sales",
                 metrics=["dish_sales_amount", "invoiced_sales_total"],
                 comparison={"metrics": ["dish_sales_amount", "invoiced_sales_total"],
                             "type": "side_by_side_metric_comparison"},
                 time=T("date", "2027-05-01", "2027-06-01")),
     evidence="Ordered dish revenue is order_item.subtotal, dated by sales_order.ordered_at of its order; invoiced "
              "sales are sales_invoice.total_amount dated by sales_invoice.issued_at. Each amount uses its own date "
              "column, and a source without rows in the period returns 0.",
     sql="WITH ordered AS (SELECT SUM(oi.subtotal) AS dish_sales_amount FROM order_item AS oi JOIN sales_order AS so ON "
         "so.id = oi.order_id WHERE so.ordered_at >= TIMESTAMP '2027-05-01 00:00:00' AND so.ordered_at < TIMESTAMP "
         "'2027-06-01 00:00:00'), invoiced AS (SELECT SUM(si.total_amount) AS invoiced_sales_total FROM sales_invoice "
         "AS si WHERE si.issued_at >= DATE '2027-05-01' AND si.issued_at < DATE '2027-06-01') SELECT "
         "COALESCE(o.dish_sales_amount, 0) AS dish_sales_amount, COALESCE(i.invoiced_sales_total, 0) AS "
         "invoiced_sales_total FROM ordered AS o CROSS JOIN invoiced AS i;",
     fixtures=[P17_FX1, P17_FX2], expected=exp_p17, ordered=False,
     expected_cols=["dish_sales_amount", "invoiced_sales_total"])

# Sustituye al borrador inicial FAM-X-UNBOOKED-INVOICES-BYTYPE, descartado por coincidir en firma de solicitud con
# una familia del entrenamiento (detectado por el validador de novedad).
P18_FX = {"supplier": SUPPLIERS[:2], "purchase_invoice": [
    pinv(1, 1, date(2027, 1, 1), "50.00"), pinv(2, 1, date(2027, 2, 10), "30.00"), pinv(3, 1, date(2027, 3, 31), "20.00"),
    pinv(4, 2, date(2027, 3, 15), "70.00"), pinv(5, 2, date(2027, 4, 1), "10.00"), pinv(6, 2, date(2027, 1, 20), "15.00")],
    "journal_entry": [je(1, date(2027, 2, 10), pi=2), je(2, date(2027, 1, 20), pi=6), je(3, date(2027, 1, 21), pi=6)]}


def exp_p18(fx):
    booked = {e["purchase_invoice_id"] for e in fx["journal_entry"] if e["purchase_invoice_id"]}
    sup = {s["id"]: s for s in fx["supplier"]}
    agg = {}
    for i in fx["purchase_invoice"]:
        if inside(i["issued_at"], date(2027, 1, 1), date(2027, 4, 1)) and i["id"] not in booked:
            a = agg.setdefault(i["supplier_id"], [0, D(0)])
            a[0] += 1
            a[1] += i["total_amount"]
    return [(s, sup[s]["business_name"], sup[s]["ruc"], n, t) for s, (n, t) in agg.items()]


case(id="BDEV2-0018", family_id="FAM-X-UNBOOKED-PURCHASES-BY-SUPPLIER",
     tables=["purchase_invoice", "supplier", "journal_entry"],
     request=req(domain="cross_domain", intent="aggregate", subject="purchase_invoice_accounting",
                 metrics=["purchase_invoice_count", "purchase_invoiced_total"], dimensions=["supplier"],
                 group_by=["supplier"], conditions=["no_accounting_entry"],
                 time=T("purchase_invoice_date", "2027-01-01", "2027-04-01")),
     evidence="Purchase invoices are rows of purchase_invoice dated by issued_at and linked to the supplier by "
              "supplier_id. An invoice has an accounting entry when a journal_entry row references it through "
              "purchase_invoice_id; only invoices without such an entry are counted and totalled.",
     sql="SELECT s.id AS supplier_id, s.business_name, s.ruc, COUNT(pi.id) AS purchase_invoice_count, "
         "SUM(pi.total_amount) AS purchase_invoiced_total FROM purchase_invoice AS pi JOIN supplier AS s ON s.id = "
         "pi.supplier_id WHERE pi.issued_at >= DATE '2027-01-01' AND pi.issued_at < DATE '2027-04-01' AND NOT EXISTS "
         "(SELECT 1 FROM journal_entry AS je WHERE je.purchase_invoice_id = pi.id) GROUP BY s.id, s.business_name, "
         "s.ruc;",
     fixtures=[P18_FX], expected=exp_p18, ordered=False,
     expected_cols=["supplier_id", "business_name", "ruc", "purchase_invoice_count", "purchase_invoiced_total"])

P19_FX = {"supplier": SUPPLIERS[:1], "purchase_invoice": [
    pinv(1, issued=date(2027, 1, 5)), pinv(2, issued=date(2027, 2, 1)), pinv(3, issued=date(2027, 3, 31)),
    pinv(4, issued=date(2027, 4, 1))],
    "journal_entry": [je(1, date(2027, 1, 5), pi=1), je(2, date(2027, 1, 6), pi=1), je(3, date(2027, 3, 31), pi=3),
                      je(4, date(2027, 4, 1), pi=4)]}


def exp_p19(fx):
    cnt = {}
    for e in fx["journal_entry"]:
        if e["purchase_invoice_id"]:
            cnt[e["purchase_invoice_id"]] = cnt.get(e["purchase_invoice_id"], 0) + 1
    return [(i["id"], i["series"], i["number"], i["voucher_type"], cnt[i["id"]]) for i in fx["purchase_invoice"]
            if inside(i["issued_at"], date(2027, 1, 1), date(2027, 4, 1)) and i["id"] in cnt]


case(id="BDEV2-0019", family_id="FAM-X-BOOKED-PURCHASE-INVOICES", tables=["purchase_invoice", "journal_entry"],
     request=req(domain="cross_domain", intent="list", subject="purchase_invoice", metrics=["journal_entry_count"],
                 dimensions=["purchase_invoice"], group_by=["purchase_invoice"], conditions=["has_accounting_entry"],
                 time=T("purchase_invoice_date", "2027-01-01", "2027-04-01")),
     evidence="Purchase invoices are rows of purchase_invoice dated by issued_at. A journal entry belongs to a purchase "
              "invoice when journal_entry.purchase_invoice_id references it; only invoices with at least one such "
              "entry are listed.",
     sql="SELECT pi.id AS purchase_invoice_id, pi.series, pi.number, pi.voucher_type, COUNT(je.id) AS "
         "journal_entry_count FROM purchase_invoice AS pi JOIN journal_entry AS je ON je.purchase_invoice_id = pi.id "
         "WHERE pi.issued_at >= DATE '2027-01-01' AND pi.issued_at < DATE '2027-04-01' GROUP BY pi.id, pi.series, "
         "pi.number, pi.voucher_type;",
     fixtures=[P19_FX], expected=exp_p19, ordered=False,
     expected_cols=["purchase_invoice_id", "series", "number", "voucher_type", "journal_entry_count"])

P20_FX = {"customer": CUST[:2], "sales_invoice": [
    sinv(1, 1, date(2027, 2, 1), "80.00"), sinv(2, 2, date(2027, 2, 14), "15.00"),
    sinv(3, 2, date(2027, 2, 28), "33.30"), sinv(4, 1, date(2027, 3, 1), "9.00")],
    "journal_entry": [je(1, date(2027, 2, 1), si=1), je(2, date(2027, 2, 2), si=1), je(3, date(2027, 2, 28), si=3),
                      je(4, date(2027, 3, 1), si=4)]}


def exp_p20(fx):
    booked = {e["sales_invoice_id"] for e in fx["journal_entry"] if e["sales_invoice_id"]}
    cust = {c["id"]: c for c in fx["customer"]}
    return [(i["id"], i["series"], i["number"], i["voucher_type"], i["customer_id"], cust[i["customer_id"]]["first_name"],
             cust[i["customer_id"]]["last_name"], cust[i["customer_id"]]["document_number"], i["total_amount"])
            for i in fx["sales_invoice"] if inside(i["issued_at"], date(2027, 2, 1), date(2027, 3, 1))
            and i["id"] in booked]


case(id="BDEV2-0020", family_id="FAM-X-BOOKED-SALES-INVOICES-CUSTOMER",
     tables=["sales_invoice", "customer", "journal_entry"],
     request=req(domain="cross_domain", intent="list", subject="sales_invoice", metrics=["invoiced_sales_total"],
                 dimensions=["sales_invoice", "customer"], conditions=["has_accounting_entry"],
                 time=T("sales_invoice_date", "2027-02-01", "2027-03-01")),
     evidence="Invoiced sales are sales_invoice.total_amount dated by issued_at; the customer is "
              "sales_invoice.customer_id. An invoice has an accounting entry when a journal_entry row references it "
              "through sales_invoice_id, and invoices with several entries are listed once.",
     sql="SELECT si.id AS sales_invoice_id, si.series, si.number, si.voucher_type, c.id AS customer_id, c.first_name, "
         "c.last_name, c.document_number, si.total_amount AS invoiced_sales_total FROM sales_invoice AS si JOIN "
         "customer AS c ON c.id = si.customer_id WHERE si.issued_at >= DATE '2027-02-01' AND si.issued_at < DATE "
         "'2027-03-01' AND EXISTS (SELECT 1 FROM journal_entry AS je WHERE je.sales_invoice_id = si.id);",
     fixtures=[P20_FX], expected=exp_p20, ordered=False,
     expected_cols=["sales_invoice_id", "series", "number", "voucher_type", "customer_id", "first_name", "last_name",
                    "document_number", "invoiced_sales_total"])
