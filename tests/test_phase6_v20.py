"""Pruebas de la Fase 6 (sintéticas, sin BD)."""
import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from benchmarks import certification as cert  # noqa: E402
from benchmarks.dev_v2_pilot.review_import import (  # noqa: E402
    having_mutants, loose, same_result, typed_rows, validate_submission,
)
from data.audit_sql_hints_v2 import scan, verdict  # noqa: E402
from data.phase6_v20 import EVIDENCE_REVIEW, attr_class, describe, leak_check, remove_items  # noqa: E402
from evaluation.pg_equivalence.schema import merge_schemas  # noqa: E402

AUTHOR = "IA:claude-opus-5.5"
SCHEMA = """〖Schema〗
# Table: supply
[
(id:INTEGER, Primary Key),
(name:VARCHAR(50)),
(unit_of_measure:VARCHAR(10))
]
# Table: inventory_movement
[
(id:INTEGER, Primary Key),
(supply_id:INTEGER),
(movement_type:VARCHAR(20)),
(moved_at:TIMESTAMP)
]
〖Foreign keys〗
inventory_movement.supply_id=supply.id
"""
HAVING_SQL = ("SELECT s.id AS supply_id, s.name, COUNT(im.id) AS n FROM inventory_movement AS im JOIN supply AS s "
              "ON s.id = im.supply_id WHERE im.moved_at >= TIMESTAMP '2027-04-01 00:00:00' GROUP BY s.id, s.name "
              "HAVING COUNT(im.id) > 2")


# ---------------------------------------------------------------- ledger y puertas

def test_ledger_chain_detects_tampering(tmp_path):
    p = tmp_path / "l.jsonl"
    cert.append({"evento": "TRANSICION", "caso": "X", "de": "CANDIDATO", "a": "VALIDACION_AUTOMATICA"}, p)
    cert.append({"evento": "REVISION_IMPORTADA", "caso": "X"}, p)
    e = cert.read_ledger(p)
    assert cert.verify_chain(e) and cert.current_state(e, "X") == "VALIDACION_AUTOMATICA"
    lines = p.read_text().splitlines()
    tampered = json.loads(lines[0])
    tampered["a"] = "GOLD_APROBADO"
    p.write_text(json.dumps(tampered) + "\n" + lines[1] + "\n")
    assert not cert.verify_chain(cert.read_ledger(p))
    with pytest.raises(RuntimeError):
        cert.append({"evento": "X"}, p)


def ctx(reviews=(), adj=(), approved=()):
    return {"author": AUTHOR, "ev": {"s56": {"C": {"acepta_s56": True, "reglas": {"R2": True}}},
                                     "hints": {"C": "ACEPTABLE"}, "leak_ok": True},
            "reviews": list(reviews), "adjudications": list(adj), "approved": set(approved),
            "req": {"C": {"limit": 3, "dimensions": ["supply"]}}, "sql": {"C": "SELECT 1"}, "evidence_hashes": {}}


def test_pipeline_stops_without_independent_review():
    st, why = cert.advance("C", ctx(), [], write=False)
    assert st == "VALIDACION_AUTOMATICA" and "humano independiente" in why[0]
    self_review = [{"caso": "C", "revisor": AUTHOR, "revisor_humano_independiente": True}]
    assert cert.advance("C", ctx(self_review), [], write=False)[0] == "VALIDACION_AUTOMATICA"


def test_pipeline_requires_adjudication_and_policies():
    rev = [{"caso": "C", "revisor": "Ana", "revisor_humano_independiente": True, "discrepancias": ["D1"]}]
    assert cert.advance("C", ctx(rev), [], write=False)[0] == "REVISION_CIEGA"
    adj = [{"caso": "C", "discrepancia": "D1", "adjudicador": "Luis", "resolucion": "gold correcto"}]
    st, why = cert.advance("C", ctx(rev, adj), [], write=False)
    assert st == "ADJUDICACION" and "P-ORD-2b" in why[0]
    assert cert.advance("C", ctx(rev, adj, {"BENCH-S5-S6", "P-ORD-2b"}), [], write=False)[0] == "GOLD_APROBADO"
    adj_by_author = [{**adj[0], "adjudicador": AUTHOR}]
    assert cert.advance("C", ctx(rev, adj_by_author), [], write=False)[0] == "REVISION_CIEGA"


def test_auto_gate_blocks_on_any_failure():
    c = ctx()
    c["ev"]["hints"]["C"] = "RECHAZAR_O_REESCRIBIR"
    assert cert.advance("C", c, [], write=False)[0] == "CANDIDATO"


# ---------------------------------------------------------------- importador de revisiones

def test_submission_validation():
    tables, _ = merge_schemas([SCHEMA])
    ok = {"id": "A", "revisor": "Ana", "revisor_humano_independiente": True, "sql": "SELECT 1",
          "declaracion_independencia": "No he visto el SQL Gold", "escenarios": [{"datos": {"supply": [{"id": 1}]},
                                                                                  "esperado": {}}]}
    assert validate_submission(ok, {"A"}, tables) == []
    assert validate_submission({**ok, "revisor": AUTHOR}, {"A"}, tables)
    assert validate_submission({**ok, "declaracion_independencia": ""}, {"A"}, tables)
    bad = {**ok, "escenarios": [{"datos": {"supply": [{"id": 1, "color": "x"}]}, "esperado": {}}]}
    assert any("columnas desconocidas" in e for e in validate_submission(bad, {"A"}, tables))


def test_typed_rows_and_loose_comparison():
    tables, _ = merge_schemas([SCHEMA])
    rows = typed_rows(tables, {"inventory_movement": [{"id": "1", "supply_id": 2, "movement_type": "Adjustment",
                                                       "moved_at": "2027-04-01 00:00:00"}]})
    assert rows["inventory_movement"][0]["id"] == 1 and rows["inventory_movement"][0]["moved_at"].year == 2027
    assert loose(Decimal("500.50")) == loose(500.5) == loose("500.50")
    assert loose(date(2027, 2, 1)) == loose("2027-02-01")
    assert same_result(["a", "b"], [(1, Decimal("2.0"))], ["a", "b"], [[1, 2]], False)
    assert not same_result(["a"], [(1,), (2,)], ["a"], [[2], [1]], True)


def test_discrepancy_rule_ignores_vacuous_generic_scenarios():
    from benchmarks.dev_v2_pilot.review_import import discrepancies
    rev = [{"sql_coincide": True, "gold_coincide_con_esperado_revisor": True, "filas_gold": 1}]
    assert discrepancies("INCONCLUSO_SIN_FILAS", [True], rev, 2, 2) == []
    assert discrepancies("NO_EQUIVALENTE", [True], rev, 0, 0) == ["SQL_REVISOR_DIFIERE_DEL_GOLD"]
    assert "MUTANTES_HAVING_NO_DISTINGUIDOS" in discrepancies("EQUIVALENTE_EN_ESCENARIOS", [True], rev, 3, 2)
    empty = [{"sql_coincide": True, "gold_coincide_con_esperado_revisor": True, "filas_gold": 0}]
    assert discrepancies("EQUIVALENTE_EN_ESCENARIOS", [True], empty, 0, 0) == ["ESCENARIOS_REVISOR_SIN_FILAS"]


def test_having_mutants_only_touch_having():
    ms = having_mutants(HAVING_SQL, SCHEMA)
    assert ms and all("HAVING" not in m or "> 2" not in m or ">= 2" in m for m in ms)
    assert len(ms) >= 2  # > -> >= y eliminación del HAVING


# ---------------------------------------------------------------- paquete ciego, contrato, evidencias

def test_describe_has_no_sql_hints():
    req = {"intent": "aggregate", "subject": "s", "domain": "sales", "metrics": ["m"], "dimensions": ["customer"],
           "group_by": ["customer"], "conditions": ["c"], "filters": [{"field": "m", "operator": "gt", "value": 5}],
           "time": {"start": "2027-01-01", "end_exclusive": "2027-02-01", "concept": "x", "grain": None},
           "order_by": [{"field": "m", "direction": "desc"}], "limit": 3,
           "comparison": {"type": "t", "metrics": ["m", "n"]}}
    assert verdict(scan(describe(req))) == "ACEPTABLE"


def test_leak_check():
    fx = [{"customer": [{"first_name": "Maribel", "id": 1}]}]
    assert leak_check("contrato ... Maribel", "SELECT x FROM t", fx, allowed="")
    assert leak_check("SELECT x FROM t", "SELECT x FROM t;", [], "")
    assert leak_check("contrato limpio", "SELECT x FROM t", fx, allowed="") == []


def test_attr_class_and_minimal_removal():
    assert attr_class("journal_entry_detail.description") == "narrativo"
    assert attr_class("supply.type") == "solicitable" and attr_class("sales_invoice.total_amount") == "metrica"
    sql = "SELECT s.id, s.name, s.type, s.current_stock FROM supply s ORDER BY s.current_stock"
    assert remove_items(sql, {"type"}) == "SELECT s.id, s.name, s.current_stock FROM supply s ORDER BY s.current_stock;"
    assert remove_items("SELECT a.x AS k, a.y FROM a ORDER BY k", {"k"}) is None  # ORDER BY usa el alias
    assert remove_items(sql, {"nada"}) is None


def test_evidence_rewrites_are_hint_free_and_complete():
    assert len(EVIDENCE_REVIEW) == 13
    for i, (cls, why, alt) in EVIDENCE_REVIEW.items():
        assert cls in ("REFERENCIA_TECNICA_INEVITABLE", "PISTA_ARTIFICIAL", "RESTRICCION_SEMANTICA_LEGITIMA")
        assert (alt is not None) == (cls == "PISTA_ARTIFICIAL"), i
        if alt:
            assert verdict(scan(alt)) == "ACEPTABLE", i
