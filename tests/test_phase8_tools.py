"""Lote de revisión de 5 casos y compuerta de entrenamiento (sin GPU, sin PostgreSQL, sin test congelado)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from benchmarks.dev_v2_pilot import review_batch as rb  # noqa: E402
from training import training_gate_v20 as gate  # noqa: E402


def test_leak_detector_flags_gold_and_fixture_literals():
    gold = json.loads((rb.PILOT / "pilot_20.jsonl").read_text(encoding="utf-8").splitlines()[0])["sql"]
    assert any("Gold" in f for f in rb.leak_findings("texto " + gold[:40], ""))
    fixtures = rb._strings(json.loads((rb.PILOT / "pilot_20_fixtures.json").read_text(encoding="utf-8")))
    lit = next(t for t in sorted(fixtures) if len(t) >= 6)
    assert rb.leak_findings(f"ejemplo {lit}", "")
    assert not rb.leak_findings(f"ejemplo {lit}", allowed=lit)  # presente ya en el paquete ciego auditado


def test_batch_manifest_and_package_hashes():
    man = json.loads((rb.LOTE / "manifest_lote1.json").read_text(encoding="utf-8"))
    assert man["casos"][:2] == ["BDEV2-0001", "BDEV2-0009"] and len(man["casos"]) == 5
    assert rb.sha(rb.LOTE / "lote1.tgz") == man["tgz_sha256"]
    blind = json.loads((rb.BLIND / "manifest.json").read_text(encoding="utf-8"))["sha256"]
    for cid in man["casos"]:
        assert man["sha256"][f"{cid}/paquete.json"] == blind[f"{cid}/paquete.json"]


def test_piloto20_package_covers_all_cases_without_touching_lote1(monkeypatch):
    lote1_tgz = rb.sha(rb.LOTE / "lote1.tgz")
    monkeypatch.setattr(rb, "LOTE", rb.LOTE)
    monkeypatch.setattr(rb, "IDS", rb.IDS)
    rb.use_lote("piloto20")
    man = json.loads((rb.LOTE / "manifest_piloto20.json").read_text(encoding="utf-8"))
    assert man["casos"] == [f"BDEV2-{i:04d}" for i in range(1, 21)]
    assert rb.sha(rb.LOTE / "piloto20.tgz") == man["tgz_sha256"]
    blind = json.loads((rb.BLIND / "manifest.json").read_text(encoding="utf-8"))["sha256"]
    assert all(man["sha256"][f"{c}/paquete.json"] == blind[f"{c}/paquete.json"] for c in man["casos"])
    errs = rb.precheck(rb.LOTE / "plantilla_envio_piloto20.jsonl")  # plantilla vacía: no pasa
    assert any("revisor ausente" in e for e in errs)
    assert rb.sha(rb.PILOT / "review_batches/lote1/lote1.tgz") == lote1_tgz


def test_empty_template_fails_precheck():
    errs = rb.precheck(rb.LOTE / "plantilla_envio_lote1.jsonl")
    assert any("revisor ausente" in e for e in errs) and any("< 3" in e for e in errs)


def test_gate_excludes_frozen_test_before_reading():
    assert not any(gate.forbidden(str(p)) for p in gate.historical_files())


def test_gate_blocks_today_and_needs_human_acknowledgements(monkeypatch, tmp_path):
    plan = __import__("yaml").safe_load((ROOT / gate.EVAL_PLAN).read_text(encoding="utf-8"))
    assert not gate.g1_dev_frozen(plan)["ok"]  # sin revisiones ni aprobaciones no hay DEV congelado
    unsigned = tmp_path / "acks.yaml"
    unsigned.write_text("reconocimientos:\n  - {clave: P.saldo_cuenta.evidence, justificacion: x}\n", encoding="utf-8")
    monkeypatch.setattr(gate, "ACKS", unsigned)
    assert "P.saldo_cuenta.evidence" in gate.g3_parity()["sin_reconocer"]  # sin firma ni fecha no cuenta
    assert gate.g5_configs()["ok"]
    assert gate.g6_eval_plan(plan)["ok"]  # el evaluador existe; su uso exige G1



def test_smoke_selection_and_summary_rules():
    from training.smoke_protocol_v20 import select_longest, summarize
    assert select_longest([5, 9, 9, 1, 7], 3) == [1, 2, 4]
    base = {"experiment_id": "x_s42", "peak_vram_gib": 6.0, "peak_vram_reserved_gib": 6.5,
            "dedicated_total_gib": 7.96, "desborde_memoria_compartida": False, "seleccion_smoke": "smoke_selection_v1"}
    assert summarize([base], 7.2)["x_s42"]["ok"]
    assert not summarize([{**base, "peak_vram_reserved_gib": 9.6}], 7.2)["x_s42"]["ok"]
    assert not summarize([{**base, "desborde_memoria_compartida": True}], 7.2)["x_s42"]["ok"]
    assert not summarize([{**base, "seleccion_smoke": None}], 7.2)["x_s42"]["ok"]
    assert not summarize([{"experiment_id": "x_s42", "oom": True, "peak_vram_gib": 7.9}], 7.2)["x_s42"]["ok"]


def test_g7_keeps_threshold_and_reports_history():
    g7 = gate.g7_memory()  # decide la política v2; la v1 (7,2 GiB) se conserva como referencia
    assert g7["referencia_v1"]["limite_reservado_gib"] == 7.2 and not g7["referencia_v1"]["pasaria"]
    assert max(g7["historico_max_memory_allocated_gib"].values()) > 9
