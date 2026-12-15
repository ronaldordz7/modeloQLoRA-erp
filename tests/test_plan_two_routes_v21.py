"""Planificación por granularidad (plan_two_routes_v21). Esquemas, solicitudes y datos SINTÉTICOS propios (año 2031):
sin casos de evaluación, sin Gold, sin fixtures de benchmark, sin GPU."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from evaluation import evaluate_dev_v2 as ev  # noqa: E402
from evaluation import plan_two_routes_v21 as pl  # noqa: E402
from evaluation.pg_equivalence.schema import parse_mschema  # noqa: E402
from test_evaluate_dev_v2 import DSN, pg  # noqa: E402


def schema(extra_fk=""):
    return ("〖DB_ID〗 sint\n〖Schema〗\n"
            "# Table: supplier\n[\n(id:INTEGER, Primary Key),\n(business_name:VARCHAR(80)),\n(billing_supplier_id:INTEGER)\n]\n"
            "# Table: purchase_invoice\n[\n(id:INTEGER, Primary Key),\n(supplier_id:INTEGER),\n(alt_supplier_id:INTEGER),\n"
            "(issued_at:DATE),\n(total_amount:DECIMAL(9,2))\n]\n"
            "# Table: purchase_payment\n[\n(id:INTEGER, Primary Key),\n(purchase_invoice_id:INTEGER),\n"
            "(payment_type_id:INTEGER),\n(amount:DECIMAL(9,2)),\n(paid_at:TIMESTAMP)\n]\n"
            "# Table: payment_type\n[\n(id:INTEGER, Primary Key),\n(name:VARCHAR(30))\n]\n"
            "# Table: sales_payment\n[\n(id:INTEGER, Primary Key),\n(payment_type_id:INTEGER),\n(amount:DECIMAL(9,2)),\n"
            "(paid_at:TIMESTAMP)\n]\n"
            "〖Foreign keys〗\npurchase_invoice.supplier_id=supplier.id\n"
            "purchase_payment.purchase_invoice_id=purchase_invoice.id\npurchase_payment.payment_type_id=payment_type.id\n"
            "sales_payment.payment_type_id=payment_type.id" + extra_fk)


def req(metrics, dim="supplier", **kw):
    return {"intent": "aggregate", "comparison": None, "conditions": [], "filters": [], "dimensions": [dim],
            "group_by": [dim], "metrics": metrics, "order_by": [], "limit": None,
            "time": {"concept": "date", "start": "2031-01-01", "end_exclusive": "2031-04-01", "grain": None}, **kw}


MET = ["purchase_invoiced_total", "purchase_payment_count"]
EVID = "Output columns, in this order: supplier_id, business_name, purchase_invoiced_total, purchase_payment_count."
NAIVE = ("SELECT s.id AS supplier_id, s.business_name, SUM(pi.total_amount) AS purchase_invoiced_total, "
         "COUNT(pp.id) AS purchase_payment_count FROM purchase_invoice pi JOIN supplier s ON s.id = pi.supplier_id "
         "LEFT JOIN purchase_payment pp ON pp.purchase_invoice_id = pi.id WHERE pi.issued_at >= DATE '2031-01-01' "
         "AND pi.issued_at < DATE '2031-04-01' GROUP BY s.id, s.business_name;")


def test_two_routes_planned_with_same_key_and_own_date_columns():
    p = pl.plan(req(MET), schema(), EVID, NAIVE)
    assert p["estado"] == "PLANIFICADO", p["motivo"]
    sql = p["sql"]
    r1, r2 = sql.split("route_1 AS (")[1].split("), route_2")[0], sql.split("route_2 AS (")[1].split("), route_keys")[0]
    assert "FROM purchase_invoice AS t0 WHERE" in r1 and "t0.issued_at >= DATE '2031-01-01'" in r1
    assert "GROUP BY t0.supplier_id" in r1 and "purchase_payment" not in r1
    assert "JOIN purchase_invoice AS t1 ON t1.id = t0.purchase_invoice_id" in r2
    assert "t0.paid_at >= TIMESTAMP '2031-01-01 00:00:00'" in r2 and "GROUP BY t1.supplier_id" in r2
    assert "issued_at" not in r2  # el pago se filtra por su propia fecha, no por la de la factura
    ast = ev.validate_sql(sql)[0]
    assert [e.alias_or_name for e in ast.expressions] == ["supplier_id", "business_name"] + MET
    assert "COALESCE(route_1.purchase_invoiced_total, 0)" in sql and "COALESCE(route_2.purchase_payment_count, 0)" in sql


def test_metric_order_and_direct_routes_with_projection_from_v21():
    met = ["purchase_payments_total", "sales_payment_count"]
    pred = ("SELECT pt.id AS payment_type_id, pt.name, SUM(pp.amount) AS purchase_payments_total, COUNT(sp.id) AS "
            "sales_payment_count FROM payment_type pt JOIN purchase_payment pp ON pp.payment_type_id = pt.id JOIN "
            "sales_payment sp ON sp.payment_type_id = pt.id GROUP BY pt.id, pt.name;")
    p = pl.plan(req(met, "payment_type"), schema(), "", pred)  # sin frase de salida: proyección del propio v2.1
    assert p["estado"] == "PLANIFICADO" and p["motivo"].endswith("proyeccion_v21")
    assert [e.alias_or_name for e in ev.validate_sql(p["sql"])[0].expressions] == ["payment_type_id", "name"] + met
    assert "GROUP BY t0.payment_type_id" in p["sql"] and " JOIN purchase_invoice" not in p["sql"]


@pytest.mark.parametrize("request_, schema_, evidence, motivo", [
    (req(MET, filters=[{"field": "amount", "operator": "gt", "value": 5}]), schema(), EVID, "no aplica"),
    (req(["purchase_invoice_count", "purchase_invoiced_total"]), schema(), EVID, "1 tabla"),
    (req(["purchase_invoiced_total", "average_purchase_unit_price"]), schema(), EVID, "SUM/COUNT"),
    (req(["purchase_invoiced_total", "purchase_payment_count", "sales_payment_count"]), schema(), EVID, "3 tabla"),
    (req(MET), schema("\npurchase_invoice.alt_supplier_id=supplier.id"), EVID, "2 rutas más cortas"),
    (req(MET), schema(), EVID.replace("business_name", "ruc"), "no pertenece"),
    (req(MET, group_by=[]), schema(), EVID, "única dimensión"),
    (req(MET, time={"concept": "purchase_invoice_date", "start": "2031-01-01", "end_exclusive": "2031-02-01",
                    "grain": None}), schema(), EVID, "concepto específico"),
    (req(MET, dim="vendor"), schema(), EVID, "no es una tabla"),
    (req(MET, order_by=[{"field": "issued_at", "direction": "asc"}]), schema(), EVID, "order_by"),
])
def test_ambiguous_or_out_of_scope_keeps_v21(request_, schema_, evidence, motivo):
    p = pl.plan(request_, schema_, evidence, NAIVE)
    assert p["estado"] == "SIN_CAMBIO" and p["sql"] is None and motivo in p["motivo"], p["motivo"]


def test_v21_sql_already_split_by_route_is_kept():
    split = ("WITH a AS (SELECT pi.supplier_id AS k, SUM(pi.total_amount) AS purchase_invoiced_total FROM purchase_invoice pi "
             "GROUP BY 1), b AS (SELECT pi.supplier_id AS k, COUNT(pp.id) AS purchase_payment_count FROM purchase_payment pp "
             "JOIN purchase_invoice pi ON pi.id = pp.purchase_invoice_id GROUP BY 1) SELECT s.id AS supplier_id, "
             "s.business_name, a.purchase_invoiced_total, b.purchase_payment_count FROM a FULL JOIN b ON b.k = a.k "
             "JOIN supplier s ON s.id = COALESCE(a.k, b.k);")
    assert pl.plan(req(MET), schema(), EVID, split)["motivo"] == "v2.1 ya agrega cada ruta por separado"
    assert pl.plan(req(MET), schema(), EVID, "SELECT FROM (")["estado"] == "PLANIFICADO"  # inválido → se planifica


def test_shortest_unique_path_only_follows_child_to_parent():
    _, fks = parse_mschema(schema())
    assert pl.shortest_fk_paths(fks, "purchase_payment", "supplier") == [
        [("purchase_payment", "purchase_invoice_id", "purchase_invoice", "id"),
         ("purchase_invoice", "supplier_id", "supplier", "id")]]
    assert pl.shortest_fk_paths(fks, "supplier", "purchase_invoice") == []  # padre→hijo multiplicaría filas


def test_component_never_reads_gold_or_fixtures(tmp_path):
    rec = tmp_path / "r.jsonl"
    rec.write_text('{"id": "X", "request": {}, "db_schema": "s", "evidence": "e", "sql": "GOLD", "fixtures": [1]}\n')
    assert pl.load_cases(rec) == [{"id": "X", "request": {}, "db_schema": "s", "evidence": "e"}]


@pg
def test_pg_plan_removes_row_multiplication_on_synthetic_data():
    tables, fks = parse_mschema(schema())
    data = {"supplier": [{"id": 1, "business_name": "Alfa"}, {"id": 2, "business_name": "Beta"},
                         {"id": 3, "business_name": "Gama"}],
            "payment_type": [{"id": 1, "name": "cash"}],
            # Alfa: 2 facturas en el periodo (100 + 50); la primera tiene 3 pagos en el periodo.
            # Beta: factura fuera del periodo, con 1 pago dentro → facturado 0, pagos 1. Gama: sin actividad.
            "purchase_invoice": [{"id": 1, "supplier_id": 1, "issued_at": "2031-02-01", "total_amount": "100.00"},
                                 {"id": 2, "supplier_id": 1, "issued_at": "2031-03-01", "total_amount": "50.00"},
                                 {"id": 3, "supplier_id": 2, "issued_at": "2030-12-20", "total_amount": "70.00"}],
            "purchase_payment": [{"id": i, "purchase_invoice_id": 1, "payment_type_id": 1, "amount": "10.00",
                                  "paid_at": "2031-02-10 09:00:00"} for i in (1, 2, 3)]
                                + [{"id": 4, "purchase_invoice_id": 3, "payment_type_id": 1, "amount": "70.00",
                                    "paid_at": "2031-01-15 12:00:00"}]}
    sql = pl.plan(req(MET), schema(), EVID, NAIVE)["sql"]
    with ev.IsolatedExecutor(DSN) as ex:
        ex.setup(tables, fks)
        ex.load(ev._fixture_data(tables, fks, data))
        cols, rows, _ = ex.query(sql)
        naive = ex.query(NAIVE)[1]
    assert cols == ["supplier_id", "business_name"] + MET
    assert sorted((r[0], r[1], float(r[2]), r[3]) for r in rows) == [(1, "Alfa", 150.0, 3), (2, "Beta", 0.0, 1)]
    assert sorted((r[0], float(r[2]), r[3]) for r in naive) == [(1, 350.0, 3)]  # el JOIN único multiplica y pierde Beta


def test_count_distinct_metric_through_two_hop_route():
    sch = schema("\njournal_entry.purchase_invoice_id=purchase_invoice.id").replace(
        "〖Foreign keys〗", "# Table: journal_entry\n[\n(id:INTEGER, Primary Key),\n(purchase_invoice_id:INTEGER),\n"
                          "(entry_date:DATE)\n]\n〖Foreign keys〗")
    met = ["purchase_payments_total", "journal_entry_count"]
    pred = ("SELECT s.id AS supplier_id, s.business_name, SUM(pp.amount) AS purchase_payments_total, "
            "COUNT(DISTINCT je.id) AS journal_entry_count FROM supplier s JOIN purchase_invoice pi ON pi.supplier_id = s.id "
            "JOIN purchase_payment pp ON pp.purchase_invoice_id = pi.id JOIN journal_entry je ON je.purchase_invoice_id = pi.id "
            "GROUP BY s.id, s.business_name;")
    p = pl.plan(req(met), sch, "", pred)
    assert p["estado"] == "PLANIFICADO", p["motivo"]
    r2 = p["sql"].split("route_2 AS (")[1].split("), route_keys")[0]
    assert r2.startswith("SELECT t1.supplier_id AS route_key, COUNT(DISTINCT t0.id) AS journal_entry_count FROM journal_entry AS t0")
    assert "t0.entry_date >= DATE '2031-01-01'" in r2 and "paid_at" not in r2


def test_aggregate_over_undefined_alias_is_not_treated_as_split():
    broken = ("SELECT s.id AS supplier_id, s.business_name, SUM(pi.total_amount) AS purchase_invoiced_total, "
              "COUNT(pp.id) AS purchase_payment_count FROM purchase_invoice pi JOIN supplier s ON s.id = pi.supplier_id "
              "GROUP BY s.id, s.business_name;")  # pp nunca se une: PostgreSQL daría 42P01
    assert pl.plan(req(MET), schema(), EVID, broken)["estado"] == "PLANIFICADO"
