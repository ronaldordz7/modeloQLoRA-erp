"""Pruebas del validador del benchmark dev_v2 (casos sintéticos, sin BD)."""
import json
import sys
from pathlib import Path

import pytest
import sqlglot

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from data.validate_benchmark_dev_v2 import (  # noqa: E402
    BLUEPRINT, check_case, mutants, quota_report, reference_sets, structure_tags,
)

SCHEMA = """〖DB_ID〗 los_betos
〖Schema〗
# Table: inventory_movement
[
(id:INTEGER, Primary Key),
(supply_id:INTEGER),
(movement_type:VARCHAR(20)),
(quantity:DECIMAL(10,2)),
(moved_at:TIMESTAMP)
]"""
BASE_REQ = {"comparison": None, "conditions": [], "dimensions": ["movement_type"], "domain": "inventory",
            "filters": [], "group_by": ["movement_type"], "intent": "aggregate", "limit": None,
            "metrics": ["inventory_movement_count"], "order_by": [], "subject": "inventory_movement_by_type_2027",
            "time": {"concept": "inventory_movement_date", "start": "2027-01-01", "end_exclusive": "2027-02-01",
                     "grain": None}}
GOOD_SQL = ("SELECT im.movement_type, COUNT(im.id) AS inventory_movement_count FROM inventory_movement AS im "
            "WHERE im.moved_at >= TIMESTAMP '2027-01-01 00:00:00' AND im.moved_at < TIMESTAMP '2027-02-01 00:00:00' "
            "GROUP BY im.movement_type;")


@pytest.fixture(scope="module")
def refs():
    cat, sk, sig = reference_sets()
    pol = json.loads((ROOT / "configs/request_contract_v1.1_policies_draft.json").read_text(encoding="utf-8"))
    return cat, sk, sig, set(pol["comparison_by_subject"].values())


def rec(**kw):
    base = {"id": "BDEV2-0001", "family_id": "FAM-INV-MOVTYPE-01", "request": BASE_REQ,
            "evidence": "Movements are counted from inventory_movement.id; the movement date is moved_at.",
            "db_schema": SCHEMA, "sql": GOOD_SQL, "annotator": "anotador_a", "reviewer": "revisor_b"}
    return {**base, **kw}


def test_good_case_passes(refs):
    r = check_case(rec(), *refs)
    assert r["errores"] == [], r
    assert {"GROUP_BY", "TEMPORAL"} <= set(r["tags"])


@pytest.mark.parametrize("override,code", [
    ({"annotator": "x", "reviewer": "x"}, "ID:"),
    ({"family_id": "LB-GOLD-0099"}, "ID:"),
    ({"evidence": "Use a CTE and GROUP BY movement_type."}, "C6"),
    ({"request": {**BASE_REQ, "limit": 3}}, "C5"),
    ({"request": {**BASE_REQ, "metrics": ["profit"]}}, "C2"),
    ({"request": {**BASE_REQ, "conditions": ["almost_empty"]}}, "C3"),
    ({"sql": "DELETE FROM inventory_movement"}, "S1"),
    ({"sql": GOOD_SQL.replace("GROUP BY im.movement_type", "GROUP BY im.movement_type ORDER BY 1")}, "S2"),
])
def test_rejections(refs, override, code):
    assert any(e.startswith(code) for e in check_case(rec(**override), *refs)["errores"])


def test_limit_requires_pk_tiebreak(refs):
    req = {**BASE_REQ, "intent": "ranking", "limit": 2,
           "order_by": [{"field": "inventory_movement_count", "direction": "desc"}]}
    sql = GOOD_SQL.replace(";", " ORDER BY inventory_movement_count DESC LIMIT 2;")
    assert any(e.startswith("S3") for e in check_case(rec(request=req, sql=sql), *refs)["errores"])


def test_training_skeleton_is_not_novel(refs):
    from data.audit_contract_sql_consistency import load_staging
    c = load_staging()[0]
    errs = check_case(rec(request=c.request, sql=c.sql, db_schema=SCHEMA), *refs)["errores"]
    assert any(e.startswith("NOVEDAD") for e in errs)


def test_mutants_parse_and_differ():
    ms = mutants(GOOD_SQL)
    assert len(ms) >= 3 and len(set(ms)) == len(ms)
    for m in ms:
        sqlglot.parse_one(m, read="postgres")


def test_structure_tags_anti_join():
    sql = ("SELECT s.id FROM supply AS s LEFT JOIN inventory_movement AS im ON im.supply_id = s.id "
           "WHERE im.id IS NULL")
    assert "ANTI_JOIN" in structure_tags(sql, {"domain": "inventory"})


def test_quota_report_flags_incomplete(refs):
    bp = json.loads(BLUEPRINT.read_text(encoding="utf-8"))
    rep = quota_report([rec()], [check_case(rec(), *refs)], bp)
    assert rep["cumple_cuotas"] is False and rep["dominio"]["inventory"] == (1, 16)
