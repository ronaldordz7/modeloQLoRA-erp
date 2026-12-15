"""Pruebas de la Fase 4 (sintéticas, sin BD)."""
import sys
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import sqlglot

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from data.audit_contract_sql_consistency import Case  # noqa: E402
from data.canonicalize_v20 import norm  # noqa: E402
from data.leakage_audit_v20 import pattern  # noqa: E402
from data.phase4_v20 import (  # noqa: E402
    APROBADA, BLOQUEADA, PROPUESTA, audit4, edit_add_columns, edit_alias, edit_pk_tiebreak, edit_remove_nulls,
    load_catalogs_phase4, resolve, saldo_fixture,
)
from data.validate_benchmark_dev_v2 import BLUEPRINT, SQL_HINT, SQL_HINT_UPPER, scale_quotas, structure_tags  # noqa
from evaluation.pg_equivalence.assertions import check_expected, fill_rows  # noqa: E402
from evaluation.pg_equivalence.compare import compare_detailed, scenario_ok  # noqa: E402
from evaluation.pg_equivalence.schema import merge_schemas  # noqa: E402
from test_audit_contract_sql_consistency import BASE, SCHEMA  # noqa: E402


@pytest.fixture(scope="module")
def c4():
    return load_catalogs_phase4()


def case(sql, cid="LB-GOLD-9999", **req):
    return Case(cid, "t", cid, "t", {**BASE, **req}, "", SCHEMA, sql)


NN = {"sales_payment.amount": False, "purchase_order_item.quantity_received": True,
      "journal_entry_detail.debit": False}

# ---------------------------------------------------------------- ediciones mínimas


def test_edit_add_columns_keeps_text_and_position():
    sql = "SELECT s.id AS supply_id, s.name, SUM(x.q) AS total FROM supply AS s JOIN x ON x.s = s.id GROUP BY s.id"
    out = edit_add_columns(sql, [("s", "unit_of_measure", None)], {"s": {"id", "name", "unit_of_measure"}})
    assert out == ("SELECT s.id AS supply_id, s.name, s.unit_of_measure, SUM(x.q) AS total FROM supply AS s "
                   "JOIN x ON x.s = s.id GROUP BY s.id;")


def test_edit_pk_tiebreak_and_alias_and_nulls():
    sql = "SELECT s.id, s.current_stock FROM supply s ORDER BY s.current_stock ASC, s.name ASC LIMIT 5"
    assert edit_pk_tiebreak(sql, 1, "s.id") == ("SELECT s.id, s.current_stock FROM supply s ORDER BY "
                                                "s.current_stock ASC, s.id ASC LIMIT 5;")
    assert edit_pk_tiebreak("SELECT a FROM t ORDER BY a", 1, "t.id") is None  # sin LIMIT
    assert edit_alias("SELECT jed.debit, jed.credit AS credit FROM journal_entry_detail jed",
                      {"jed.debit": "line_debit", "jed.credit": "line_credit"}) == \
        "SELECT jed.debit AS line_debit, jed.credit AS line_credit FROM journal_entry_detail jed;"
    assert edit_remove_nulls("SELECT a FROM t ORDER BY a DESC NULLS LAST, b") == "SELECT a FROM t ORDER BY a DESC, b;"


def test_edit_add_columns_with_cte_uses_outer_select():
    sql = ("WITH p AS (SELECT x.k, SUM(x.v) AS v FROM x GROUP BY x.k) SELECT si.id AS sales_invoice_id, p.v FROM "
           "sales_invoice si LEFT JOIN p ON p.k = si.id")
    out = edit_add_columns(sql, [("si", "series", None)], {"si": {"id", "series"}})
    assert "SELECT si.id AS sales_invoice_id, si.series, p.v FROM sales_invoice si" in out
    assert "SUM(x.v) AS v FROM x" in out


# ---------------------------------------------------------------- resolución por política

def test_ranking_without_pk_tiebreak_gets_proposal(c4):
    cat4, _, keys = c4
    sql = ("SELECT s.id, s.name, s.unit_of_measure, s.current_stock FROM supply AS s ORDER BY s.current_stock DESC "
           "LIMIT 3;")
    r = resolve(case(sql, intent="ranking", metrics=["current_stock"], dimensions=["supply"], limit=3,
                     order_by=[{"field": "current_stock", "direction": "desc"}]), cat4, keys, NN)
    assert any(i.policy == "P-ORD-2b" and i.estado == PROPUESTA for i in r.items)
    assert r.sql_final.endswith("ORDER BY s.current_stock DESC, s.id ASC LIMIT 3;") and r.ast_ok


def test_scalar_aggregate_identity_is_blocked(c4):
    cat4, _, keys = c4
    sql = "SELECT SUM(sp.amount) AS sales_payments_total FROM sales_payment AS sp JOIN customer AS c ON c.id = sp.id;"
    r = resolve(case(sql, metrics=["sales_payments_total"], dimensions=["customer"]), cat4, keys, NN)
    assert any(i.policy == "P-DIM" and i.estado == BLOQUEADA for i in r.items)
    assert r.sql_final is None


def test_identity_addition_proposed_when_pk_grouped(c4):
    cat4, _, keys = c4
    sql = ("SELECT c.id, c.first_name, c.last_name, SUM(sp.amount) AS sales_payments_total FROM sales_payment AS sp "
           "JOIN customer AS c ON c.id = sp.id GROUP BY c.id, c.first_name, c.last_name;")
    r = resolve(case(sql, metrics=["sales_payments_total"], dimensions=["customer"], group_by=["customer"]), cat4,
                keys, NN)
    assert any(i.policy == "P-DIM" and i.estado == PROPUESTA for i in r.items)
    assert "c.last_name, c.document_number, SUM" in r.sql_final and r.ast_ok


def test_timeseries_declares_order_in_contract(c4):
    cat4, _, keys = c4
    sql = ("SELECT je.entry_date AS journal_entry_date, COUNT(je.id) AS journal_entry_count FROM journal_entry AS je "
           "GROUP BY je.entry_date ORDER BY je.entry_date;")
    r = resolve(case(sql, intent="timeseries", subject="journal_entry", metrics=["journal_entry_count"],
                     dimensions=["journal_entry_date"], group_by=["journal_entry_date"]), cat4, keys, NN)
    assert r.request_candidato["order_by"] == [{"direction": "asc", "field": "journal_entry_date"}]
    assert r.sql_final is None


def test_null_policy_depends_on_column_nullability(c4):
    cat4, _, keys = c4
    sql = ("SELECT c.id, c.first_name, c.last_name, c.document_number, COALESCE(SUM(sp.amount), 0) AS "
           "sales_payments_total FROM customer AS c LEFT JOIN sales_payment AS sp ON sp.id = c.id GROUP BY c.id, "
           "c.first_name, c.last_name, c.document_number;")
    kw = dict(metrics=["sales_payments_total"], dimensions=["customer"], group_by=["customer"])
    r = resolve(case(sql, **kw), cat4, keys, NN)
    assert [i.estado for i in r.items if i.policy == "P-NULL"] == [PROPUESTA]
    r2 = resolve(case(sql, **kw), cat4, keys, {**NN, "sales_payment.amount": True})
    assert [i.estado for i in r2.items if i.policy == "P-NULL"] == [BLOQUEADA]


def test_approved_order_removal_is_minimal_edit(c4):
    cat4, _, keys = c4
    sql = "SELECT s.id, s.name, s.unit_of_measure, s.current_stock FROM supply s ORDER BY s.name;"
    r = resolve(case(sql, intent="list", metrics=["current_stock"], dimensions=["supply"]), cat4, keys, NN)
    assert [i.estado for i in r.items] == [APROBADA]
    assert r.sql_final == "SELECT s.id, s.name, s.unit_of_measure, s.current_stock FROM supply s;"


def test_audit4_accepts_pk_tiebreak_with_limit(c4):
    cat4, _, keys = c4
    sql = ("SELECT s.id, s.name, s.unit_of_measure, s.current_stock FROM supply AS s ORDER BY s.current_stock DESC, "
           "s.id ASC LIMIT 3;")
    c = case(sql, intent="ranking", metrics=["current_stock"], dimensions=["supply"], limit=3,
             order_by=[{"field": "current_stock", "direction": "desc"}])
    assert not [f for f in audit4(c, cat4, keys) if f.rule == "R04_ORDER_DESEMPATE"]


# ---------------------------------------------------------------- comparador y aserciones

def test_compare_detailed_ampliacion_and_renombrado():
    d = compare_detailed("ESQUEMA_AMPLIACION", ["id"], [(1,), (2,)], [23], ["id", "code"], [(2, "b"), (1, "a")],
                         [23, 25])
    assert d["esquema"] == "AMPLIACION_DEL_ORIGINAL" and scenario_ok("ESQUEMA_AMPLIACION", d)
    d = compare_detailed("RENOMBRADO", ["debit"], [(Decimal("1"),)], [1700], ["line_debit"], [(Decimal("1.0"),)],
                         [1700])
    assert d["esquema"] == "RENOMBRADO_POSICIONAL" and scenario_ok("RENOMBRADO", d)
    assert not scenario_ok("ESTILO", d)


def test_saldo_fixture_expected_respects_boundaries():
    fx, exp_rows = saldo_fixture({"filters": [{"field": "account_code", "value": "9999"}],
                                  "time": {"start": "2027-01-01", "end_exclusive": "2027-02-01"}})
    assert exp_rows == [("9999", "ACTIVO", Decimal("125.50"), Decimal("10.00"))]
    assert {e["entry_date"] for e in fx["journal_entry"]} >= {date(2027, 1, 1), date(2027, 2, 1)}


def test_fill_rows_requires_fk_and_fills_defaults():
    tables, fks = merge_schemas(["""〖Schema〗
# Table: supply
[
(id:INTEGER, Primary Key),
(name:VARCHAR(5)),
(note:VARCHAR(9), Nullable)
]
# Table: inventory_movement
[
(id:INTEGER, Primary Key),
(supply_id:INTEGER)
]
〖Foreign keys〗
inventory_movement.supply_id=supply.id
"""])
    rows = fill_rows(tables, fks, {"supply": [{"id": 1}]})
    assert rows["supply"][0] == {"id": 1, "name": "x", "note": None}
    with pytest.raises(ValueError):
        fill_rows(tables, fks, {"inventory_movement": [{"id": 1}]})
    assert check_expected(["a"], [(1,)], ["a"], [], ordered=False)["ok"] is False  # vacío nunca es OK


# ---------------------------------------------------------------- validador y piloto

def test_scale_quotas_and_hints():
    import json
    bp = json.loads(BLUEPRINT.read_text(encoding="utf-8"))
    q = scale_quotas(bp["quotas"]["domain"], 90, 20)
    assert sum(q.values()) == 20 and q == {"sales": 4, "purchases": 4, "inventory": 4, "accounting": 4,
                                            "cross_domain": 4}
    assert sum(scale_quotas(bp["quotas"]["intent"], 90, 20).values()) == 20
    assert not SQL_HINT.search("Payments made with a card") and not SQL_HINT_UPPER.search("made with a card")
    assert SQL_HINT_UPPER.search("WITH x AS") and SQL_HINT.search("use a CTE")


def test_anti_join_tag_excludes_semi_join_and_is_not_null():
    semi = "SELECT a.id FROM a WHERE EXISTS (SELECT 1 FROM b WHERE b.a = a.id)"
    anti = "SELECT a.id FROM a WHERE NOT EXISTS (SELECT 1 FROM b WHERE b.a = a.id)"
    notnull = "SELECT a.id FROM a LEFT JOIN b ON b.a = a.id WHERE b.a IS NOT NULL"
    assert "ANTI_JOIN" not in structure_tags(semi, {}) and "ANTI_JOIN" in structure_tags(anti, {})
    assert "ANTI_JOIN" not in structure_tags(notnull, {})


def test_pilot_cases_shape_and_quotas():
    from benchmarks.dev_v2_pilot.cases import AUTHOR, CASES, REVIEWER
    assert len(CASES) == 20 and len({c["family_id"] for c in CASES}) == 20 and AUTHOR != REVIEWER
    assert REVIEWER.startswith("PENDIENTE")
    assert Counter(c["request"]["domain"] for c in CASES) == {"sales": 4, "purchases": 4, "inventory": 4,
                                                             "accounting": 4, "cross_domain": 4}
    assert Counter(c["request"]["intent"] for c in CASES) == {"aggregate": 5, "list": 5, "ranking": 3,
                                                             "comparison": 3, "timeseries": 2, "detail": 2}
    for c in CASES:
        assert set(c["request"]) == set(BASE)
        for fx in c["fixtures"]:
            assert c["expected"](fx), c["id"]  # cada fixture produce filas esperadas
        sqlglot.parse_one(c["sql"], read="postgres")


def test_pattern_masks_names():
    assert pattern("SELECT a.x AS y FROM t1 AS a WHERE a.x > 3") == pattern("SELECT b.z AS w FROM t2 AS b WHERE b.z > 9")
    assert norm(sqlglot.parse_one("SELECT 1")) == "SELECT 1"
