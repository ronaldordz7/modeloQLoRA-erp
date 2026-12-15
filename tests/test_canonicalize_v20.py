"""Pruebas de la Fase 2: transformaciones canónicas y auditoría estructural (sintéticas, sin BD)."""
import sys
from pathlib import Path

import pytest
import sqlglot

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from data.audit_contract_sql_consistency import Case, load_catalogs  # noqa: E402
from data.audit_structural_proposals_v20 import cte_analysis, skeleton  # noqa: E402
from data.build_v20_reviewed_proposal import rebuild_prompt, serialize_request  # noqa: E402
from data.canonicalize_v20 import CANONICO, EXCLUIDO, PENDIENTE, invariant_check, plan_case, render  # noqa: E402
from test_audit_contract_sql_consistency import BASE, SCHEMA  # noqa: E402


@pytest.fixture(scope="module")
def cat():
    return load_catalogs()


def case(sql, evidence="", cid="T-1", **req):
    return Case(cid, "test", cid, "test", {**BASE, **req}, evidence, SCHEMA, sql)


SUPPLY_LIST = dict(intent="list", metrics=["current_stock"], dimensions=["supply"])


def test_unrequested_order_removed_safely(cat):
    p = plan_case(case("SELECT s.id, s.name, s.unit_of_measure, s.current_stock FROM supply s ORDER BY s.name;",
                       **SUPPLY_LIST), cat)
    assert p.bucket == CANONICO and p.tipo_cambio == "ORDEN_PRESENTACION"
    assert "ORDER BY" not in p.sql_propuesto and "supply AS s" in p.sql_propuesto


def test_order_with_limit_is_not_removed(cat):
    sql = ("SELECT s.id, s.name, s.unit_of_measure, s.current_stock FROM supply AS s "
           "ORDER BY s.current_stock DESC LIMIT 3;")
    p = plan_case(case(sql, intent="ranking", metrics=["current_stock"], dimensions=["supply"], limit=3), cat)
    assert p.bucket == PENDIENTE and "ORDER BY" in p.sql_propuesto
    assert any(x.policy == "P-ORD-1" and x.tipo_potencial == "CONTRATO" for x in p.pending)


def test_timeseries_order_is_an_exception(cat):
    sql = ("SELECT je.entry_date, SUM(jed.debit) AS total_debit FROM journal_entry AS je JOIN journal_entry_detail "
           "AS jed ON jed.entry_id = je.id GROUP BY je.entry_date ORDER BY je.entry_date;")
    p = plan_case(case(sql, intent="timeseries", subject="journal_entry", metrics=["total_debit"]), cat)
    assert p.bucket == PENDIENTE and "ORDER BY" in p.sql_propuesto


def test_tiebreak_removed_without_limit_kept_pending_with_limit(cat):
    base = "SELECT s.id, s.name, s.unit_of_measure, s.current_stock FROM supply AS s ORDER BY s.current_stock DESC, s.name"
    ob = [{"field": "current_stock", "direction": "desc"}]
    p = plan_case(case(base + ";", **SUPPLY_LIST, order_by=ob), cat)
    assert p.bucket == CANONICO and p.sql_propuesto.endswith("ORDER BY s.current_stock DESC;")
    p = plan_case(case(base + " LIMIT 3;", intent="ranking", metrics=["current_stock"], dimensions=["supply"],
                       order_by=ob, limit=3), cat)
    assert any(x.policy == "P-ORD-2" and x.tipo_potencial == "SEMANTICA" for x in p.pending)


def test_pk_tiebreak_with_limit_is_documented_policy(cat):
    sql = ("SELECT s.id, s.name, s.unit_of_measure, s.current_stock FROM supply AS s "
           "ORDER BY s.current_stock DESC, s.id LIMIT 3;")
    p = plan_case(case(sql, intent="ranking", metrics=["current_stock"], dimensions=["supply"], limit=3,
                       order_by=[{"field": "current_stock", "direction": "desc"}]), cat)
    assert not any(x.policy == "P-ORD-2" for x in p.pending)


def test_nulls_clause_removed_only_when_provably_not_null(cat):
    req = dict(intent="aggregate", subject="purchase_order_item", metrics=["received_quantity"],
               dimensions=["supply"], group_by=["supply"], order_by=[{"field": "received_quantity", "direction": "desc"}])
    sql = ("SELECT s.id AS supply_id, s.name, s.unit_of_measure, SUM(poi.quantity_received) AS received_quantity "
           "FROM purchase_order_item AS poi JOIN supply AS s ON s.id = poi.supply_id {w}"
           "GROUP BY s.id, s.name, s.unit_of_measure ORDER BY received_quantity DESC NULLS LAST;")
    safe = plan_case(case(sql.format(w="WHERE poi.quantity_received IS NOT NULL "), **req), cat)
    assert "NULLS" not in safe.sql_propuesto and "IS NOT NULL" in safe.sql_propuesto
    unsafe = plan_case(case(sql.format(w=""), **req), cat)
    assert "NULLS LAST" in unsafe.sql_propuesto and any(x.policy == "P-ORD-3" for x in unsafe.pending)


def test_dimension_attribute_removed_with_functional_dependency(cat):
    sql = ("SELECT s.id, s.name, s.type, s.unit_of_measure, SUM(poi.quantity_ordered) AS ordered_quantity "
           "FROM purchase_order_item AS poi JOIN supply AS s ON s.id = poi.supply_id "
           "GROUP BY s.id, s.name, s.type, s.unit_of_measure;")
    p = plan_case(case(sql, subject="purchase_order_item", metrics=["ordered_quantity"], dimensions=["supply"],
                       group_by=["supply"]), cat)
    assert p.tipo_cambio == "ESQUEMA_SALIDA" and "s.type" not in p.sql_propuesto and p.invariantes_ok


def test_dimension_attribute_in_group_without_pk_is_blocked(cat):
    sql = ("SELECT s.name, s.type, SUM(poi.quantity_ordered) AS ordered_quantity FROM purchase_order_item AS poi "
           "JOIN supply AS s ON s.id = poi.supply_id GROUP BY s.name, s.type;")
    p = plan_case(case(sql, subject="purchase_order_item", metrics=["ordered_quantity"], dimensions=["supply"],
                       group_by=["supply"]), cat)
    assert "s.type" in p.sql_propuesto and p.bucket == PENDIENTE


def test_coalesce_never_touched_automatically(cat):
    sql = ("SELECT COALESCE(SUM(sp.amount), 0) AS sales_payments_total FROM sales_payment AS sp "
           "WHERE sp.paid_at >= TIMESTAMP '2026-09-01 00:00:00' AND sp.paid_at < TIMESTAMP '2026-10-01 00:00:00';")
    t = {"concept": "sales_payment_date", "start": "2026-09-01", "end_exclusive": "2026-10-01", "grain": None}
    p = plan_case(case(sql, subject="sales_payment", metrics=["sales_payments_total"], time=t), cat)
    assert "COALESCE" in p.sql_propuesto and any(x.policy == "P-NULL" for x in p.pending)


def test_undeclared_order_field_excludes_case(cat):
    sql = "SELECT s.id, s.name, s.unit_of_measure, s.current_stock FROM supply AS s ORDER BY s.current_stock DESC;"
    p = plan_case(case(sql, **SUPPLY_LIST, order_by=[{"field": "stock_level", "direction": "desc"}]), cat)
    assert p.bucket == EXCLUIDO


def test_saldo_output_contract_overrides_dimension_catalog(cat):
    sql = ("SELECT aa.code AS account_code, aa.type AS account_type, SUM(jed.debit) AS total_debit, "
           "SUM(jed.credit) AS total_credit FROM journal_entry_detail AS jed JOIN journal_entry AS je ON je.id = "
           "jed.entry_id JOIN accounting_account AS aa ON aa.id = jed.account_id GROUP BY aa.id, aa.code, aa.type;")
    req = dict(subject="accounting_account", metrics=["total_debit", "total_credit"],
               dimensions=["accounting_account", "account_type"], group_by=["accounting_account"])
    assert not any(x.policy.startswith("P-DIM") for x in plan_case(case(sql, cid="LB-V183-SALDO-X", **req),
                                                                  cat).pending)
    assert any(x.policy == "P-DIM" for x in plan_case(case(sql, cid="LB-GOLD-9999", **req), cat).pending)


def test_render_keeps_natural_forms():
    s = render(sqlglot.parse_one("SELECT DATE_TRUNC('day', x.t)::date FROM a x WHERE x.q IS NOT NULL "
                                 "AND x.d >= DATE '2026-01-01'", read="postgres"))
    assert "IS NOT NULL" in s and "DATE_TRUNC('day'" in s and "DATE '2026-01-01'" in s and "a AS x" in s


def test_invariant_check_detects_forbidden_changes():
    a = sqlglot.parse_one("SELECT x.a, x.b FROM t AS x WHERE x.a > 1 ORDER BY x.a", read="postgres")
    ok, _ = invariant_check(a, sqlglot.parse_one("SELECT x.a, x.b FROM t AS x WHERE x.a > 1", read="postgres"),
                            {"order"})
    assert ok
    ok, det = invariant_check(a, sqlglot.parse_one("SELECT x.a, x.b FROM t AS x WHERE x.a > 2", read="postgres"),
                              {"order"})
    assert not ok and "where" in det
    ok, det = invariant_check(a, sqlglot.parse_one("SELECT x.b, x.a FROM t AS x WHERE x.a > 1 ORDER BY x.a",
                                                   read="postgres"), {"projection"})
    assert not ok and "projection" in det


def test_cte_classification_and_skeleton():
    inlinable = ("WITH r AS (SELECT d.account_id, d.debit FROM journal_entry_detail d) "
                 "SELECT r.account_id, SUM(r.debit) AS s FROM r GROUP BY r.account_id")
    having = ("WITH t AS (SELECT d.entry_id, SUM(d.debit) AS s FROM journal_entry_detail d GROUP BY d.entry_id) "
              "SELECT t.entry_id, t.s FROM t WHERE t.s > 0")
    independent = ("WITH a AS (SELECT SUM(x.v) AS s FROM x), b AS (SELECT SUM(y.v) AS s2 FROM y) "
                   "SELECT a.s, b.s2 FROM a CROSS JOIN b")
    assert cte_analysis(inlinable)[0]["clase"] == "INLINABLE_PREVIA_A_AGREGACION"
    assert cte_analysis(having)[0]["clase"] == "EQUIVALE_HAVING"
    assert all(c["necesaria"] for c in cte_analysis(independent))
    assert skeleton("SELECT p.a FROM t AS p WHERE p.a = 1") == skeleton("SELECT q.a FROM t q WHERE q.a = 7")


def test_prompt_rebuild_requires_two_exact_occurrences():
    old = {"b": 1, "a": None}
    new = {"b": 2, "a": None}
    s = serialize_request(old)
    prompt = f"x\n{s}\n\ny\n{s}\n\n```sql"
    out = rebuild_prompt(prompt, old, new)
    assert out.count(serialize_request(new)) == 2 and s not in out
    with pytest.raises(RuntimeError):
        rebuild_prompt(f"x\n{s}\n", old, new)
