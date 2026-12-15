"""Pista exploratoria NO CERTIFICADA del modelo base sobre los 20 casos actuales (modelo simulado, sin GPU).

Comprueba que reutiliza generador y evaluador, que todo queda etiquetado NO_CERTIFICADA y separado, y que no toca el
ledger, G1, G3 ni la protección de --mode full.
"""
import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from evaluation import compare_dev_v2 as cmp  # noqa: E402
from evaluation import evaluate_dev_v2 as ev  # noqa: E402
from evaluation import generate_dev_v2 as gen  # noqa: E402
from test_generate_dev_v2 import GEN_CFG, FakeBackend  # noqa: E402

PILOT = ROOT / "data/candidates/dev_v2_pilot"
PROTECTED = [PILOT / "certification_ledger.jsonl", PILOT / "pilot_20.jsonl", PILOT / "pilot_20_fixtures.json",
             ROOT / "configs/business_approvals_v2.0.json", ROOT / "configs/training_gate_v20_acknowledgements.yaml"]
BASE = {"modelo": "base", "base_model_id": "XGenerationLab/XiYanSQL-QwenCoder-7B-2504", "adaptador": None}


def _shas():
    return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in PROTECTED}


def _gold():
    return {json.loads(l)["id"]: json.loads(l)["sql"].rstrip(";") for l in
            (PILOT / "pilot_20.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()}


@pytest.fixture
def exploratory(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "EXPLORATORY_DIR", tmp_path / "exploratory_v20")
    monkeypatch.setattr(gen, "HFBackend", lambda info, g, seed: FakeBackend(gen.load_exploratory_inputs(), _gold()))
    return tmp_path / "exploratory_v20"


def test_inputs_are_the_20_pilot_prompts_without_gold_and_without_certification():
    before = _shas()
    inputs = gen.load_exploratory_inputs()
    gold = _gold()
    assert [x["id"] for x in inputs] == [f"BDEV2-{i:04d}" for i in range(1, 21)]
    assert all(set(x) == {"id", "prompt"} and gold[x["id"]][:30] not in x["prompt"] for x in inputs)
    with pytest.raises(ev.BenchmarkRejected):  # el camino certificado sigue cerrado
        gen.load_generation_inputs()
    assert _shas() == before


def test_cli_generates_tagged_predictions_and_evaluates_them(exploratory, monkeypatch, capsys):
    before = _shas()
    monkeypatch.setattr(sys, "argv", ["generate_dev_v2.py", "--model", "base", "--exploratorio"])
    gen.main()
    pred = exploratory / "predictions/dev_v2_exploratorio_base.jsonl"
    meta = json.loads(pred.with_name("dev_v2_exploratorio_base.meta.json").read_text(encoding="utf-8"))
    assert meta["certificacion"] == "NO_CERTIFICADA" and meta["manifest_sha256"] is None
    assert meta["huella_piloto_sha256"] == ev.pilot_fingerprint()
    monkeypatch.delenv("XIYAN_LOCAL_PG_DSN", raising=False)
    monkeypatch.setattr(sys, "argv", ["evaluate_dev_v2.py", "--predictions", str(pred), "--label", "base",
                                      "--exploratorio", "--sin-ejecucion"])
    ev.main()
    rep_p, = (exploratory / "metrics").glob("dev_v2_exploratorio_eval_base_*.json")
    rep = json.loads(rep_p.read_text(encoding="utf-8"))
    assert rep["certificacion"] == "NO_CERTIFICADA" and "NO CERTIFICADA" in rep["aviso"]
    assert rep["procedencia"]["manifest_sha256"] is None and rep["resumen"]["casos"] == 20
    assert rep["resumen"]["EM_local_no_spider"]["em_estructural"] == 1.0  # el modelo simulado devuelve el Gold
    assert "NO CERTIFICADA" in capsys.readouterr().out
    assert not list((ROOT / "outputs/metrics").glob("dev_v2_eval_base_*"))  # nada en la carpeta certificada
    assert _shas() == before
    # separación en ambos sentidos
    cases = ev.load_exploratory_benchmark()
    with pytest.raises(ev.PredictionsRejected, match="NO_CERTIFICADA"):
        ev.load_predictions(pred, cases, PILOT / "frozen_piloto_manifest.json")
    with pytest.raises(SystemExit, match="NO_CERTIFICADA"):
        cmp.compare([rep], "base")


def test_only_base_or_pinned_v17_allowed(exploratory, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["generate_dev_v2.py", "--model", "A0", "--seed", "42", "--exploratorio"])
    with pytest.raises(SystemExit, match="solo admite --model base"):
        gen.main()
    monkeypatch.setattr(sys, "argv", ["generate_dev_v2.py", "--model", "v17"])  # sin --exploratorio
    with pytest.raises(SystemExit, match="solo se admite con --exploratorio"):
        gen.main()
    with pytest.raises(SystemExit):
        gen.resolve_model("v17", None)  # el camino certificado no lo conoce


def test_v17_adapter_resolution_pins_hashes_and_compatibility(monkeypatch):
    info = gen.resolve_exploratory_adapter("v17")
    a = info["adaptador"]
    assert a["historico"] and a["r"] == 8 and sorted(a["target_modules"]) == ["q_proj", "v_proj"]
    assert a["train"] == "data/processed/v1.7_json_v1.0_balanced/train_xiyansql.jsonl"
    bad = {**gen.EXPLORATORY_ADAPTERS["v17"], "adapter_model_sha256": "0" * 64}
    monkeypatch.setitem(gen.EXPLORATORY_ADAPTERS, "v17", bad)
    with pytest.raises(SystemExit, match="hashes fijados"):
        gen.resolve_exploratory_adapter("v17")


def test_exploratory_rejects_untagged_or_stale_predictions(tmp_path):
    cases = ev.load_exploratory_benchmark()
    pred = tmp_path / "p.jsonl"
    body = "".join(json.dumps({"id": c["id"], "sql": "SELECT 1"}) + "\n" for c in cases).encode()
    pred.write_bytes(body)
    meta = {"modelo": "base", "base_model_id": "x", "semilla": 0, "parametros_generacion": {}, "extraccion": "v1",
            "predicciones_sha256": hashlib.sha256(body).hexdigest()}
    pred.with_name("p.meta.json").write_text(json.dumps(meta))
    with pytest.raises(ev.PredictionsRejected, match="solo admite"):
        ev.load_predictions(pred, cases, None, ev.pilot_fingerprint())
    pred.with_name("p.meta.json").write_text(json.dumps({**meta, "certificacion": "NO_CERTIFICADA",
                                                         "huella_piloto_sha256": "0" * 64}))
    with pytest.raises(ev.PredictionsRejected, match="otros registros"):
        ev.load_predictions(pred, cases, None, ev.pilot_fingerprint())


def test_gate_and_full_guard_unchanged():
    from training import training_gate_v20 as gate
    from training.full_training_guard import FullTrainingRefused, check
    res = gate.evaluate()
    assert not res["autorizado"] and not res["criterios"]["G1_dev_certificado_congelado"]["ok"]
    assert not res["criterios"]["G3_paridad_contrato"]["ok"]
    with pytest.raises(FullTrainingRefused):
        check("configs/qlora_v20_A0_qv_constant.yaml", 42)
