"""Pruebas offline del paquete de equivalencia (sin PostgreSQL)."""
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from evaluation.pg_equivalence.compare import aggregate_case, compare, is_sorted  # noqa: E402
from evaluation.pg_equivalence.runner import assert_local_dsn  # noqa: E402
from evaluation.pg_equivalence.scenarios import SCENARIOS, generate, harvest_literals  # noqa: E402
from evaluation.pg_equivalence.schema import merge_schemas, parse_mschema, to_ddl, topo_order  # noqa: E402

MSCHEMA = """〖DB_ID〗 los_betos
〖Schema〗
# Table: supply
[
(id:INTEGER, Primary Key),
(name:VARCHAR(50)),
(type:supply_type),
(current_stock:DECIMAL(10,2))
]
# Table: purchase_order_item
[
(id:INTEGER, Primary Key),
(supply_id:INTEGER),
(quantity_received:DECIMAL(10,2), Nullable),
(created_at:TIMESTAMP)
]
〖Foreign keys〗
purchase_order_item.supply_id=supply.id

〖参考信息〗
x"""
SQLS = ["SELECT 1 FROM supply s WHERE s.type = 'Ingredient' AND x >= DATE '2026-09-01' AND x < DATE '2026-10-01'"]


@pytest.fixture(scope="module")
def schema():
    return merge_schemas([MSCHEMA])


def test_parse_mschema_types_flags_and_fk():
    tables, fks = parse_mschema(MSCHEMA)
    poi = tables["purchase_order_item"].columns
    assert poi["quantity_received"].nullable and poi["quantity_received"].pg_type == "numeric(10,2)"
    assert tables["supply"].columns["type"].pg_type == "text"  # enum -> text (limitación documentada)
    assert ("purchase_order_item", "supply_id", "supply", "id") in fks


def test_ddl_order_and_guarded_schema_name(schema):
    tables, fks = schema
    ddl = to_ddl(tables, fks, "xiyan_eq_test")
    assert topo_order(tables, fks) == ["supply", "purchase_order_item"]
    assert any("FOREIGN KEY" in s for s in ddl) and ddl[0] == 'CREATE SCHEMA "xiyan_eq_test"'
    with pytest.raises(ValueError):
        to_ddl(tables, fks, "public")


def test_scenarios_properties(schema):
    tables, fks = schema
    lits, dates = harvest_literals(SQLS)
    assert lits["type"] == ["Ingredient"] and {"2026-09-01", "2026-10-01"} <= dates
    for sc in SCENARIOS:
        d = generate(tables, fks, sc, lits, dates)
        ids = {r["id"] for r in d["supply"]}
        assert all(r["supply_id"] in ids for r in d["purchase_order_item"])  # integridad referencial
    nulls = generate(tables, fks, "nulls", lits, dates)["purchase_order_item"]
    assert any(r["quantity_received"] is None for r in nulls)
    ties = [r["current_stock"] for r in generate(tables, fks, "ties", lits, dates)["supply"]]
    assert len(ties) > len(set(ties))
    empty = generate(tables, fks, "empty_period", lits, dates)["purchase_order_item"]
    assert all(r["created_at"].year == 2024 for r in empty)
    bounds = {r["created_at"] for r in generate(tables, fks, "boundaries", lits, dates)["purchase_order_item"]}
    assert bounds & {datetime(2026, 9, 1), datetime(2026, 10, 1)}
    assert generate(tables, fks, "empty_children", lits, dates)["purchase_order_item"] == []
    assert generate(tables, fks, "base", lits, dates) == generate(tables, fks, "base", lits, dates)  # determinista


def test_compare_semantics():
    cols = ["id", "total"]
    a = [(1, Decimal("10.0")), (2, Decimal("5"))]
    b = [(2, Decimal("5.00")), (1, Decimal("10"))]
    assert compare("ORDEN_PRESENTACION", cols, a, cols, b)[0] == "IGUAL"
    assert compare("ORDEN_PRESENTACION", cols, a, cols, b, [("total", "desc")])[0] == "DIFERENTE"
    assert compare("ORDEN_PRESENTACION", cols, a, cols, a[:1])[0] == "DIFERENTE"
    wide = ["id", "type", "total"]
    assert compare("ESQUEMA_SALIDA", wide, [(1, "x", 3), (2, "y", 3)], ["id", "total"], [(2, 3), (1, 3)])[0] == "IGUAL"
    assert compare("ESQUEMA_SALIDA", ["id"], [(1,)], ["id", "new"], [(1, 2)])[0] == "DIFERENTE"
    assert compare("ESTILO", cols, [(1, None)], cols, [(1, Decimal(0))])[0] == "DIFERENTE"  # NULL != 0


def test_is_sorted_null_positions():
    assert is_sorted(["v"], [(3,), (1,), (None,)], [("v", "asc")]) is False
    assert is_sorted(["v"], [(1,), (3,), (None,)], [("v", "asc")]) is True
    assert is_sorted(["v"], [(None,), (3,), (1,)], [("v", "desc")]) is True
    assert is_sorted(["d"], [(date(2026, 1, 1),), (date(2026, 1, 2),)], [("d", "asc")])


def test_aggregate_case_requires_non_empty_evidence():
    assert aggregate_case([("IGUAL", 0), ("IGUAL", 0)]) == "INCONCLUSO_SIN_FILAS"
    assert aggregate_case([("IGUAL", 0), ("IGUAL", 3)]) == "EQUIVALENTE_EN_ESCENARIOS"
    assert aggregate_case([("IGUAL", 3), ("DIFERENTE", 3)]) == "NO_EQUIVALENTE"


@pytest.mark.parametrize("dsn", [
    "postgresql://u@db.example.com/xiyan_eq_local",
    "postgresql://u@localhost/neondb",
    "host=10.0.0.5 dbname=xiyan_eq_x",
    "host=localhost hostaddr=10.1.2.3 dbname=xiyan_eq_x",
])
def test_dsn_guard_rejects_non_local_or_non_dedicated(dsn):
    with pytest.raises(SystemExit):
        assert_local_dsn(dsn)


def test_dsn_guard_accepts_local_dedicated(monkeypatch):
    for k in list(__import__("os").environ):
        if k.startswith("DATABASE_URL"):
            monkeypatch.delenv(k)
    assert assert_local_dsn("postgresql://u@localhost/xiyan_eq_local")["dbname"] == "xiyan_eq_local"
    assert assert_local_dsn("host=/var/run/postgresql dbname=xiyan_eq_t")["dbname"] == "xiyan_eq_t"
    monkeypatch.setenv("DATABASE_URL_X", "postgresql://u@localhost/xiyan_eq_local")
    with pytest.raises(SystemExit):
        assert_local_dsn("postgresql://u@localhost/xiyan_eq_local")
