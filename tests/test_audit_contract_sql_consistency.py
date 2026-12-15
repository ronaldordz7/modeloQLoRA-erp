"""Pruebas del auditor contrato JSON <-> SQL Gold con casos sintéticos (sin datos reales ni BD)."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from data.audit_contract_sql_consistency import (  # noqa: E402
    AMBIGUO, CORRECTO, ERROR, REVISION, Case, audit_case, load_catalogs, parse_schema, read_jsonl, suggest,
)

SCHEMA = parse_schema("""〖Schema〗
# Table: supply
[
(id:INTEGER, Primary Key),
(name:VARCHAR(50)),
(type:supply_type),
(unit_of_measure:VARCHAR(10)),
(current_stock:DECIMAL(10,2)),
(minimum_stock:DECIMAL(10,2))
]
# Table: sales_payment
[
(id:INTEGER, Primary Key),
(sales_invoice_id:INTEGER),
(amount:DECIMAL(7,2)),
(paid_at:TIMESTAMP)
]
# Table: purchase_order_item
[
(id:INTEGER, Primary Key),
(supply_id:INTEGER),
(quantity_ordered:DECIMAL(10,2)),
(quantity_received:DECIMAL(10,2), Nullable),
(unit_price:DECIMAL(10,2))
]
# Table: journal_entry
[
(id:INTEGER, Primary Key),
(entry_date:DATE),
(book:VARCHAR(60))
]
# Table: journal_entry_detail
[
(id:INTEGER, Primary Key),
(entry_id:INTEGER),
(account_id:INTEGER),
(debit:DECIMAL(12,2)),
(credit:DECIMAL(12,2))
]
# Table: customer
[
(id:INTEGER, Primary Key),
(first_name:VARCHAR(50)),
(last_name:VARCHAR(50))
]
""")

BASE = {"comparison": None, "conditions": [], "dimensions": [], "filters": [], "group_by": [], "limit": None,
        "order_by": [], "time": None, "domain": "x", "intent": "aggregate", "subject": "supply", "metrics": []}
SEPT = {"concept": "sales_payment_date", "start": "2026-09-01", "end_exclusive": "2026-10-01", "grain": None}
PAY_OK = ("SELECT COALESCE(SUM(sp.amount), 0) AS sales_payments_total FROM sales_payment AS sp "
          "WHERE sp.paid_at >= TIMESTAMP '2026-09-01 00:00:00' AND sp.paid_at < TIMESTAMP '2026-10-01 00:00:00';")
ZERO_EV = "Sales money received is stored in sales_payment.amount. Return 0 when no rows match."


@pytest.fixture(scope="module")
def cat():
    return load_catalogs()


def case(sql, evidence="", **req):
    return Case("T-1", "test", "T-1", "test", {**BASE, **req}, evidence, SCHEMA, sql)


def rules(findings, clas=None):
    return {f.rule for f in findings if clas is None or f.clasificacion == clas}


def pay_req(**kw):
    return dict(intent="aggregate", subject="sales_payment", metrics=["sales_payments_total"], time=SEPT, **kw)


# ---------------------------------------------------------------- casos correctos

def test_scalar_total_correct_has_no_errors(cat):
    fs = audit_case(case(PAY_OK, ZERO_EV, **pay_req()), cat)
    assert not rules(fs, ERROR) and not rules(fs, REVISION) and not rules(fs, AMBIGUO), fs


def test_dimension_identity_and_requested_order_are_correct(cat):
    sql = ("SELECT s.id, s.name, s.unit_of_measure, s.current_stock, s.minimum_stock FROM supply AS s "
           "WHERE s.current_stock <= s.minimum_stock ORDER BY s.current_stock ASC;")
    fs = audit_case(case(sql, "", intent="list", metrics=["current_stock", "minimum_stock"], dimensions=["supply"],
                         conditions=["low_stock"], order_by=[{"field": "current_stock", "direction": "asc"}]), cat)
    assert rules(fs) == set(), fs


def test_scalar_dimension_order_is_exact(cat):
    sql = ("SELECT je.book, SUM(jed.debit) AS total_debit FROM journal_entry AS je JOIN journal_entry_detail AS "
           "jed ON jed.entry_id = je.id GROUP BY je.book ORDER BY je.book ASC;")
    fs = audit_case(case(sql, "", subject="journal_entry", metrics=["total_debit"], dimensions=["book"],
                         group_by=["book"], order_by=[{"field": "book", "direction": "asc"}]), cat)
    assert "R02_ORDER_NO_COINCIDE" not in rules(fs), fs


def test_contains_filter_with_ilike_is_correct(cat):
    sql = "SELECT s.id, s.name, s.unit_of_measure, s.current_stock FROM supply AS s WHERE s.name ILIKE '%arroz%';"
    fs = audit_case(case(sql, "", intent="detail", metrics=["current_stock"], dimensions=["supply"],
                         filters=[{"field": "supply_name", "operator": "contains", "value": "arroz"}]), cat)
    assert not rules(fs, ERROR) and "R13_FILTRO" not in rules(fs), fs


def test_alias_without_as_is_style_only(cat):
    sql = PAY_OK.replace("sales_payment AS sp", "sales_payment sp")
    fs = audit_case(case(sql, ZERO_EV, **pay_req()), cat)
    assert rules(fs) == {"R16_ESTILO_ALIAS"}
    assert all(f.clasificacion == CORRECTO and f.naturaleza == "ESTILO" for f in fs)


def test_per_entity_value_without_sum_is_not_flagged(cat):
    sql = ("SELECT c.id, c.first_name, c.last_name, SUM(sp.amount) AS sales_payments_total FROM customer AS c "
           "JOIN sales_payment AS sp ON sp.sales_invoice_id = c.id GROUP BY c.id, c.first_name, c.last_name;")
    fs = audit_case(case(sql, "", subject="customer", metrics=["sales_payments_total"], dimensions=["customer"],
                         group_by=["customer"]), cat)
    assert "R09_AGREGACION" not in rules(fs) and "R08_COLUMNA_NO_JUSTIFICADA" not in rules(fs), fs


# ---------------------------------------------------------------- contrato ambiguo (no errores)

def test_unrequested_order_by_is_ambiguous_not_error(cat):
    sql = "SELECT s.id, s.name, s.unit_of_measure, s.current_stock FROM supply AS s ORDER BY s.name;"
    fs = audit_case(case(sql, "", intent="list", metrics=["current_stock"], dimensions=["supply"]), cat)
    f = [x for x in fs if x.rule == "R01_ORDER_NO_SOLICITADO"]
    assert f and f[0].clasificacion == AMBIGUO and not rules(fs, ERROR)


def test_order_justified_by_evidence_is_correct(cat):
    sql = "SELECT s.id, s.name, s.unit_of_measure, s.current_stock FROM supply AS s ORDER BY s.name;"
    fs = audit_case(case(sql, "Sort supplies alphabetically.", intent="list", metrics=["current_stock"],
                         dimensions=["supply"]), cat)
    assert [x.clasificacion for x in fs if x.rule == "R01_ORDER_NO_SOLICITADO"] == [CORRECTO]


def test_extra_dimension_attribute_and_tiebreak_are_ambiguous(cat):
    sql = ("SELECT s.id, s.name, s.type, s.current_stock FROM supply AS s "
           "ORDER BY s.current_stock ASC, s.name ASC;")
    fs = audit_case(case(sql, "", intent="list", metrics=["current_stock"], dimensions=["supply"],
                         order_by=[{"field": "current_stock", "direction": "asc"}]), cat)
    assert {"R08_COLUMNA_NO_JUSTIFICADA", "R04_ORDER_DESEMPATE"} <= rules(fs, AMBIGUO)
    assert not rules(fs, ERROR)


def test_coalesce_without_rule_is_ambiguous(cat):
    fs = audit_case(case(PAY_OK, "Sales money received is stored in sales_payment.amount.", **pay_req()), cat)
    assert "R10_COALESCE" in rules(fs, AMBIGUO)


def test_unknown_condition_is_ambiguous(cat):
    sql = "SELECT s.id, s.name, s.unit_of_measure FROM supply AS s WHERE s.current_stock < 3;"
    fs = audit_case(case(sql, "", intent="list", dimensions=["supply"], conditions=["almost_empty"]), cat)
    assert "R14_CONDICION" in rules(fs, AMBIGUO)


# ---------------------------------------------------------------- errores confirmados

def test_reserved_table_alias_is_error(cat):
    sql = PAY_OK.replace("AS sp", "AS is").replace("sp.", "is.")
    fs = audit_case(case(sql, ZERO_EV, **pay_req()), cat)
    assert "R15_ALIAS_RESERVADO" in rules(fs, ERROR) or "R19_PARSE" in rules(fs, ERROR)


def test_wrong_direction_and_missing_order_are_errors(cat):
    req = dict(intent="list", metrics=["current_stock"], dimensions=["supply"],
               order_by=[{"field": "current_stock", "direction": "desc"}])
    wrong = "SELECT s.id, s.name, s.unit_of_measure, s.current_stock FROM supply AS s ORDER BY s.current_stock ASC;"
    absent = "SELECT s.id, s.name, s.unit_of_measure, s.current_stock FROM supply AS s;"
    assert "R02_ORDER_NO_COINCIDE" in rules(audit_case(case(wrong, "", **req), cat), ERROR)
    assert "R03_ORDER_AUSENTE" in rules(audit_case(case(absent, "", **req), cat), ERROR)


def test_limit_missing_or_unrequested_is_error(cat):
    base = "SELECT s.id, s.name, s.unit_of_measure, s.current_stock FROM supply AS s ORDER BY s.current_stock DESC"
    req = dict(intent="ranking", metrics=["current_stock"], dimensions=["supply"],
               order_by=[{"field": "current_stock", "direction": "desc"}])
    assert "R06_LIMIT" in rules(audit_case(case(base + ";", "", limit=5, **req), cat), ERROR)
    assert "R06_LIMIT" in rules(audit_case(case(base + " LIMIT 5;", "", **req), cat), ERROR)


def test_missing_metric_is_projection_error(cat):
    sql = PAY_OK.replace("AS sales_payments_total", "AS total")
    fs = audit_case(case(sql, ZERO_EV, **pay_req()), cat)
    assert "R07_METRICA_NO_PROYECTADA" in rules(fs, ERROR)


def test_contradictory_aggregation_is_error(cat):
    sql = PAY_OK.replace("COALESCE(SUM(sp.amount), 0)", "COUNT(sp.id)")
    fs = audit_case(case(sql, "", **pay_req()), cat)
    assert "R09_AGREGACION" in rules(fs, ERROR)


def test_coalesce_rules_from_evidence(cat):
    no_coalesce = PAY_OK.replace("COALESCE(SUM(sp.amount), 0)", "SUM(sp.amount)")
    assert "R10_COALESCE" in rules(audit_case(case(no_coalesce, ZERO_EV, **pay_req()), cat), ERROR)
    forbid = "PostgreSQL SUM ignores NULL values; NULL is not interpreted as zero by this rule."
    assert "R10_COALESCE" in rules(audit_case(case(PAY_OK, forbid, **pay_req()), cat), ERROR)


def test_unrelated_column_is_error(cat):
    sql = ("SELECT s.id, s.name, s.unit_of_measure, s.current_stock, sp.amount AS stray FROM supply AS s "
           "JOIN sales_payment AS sp ON sp.id = s.id;")
    fs = audit_case(case(sql, "", intent="list", metrics=["current_stock"], dimensions=["supply"]), cat)
    assert "R08_COLUMNA_NO_JUSTIFICADA" in rules(fs, ERROR)


def test_subject_attribute_requires_review(cat):
    sql = ("SELECT poi.id, s.id AS supply_id, s.name, s.unit_of_measure, poi.quantity_ordered AS ordered_quantity, "
           "poi.unit_price FROM purchase_order_item AS poi JOIN supply AS s ON s.id = poi.supply_id;")
    fs = audit_case(case(sql, "", intent="list", subject="purchase_order_item", metrics=["ordered_quantity"],
                         dimensions=["supply"]), cat)
    assert [f.clasificacion for f in fs if f.meta.get("column") == "unit_price"] == [REVISION]


@pytest.mark.parametrize("bad", [
    PAY_OK.replace(" AND sp.paid_at < TIMESTAMP '2026-10-01 00:00:00'", ""),            # falta fin
    PAY_OK.replace("sp.paid_at < TIMESTAMP", "sp.paid_at <= TIMESTAMP"),                # fin cerrado
    PAY_OK.replace("2026-09-01", "2026-08-01"),                                         # período distinto
])
def test_time_window_errors(cat, bad):
    assert "R12_TIEMPO" in rules(audit_case(case(bad, ZERO_EV, **pay_req()), cat), ERROR)


def test_dates_without_time_in_contract_is_error(cat):
    req = pay_req()
    req["time"] = None
    assert "R12_TIEMPO" in rules(audit_case(case(PAY_OK, ZERO_EV, **req), cat), ERROR)


def test_time_on_wrong_column_is_error(cat):
    sql = ("SELECT COUNT(je.id) AS journal_entry_count FROM journal_entry AS je JOIN sales_payment AS sp "
           "ON sp.id = je.id WHERE sp.paid_at >= DATE '2026-09-01' AND sp.paid_at < DATE '2026-10-01';")
    t = {"concept": "journal_entry_date", "start": "2026-09-01", "end_exclusive": "2026-10-01", "grain": None}
    fs = audit_case(case(sql, "", subject="journal_entry", metrics=["journal_entry_count"], time=t), cat)
    assert "R12_TIEMPO" in rules(fs, ERROR)


def test_filter_and_condition_errors(cat):
    sql = "SELECT s.id, s.name, s.unit_of_measure, s.current_stock FROM supply AS s WHERE s.current_stock < 7;"
    fs = audit_case(case(sql, "", intent="list", metrics=["current_stock"], dimensions=["supply"],
                         filters=[{"field": "current_stock", "operator": "lte", "value": 5}]), cat)
    assert "R13_FILTRO" in rules(fs, ERROR)
    fs = audit_case(case(sql, "", intent="list", metrics=["current_stock"], dimensions=["supply"],
                         conditions=["low_stock"]), cat)
    assert "R14_CONDICION" in rules(fs, ERROR)


def test_requested_group_by_missing_is_error(cat):
    sql = "SELECT SUM(jed.debit) AS total_debit FROM journal_entry_detail AS jed;"
    fs = audit_case(case(sql, "", subject="journal_entry", metrics=["total_debit"], dimensions=["book"],
                         group_by=["book"]), cat)
    assert "R11_GROUP_BY" in rules(fs, ERROR)


def test_unparseable_sql_is_error(cat):
    assert "R19_PARSE" in rules(audit_case(case("SELECT FROM WHERE (", ""), cat), ERROR)


# ---------------------------------------------------------------- correcciones sugeridas y salvaguardas

def test_suggestion_removes_unrequested_order_and_keeps_literals(cat):
    sql = ("SELECT s.id, s.name, s.unit_of_measure, s.current_stock FROM supply AS s "
           "WHERE s.current_stock <= s.minimum_stock ORDER BY s.name;")
    c = case(sql, "", intent="list", metrics=["current_stock"], dimensions=["supply"], conditions=["low_stock"])
    s = suggest(c, audit_case(c, cat), cat)
    assert s["estado"] == "PROPUESTA_NO_APLICADA"
    assert "ORDER BY" not in s["sql_sugerido"].upper()
    assert s["reauditoria"]["errores_nuevos"] == []
    c2 = case(PAY_OK.replace(";", " ORDER BY 1;"), ZERO_EV, **pay_req())
    s2 = suggest(c2, audit_case(c2, cat), cat)
    assert "TIMESTAMP '2026-09-01 00:00:00'" in s2["sql_sugerido"] and "CAST(" not in s2["sql_sugerido"]


def test_suggestion_keeps_order_when_limit_present(cat):
    sql = ("SELECT s.id, s.name, s.unit_of_measure, s.current_stock FROM supply AS s "
           "ORDER BY s.current_stock DESC, s.name ASC LIMIT 3;")
    c = case(sql, "", intent="ranking", metrics=["current_stock"], dimensions=["supply"], limit=3,
             order_by=[{"field": "current_stock", "direction": "desc"}])
    s = suggest(c, audit_case(c, cat), cat)
    assert s is None or "ORDER BY" in s["sql_sugerido"].upper()


def test_frozen_sets_cannot_be_read(tmp_path):
    for name in ("test_7_frozen.jsonl", "validation_xiyansql.jsonl", "legacy_test_7_frozen.jsonl"):
        p = tmp_path / name
        p.write_text("{}\n", encoding="utf-8")
        with pytest.raises(RuntimeError):
            read_jsonl(p)
