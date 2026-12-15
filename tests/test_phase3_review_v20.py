"""Pruebas de la Fase 3 (sintéticas, sin BD)."""
import sys
from decimal import Decimal
from pathlib import Path

import pytest
import sqlglot

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from data.audit_contract_sql_consistency import Case, load_catalogs  # noqa: E402
from data.canonicalize_v20 import norm  # noqa: E402
from data.phase3_review_v20 import (  # noqa: E402
    G1, G2, G3, G4, assign_group, ast_order_transform, dim_usage, metric_line_check, minimal_order_edit,
    validate_comparison, whatif_remove_coalesce,
)
from evaluation.pg_equivalence.compare import aggregate_detailed, compare_detailed  # noqa: E402
from test_audit_contract_sql_consistency import BASE, SCHEMA  # noqa: E402


@pytest.fixture(scope="module")
def cat():
    return load_catalogs()


def case(sql, cid="T-1", **req):
    return Case(cid, "t", cid, "t", {**BASE, **req}, "", SCHEMA, sql)


# ---------------------------------------------------------------- edición mínima P-ORD

@pytest.mark.parametrize("sql,keep,expected", [
    ("SELECT s.id FROM supply s ORDER BY s.name;", 0, "SELECT s.id FROM supply s;"),
    ("SELECT s.id FROM supply s ORDER BY s.stock DESC, s.name ASC;", 1,
     "SELECT s.id FROM supply s ORDER BY s.stock DESC;"),
    ("WITH x AS (SELECT a FROM t ORDER BY a) SELECT x.a FROM x ORDER BY x.a", 0,
     "WITH x AS (SELECT a FROM t ORDER BY a) SELECT x.a FROM x;"),
    ("SELECT s.id FROM supply s WHERE s.name = 'ORDER BY x' ORDER BY s.id", 0,
     "SELECT s.id FROM supply s WHERE s.name = 'ORDER BY x';"),
    ("SELECT s.id FROM supply s ORDER BY COALESCE(s.a, 0) DESC, s.id;", 1,
     "SELECT s.id FROM supply s ORDER BY COALESCE(s.a, 0) DESC;"),
])
def test_minimal_order_edit_and_ast_equivalence(sql, keep, expected):
    out = minimal_order_edit(sql, keep)
    assert out == expected
    assert norm(sqlglot.parse_one(out, read="postgres")) == norm(ast_order_transform(sql, keep))


def test_minimal_edit_refuses_limit():
    assert minimal_order_edit("SELECT s.id FROM supply s ORDER BY s.id LIMIT 3", 0) is None


def test_whatif_remove_coalesce_only_zero_default():
    assert "COALESCE" not in whatif_remove_coalesce("SELECT COALESCE(SUM(x.a), 0) AS t FROM x")
    assert whatif_remove_coalesce("SELECT COALESCE(x.a, x.b) FROM x") is None


# ---------------------------------------------------------------- P-COMP

COMP_TYPES = {"side_by_side_metric_comparison", "per_invoice_metric_difference", "grouped_side_by_side_comparison"}
SCHEMA_PAY = {"sales_invoice": {"id": "INTEGER", "total_amount": "DECIMAL"},
              "sales_payment": {"id": "INTEGER", "amount": "DECIMAL"},
              "purchase_payment": {"id": "INTEGER", "amount": "DECIMAL"}}


def test_comparison_spec_valid_and_invalid(cat):
    ok = {"intent": "comparison", "metrics": ["sales_payments_total", "purchase_payments_total"], "group_by": [],
          "comparison": {"metrics": ["sales_payments_total", "purchase_payments_total"],
                         "type": "side_by_side_metric_comparison"}}
    assert validate_comparison(ok, SCHEMA_PAY, cat, COMP_TYPES) == []
    bad_type = {**ok, "comparison": {**ok["comparison"], "type": "ratio"}}
    assert any("tipo fuera" in e for e in validate_comparison(bad_type, SCHEMA_PAY, cat, COMP_TYPES))
    extra = {**ok, "comparison": {**ok["comparison"], "operator": "-"}}
    assert any("claves no permitidas" in e for e in validate_comparison(extra, SCHEMA_PAY, cat, COMP_TYPES))
    diff_no_derived = {**ok, "metrics": ["invoiced_sales_total", "sales_payments_total"],
                       "comparison": {"metrics": ["invoiced_sales_total", "sales_payments_total"],
                                      "type": "per_invoice_metric_difference"}}
    assert any("derivada" in e for e in validate_comparison(diff_no_derived, SCHEMA_PAY, cat, COMP_TYPES))
    diff_ok = {**diff_no_derived, "metrics": diff_no_derived["metrics"] + ["payment_difference"]}
    assert validate_comparison(diff_ok, SCHEMA_PAY, cat, COMP_TYPES) == []
    assert validate_comparison({**ok, "comparison": None}, SCHEMA_PAY, cat, COMP_TYPES)
    grouped = {**ok, "comparison": {**ok["comparison"], "type": "grouped_side_by_side_comparison"}}
    assert any("group_by" in e for e in validate_comparison(grouped, SCHEMA_PAY, cat, COMP_TYPES))


# ---------------------------------------------------------------- P-METRIC y P-DIM

def test_metric_line_check_detects_line_listing():
    sql = ("SELECT jed.id, jed.debit, jed.credit FROM journal_entry_detail AS jed "
           "JOIN journal_entry AS je ON je.id = jed.entry_id")
    chk = metric_line_check(case(sql, intent="list", subject="journal_entry_detail"))
    assert chk["sin_agregacion"] and chk["grano_journal_entry_detail"] and chk["joins_n_a_1_desde_linea"]
    agg = metric_line_check(case("SELECT SUM(jed.debit) AS t FROM journal_entry_detail AS jed", intent="list"))
    assert not agg["sin_agregacion"]


def test_dim_usage_tiers(cat):
    c1 = case("SELECT s.id, s.name, s.type FROM supply AS s", intent="list", dimensions=["supply"])
    c2 = case("SELECT s.id, s.name, s.unit_of_measure FROM supply AS s", intent="list", dimensions=["supply"])
    u = dim_usage([c1, c2], cat)["supply"]
    assert u["casos"] == 2 and u["obligatorio"] == {"supply.id": 2}
    assert u["predeterminado"]["supply.unit_of_measure"] == 1 and u["opcional_observado"] == {"supply.type": 1}


# ---------------------------------------------------------------- clasificación

EQ_OK = {"estado": "EQUIVALENTE_EN_ESCENARIOS", "escenarios_con_filas": ["base"], "errores": {}}
INFO = {"bucket_fase2": "CANONICO_VERIFICABLE", "pendientes": [], "politicas_cambio": [],
        "edicion_minima_ast_ok": False}


@pytest.mark.parametrize("info,eq,group", [
    ({**INFO, "bucket_fase2": "EXCLUIDO_TEMPORAL"}, EQ_OK, G4),
    (INFO, None, G3),
    (INFO, {**EQ_OK, "estado": "ERROR_EJECUCION", "errores": {"base": "42601"}}, G3),
    ({**INFO, "pendientes": ["P-NULL"]}, EQ_OK, G3),
    ({**INFO, "politicas_cambio": ["P-STY"]}, EQ_OK, G1),
    (INFO, {**EQ_OK, "escenarios_con_filas": []}, G3),
    ({**INFO, "politicas_cambio": ["P-ORD-1", "P-STY"], "edicion_minima_ast_ok": True}, EQ_OK, G2),
    ({**INFO, "politicas_cambio": ["P-ORD-1"], "edicion_minima_ast_ok": True},
     {**EQ_OK, "estado": "INCONCLUSO_SIN_FILAS", "escenarios_con_filas": []}, G3),
    ({**INFO, "politicas_cambio": ["P-DIM", "P-ORD-1"], "edicion_minima_ast_ok": True}, EQ_OK, G3),
    ({**INFO, "politicas_cambio": ["P-ORD-3"]}, EQ_OK, G3),
])
def test_assign_group(info, eq, group):
    assert assign_group(info, eq)[0] == group


# ---------------------------------------------------------------- comparación detallada

def test_compare_detailed_dimensions():
    d = compare_detailed("SEMANTICA", ["t"], [(None,)], [1700], ["t"], [(Decimal(0),)], [1700])
    assert d["filas"] == "DIFIEREN_SOLO_NULL_VS_CERO"
    d = compare_detailed("ESQUEMA_SALIDA", ["a", "b"], [(1, 2)], [23, 23], ["a"], [(1,)], [23])
    assert d["esquema"] == "PROYECCION_DEL_ORIGINAL" and d["filas"] == "IGUALES"
    d = compare_detailed("ESTILO", ["a"], [(1,)], [23], ["a"], [(1,)], [1700])
    assert d["tipos"] == "DIFERENTES"
    d = compare_detailed("ORDEN_PRESENTACION", ["a"], [(1,), (2,)], [23], ["a"], [(2,), (1,)], [23])
    assert d["orden"] == "MISMAS_FILAS_ORDEN_DISTINTO"
    agg = aggregate_detailed("ORDEN_PRESENTACION", {"base": d, "empty_period": {**d, "n_original": 0}})
    assert agg["estado"] == "EQUIVALENTE_EN_ESCENARIOS"
    empty = {**d, "n_original": 0, "n_propuesto": 0}
    assert aggregate_detailed("ORDEN_PRESENTACION", {"a": empty, "b": empty})["estado"] == "INCONCLUSO_SIN_FILAS"
