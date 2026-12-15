"""Pruebas de la Fase 5 (sintéticas, sin BD)."""
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from benchmarks.dev_v2_pilot.review_kit import decide  # noqa: E402
from data.audit_sql_hints_v2 import scan, scan_request, verdict  # noqa: E402
from data.phase5_v20 import _alloc, attr_rule, classify_equivalence  # noqa: E402
from data.validate_benchmark_dev_v2_s56 import r1_time_boundaries, typed_mutants  # noqa: E402

SCHEMA = """〖Schema〗
# Table: supplier
[
(id:INTEGER, Primary Key),
(business_name:VARCHAR(50))
]
# Table: purchase_invoice
[
(id:INTEGER, Primary Key),
(supplier_id:INTEGER),
(issued_at:DATE),
(total_amount:DECIMAL(7,2))
]
〖Foreign keys〗
purchase_invoice.supplier_id=supplier.id
"""
SQL = ("SELECT s.id, s.business_name, COUNT(pi.id) AS n FROM purchase_invoice AS pi JOIN supplier AS s ON s.id = "
       "pi.supplier_id WHERE pi.issued_at >= DATE '2027-01-01' AND pi.issued_at < DATE '2027-04-01' GROUP BY s.id, "
       "s.business_name HAVING COUNT(pi.id) > 2 ORDER BY n DESC, s.id ASC LIMIT 2")


# ---------------------------------------------------------------- pistas SQL

@pytest.mark.parametrize("text,expected", [
    ("Use a CTE for intermediate results.", "RECHAZAR_O_REESCRIBIR"),
    ("Build it with a common table expression.", "RECHAZAR_O_REESCRIBIR"),
    ("Results are GROUPED BY supplier.", "RECHAZAR_O_REESCRIBIR"),
    ("Use a subquery to filter.", "RECHAZAR_O_REESCRIBIR"),
    ("Payments made with a card are stored in sales_payment.amount.", "ACEPTABLE"),
    ("A NULL received quantity is not zero; customers without payments return 0.", "ACEPTABLE"),
    ("Aggregate payments separately and join them to avoid row multiplication.", "REVISION_HUMANA"),
    ("Invoices with several entries are listed once.", "ACEPTABLE"),
    ("The order is identified by sales_order.code.", "ACEPTABLE"),
])
def test_hint_classification(text, expected):
    assert verdict(scan(text)) == expected


def test_schema_references_are_not_hints_and_request_scan():
    assert verdict(scan("Debit is journal_entry_detail.debit; group_id is not relevant.")) == "ACEPTABLE"
    assert scan_request({"subject": "supplier_join_report"})  # 'join' en valor del contrato
    assert not scan_request({"subject": "supplier_invoicing_vs_payments"})


# ---------------------------------------------------------------- catálogos de atributos

@pytest.mark.parametrize("src,req,rows,expected", [
    ("sales_invoice.issued_at", {"intent": "list", "dimensions": ["sales_invoice"]}, set(), "R-DOC-DATE"),
    ("sales_invoice.issued_at", {"intent": "aggregate", "dimensions": ["customer"]}, set(), "R-DOC-DATE fuera de contexto documental"),
    ("purchase_invoice.total_amount", {"intent": "list", "dimensions": ["purchase_invoice"]}, set(), "R-METRIC-SOURCE"),
    ("journal_entry_detail.id", {"intent": "list"}, {"journal_entry_detail"}, "R-ROW-PK"),
    ("inventory_movement.moved_at", {"intent": "list", "time": {"start": "x"}}, set(), "R-EVENT-DATE"),
    ("journal_entry_detail.description", {"intent": "list"}, set(), "texto_libre_operativo"),
    ("supply.type", {"intent": "list"}, set(), "R-DIM-ATTR"),
    ("sales_invoice.igv", {"intent": "list"}, set(), "desglose_tributario"),
    ("journal_entry_detail.account_id", {"intent": "list"}, set(), "R-FK-NODIM"),
])
def test_attr_rules(src, req, rows, expected):
    assert attr_rule(src, req, rows)[1] == expected


def test_only_justified_rules_unblock():
    assert attr_rule("sales_invoice.issued_at", {"intent": "list", "dimensions": ["sales_invoice"]}, set())[0] == \
        "DESBLOQUEADO_PROPUESTA"
    assert attr_rule("inventory_movement.reason", {"intent": "list"}, set())[0] == "PENDIENTE"


# ---------------------------------------------------------------- integridad de equivalencia

def test_equivalence_classification_never_overstates():
    eq = {"esquema": "IDENTICO", "filas": "IGUALES", "orden": "SECUENCIA_IDENTICA", "tipos": "IGUALES",
          "orden_solicitado": "NO_APLICA"}
    assert classify_equivalence("NINGUNO", {"base": eq, "nulls": eq})["equivalencia_total"] is True
    amp = {**eq, "esquema": "AMPLIACION_DEL_ORIGINAL"}
    assert classify_equivalence("ESQUEMA_AMPLIACION", {"base": amp, "nulls": amp})["equivalencia_total"] is False
    pres = {**eq, "orden": "MISMAS_FILAS_ORDEN_DISTINTO"}
    r = classify_equivalence("ORDEN_PRESENTACION", {"base": pres, "nulls": eq})
    assert r["equivalencia_total"] is False and r["orden"] == "CAMBIA_PRESENTACION"
    bad = {**eq, "orden_solicitado": "NO_RESPETADO"}
    assert classify_equivalence("ORDEN_PRESENTACION", {"base": bad, "nulls": eq})["orden_solicitado"] == "NO_RESPETADO"


# ---------------------------------------------------------------- validador S5/S6

def test_typed_mutants_categories_and_equivalence_proof():
    ms = typed_mutants(SQL, SCHEMA)
    cats = {m["categoria"] for m in ms}
    assert {"BORDE", "PREDICADO", "JOIN", "ORDEN", "LIMIT"} <= cats
    joins = [m for m in ms if m["categoria"] == "JOIN"]
    assert joins and all(m["equivalente_probado"] == "FK_NOT_NULL_JOIN" for m in joins)
    assert sum(m["categoria"] == "BORDE" for m in ms) == 3  # >=, <, > del HAVING


def test_typed_mutants_nullable_fk_is_not_proven_equivalent():
    schema = SCHEMA.replace("(supplier_id:INTEGER)", "(supplier_id:INTEGER, Nullable)")
    assert all(m["equivalente_probado"] is None for m in typed_mutants(SQL, schema) if m["categoria"] == "JOIN")


def test_r1_time_boundaries():
    req = {"time": {"start": "2027-01-01", "end_exclusive": "2027-04-01"}}
    ok = [{"t": [{"d": date(2027, 1, 1)}, {"d": datetime(2027, 4, 1)}]}]
    assert r1_time_boundaries(req, ok)["ok"]
    assert not r1_time_boundaries(req, [{"t": [{"d": date(2027, 1, 2)}, {"d": datetime(2027, 4, 1, 10)}]}])["ok"]
    assert r1_time_boundaries({"time": None}, [])["ok"]


# ---------------------------------------------------------------- revisión y escalado

def test_review_state_never_certifies_without_independent_human():
    assert decide({"revisor": "IA", "revisor_humano_independiente": False}, True, True) == \
        "PENDIENTE_REVISION_INDEPENDIENTE"
    assert decide({"revisor": "IA:claude-opus-5.5", "revisor_humano_independiente": True}, True, True) == \
        "PENDIENTE_REVISION_INDEPENDIENTE"  # el autor no puede revisarse a sí mismo
    assert decide({"revisor": "Ana", "revisor_humano_independiente": True}, True, True).startswith("REVISADO")
    assert decide({"revisor": "Ana", "revisor_humano_independiente": True}, False, True) == "DISCREPANCIA_A_ADJUDICAR"


def test_phase5_fixtures_extend_without_changing_gold():
    from benchmarks.dev_v2_pilot import cases as base
    from benchmarks.dev_v2_pilot.cases_phase5 import CASES
    b = {c["id"]: c for c in base.CASES}
    for c in CASES:
        assert c["sql"] == b[c["id"]]["sql"] and c["request"] == b[c["id"]]["request"]
        assert c["fixtures"][: len(b[c["id"]]["fixtures"])] == b[c["id"]]["fixtures"]
        for fx in c["fixtures"]:
            assert c["expected"](fx), c["id"]
    assert {c["id"] for c in CASES if c["fixtures_fase5_añadidos"]} == {"BDEV2-0001", "BDEV2-0009"}


def test_batch_allocation_sums():
    a = _alloc({"sales": 16, "purchases": 14, "inventory": 12, "accounting": 16, "cross_domain": 12}, 15, 70)
    assert sum(a.values()) == 15 and all(v >= 2 for v in a.values())
