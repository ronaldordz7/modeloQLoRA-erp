"""Protección obligatoria de --mode full (sin GPU, sin cargar modelos, sin fabricar aprobaciones reales).

La compuerta «válida» de estas pruebas es un diccionario en memoria (monkeypatch); no se escribe ningún ledger,
reconocimiento, aprobación ni informe de compuerta.
"""
import hashlib
import json
import shutil
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from evaluation import generate_dev_v2 as gen  # noqa: E402
from training import full_training_guard as guard  # noqa: E402
from training import train_qlora_xiyansql_v2 as tr  # noqa: E402
from training import training_gate_v20 as gate  # noqa: E402

A0 = "configs/qlora_v20_A0_qv_constant.yaml"
CRITS = ["G1_dev_certificado_congelado", "G2_independencia", "G3_paridad_contrato", "G4_integridad_historicos",
         "G5_configs_semillas_fijadas", "G6_plan_evaluacion", "G7_memoria_oom"]
REAL = ["data/candidates/dev_v2_pilot/certification_ledger.jsonl", "configs/training_gate_v20_acknowledgements.yaml",
        "configs/business_approvals_v2.0.json", "configs/qlora_v20_grid.yaml", A0]


def _shas():
    return {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in REAL if (ROOT / p).exists()}


def _latest_parity():
    return str(sorted((ROOT / "audits/contract_parity").glob("parity_*.json"))[-1].relative_to(ROOT))


def simulated_gate(fail=()):
    """Compuerta SIMULADA en memoria: todos los criterios pasan salvo los de `fail`."""
    crit = {k: {"ok": k not in fail} for k in CRITS}
    crit["G3_paridad_contrato"]["informe"] = _latest_parity()
    crit["G7_memoria_oom"]["configuraciones"] = {}
    return lambda: {"fecha_utc": "simulada", "autorizado": not fail, "criterios": crit}


@pytest.fixture
def stub_training(monkeypatch):
    calls = []
    monkeypatch.setattr(tr, "_run_training", lambda *a: calls.append(a) or "stub")
    return calls


@pytest.fixture
def cfg():
    return tr.load_config(A0)


# ------------------------------------------------------------------ rechazo con la compuerta real (G1/G3 pendientes)

def test_full_rejected_today_before_any_training(cfg, stub_training):
    before = _shas()
    with pytest.raises(guard.FullTrainingRefused) as e:
        tr.train(cfg, "full", 42, A0)
    motivos = e.value.motivos
    assert any(m.startswith("G1_dev_certificado_congelado FALLA") for m in motivos)
    assert any(m.startswith("G3_paridad_contrato FALLA") and "sin_reconocer=" in m for m in motivos)
    assert not any(m.startswith(("G2", "G4", "G5", "G6", "G7")) for m in motivos)
    assert stub_training == []  # nunca se llega a cargar pesos ni a la GPU
    assert e.value.code != 0 and "RECHAZADO" in str(e.value.code)
    assert not (ROOT / "outputs/adapters/xiyansql_v20_a0_qv_constant_s42_full").exists()
    assert _shas() == before


def test_cli_full_rejected_and_gpu_lock_released(monkeypatch, stub_training, capsys):
    monkeypatch.setattr(sys, "argv", ["train", "--config", A0, "--mode", "full", "--seed", "42"])
    with pytest.raises(SystemExit) as e:
        tr.main()
    assert e.value.code != 0 and "G1_dev_certificado_congelado FALLA" in str(e.value.code)
    assert stub_training == [] and not (ROOT / "outputs/metrics/.gpu_run.lock").exists()


@pytest.mark.parametrize("var", ["XIYAN_SKIP_GATE", "SKIP_GATE", "FORCE_TRAIN", "XIYAN_GATE_OVERRIDE",
                                 "TRAINING_AUTHORIZED", "CI"])
def test_environment_variables_cannot_disable(monkeypatch, cfg, stub_training, var):
    monkeypatch.setenv(var, "1")
    with pytest.raises(guard.FullTrainingRefused):
        tr.train(cfg, "full", 42, A0)
    assert stub_training == []


def test_guard_has_no_bypass_hooks():
    src = (ROOT / "src/training/full_training_guard.py").read_text(encoding="utf-8")
    assert "environ" not in src and "getenv" not in src and "argparse" not in src


@pytest.mark.parametrize("flag", ["--force", "--skip-gate", "--no-gate", "--autorizado"])
def test_informal_flags_rejected(monkeypatch, stub_training, flag):
    monkeypatch.setattr(sys, "argv", ["train", "--config", A0, "--mode", "full", "--seed", "42", flag])
    with pytest.raises(SystemExit) as e:
        tr.main()
    assert e.value.code == 2 and stub_training == []  # argparse: opción desconocida


def test_forged_gate_report_is_ignored(monkeypatch, tmp_path, cfg, stub_training):
    forged = {"fecha_utc": "2099-01-01T00:00:00+00:00", "autorizado": True,
              "criterios": {k: {"ok": True} for k in CRITS}}
    (tmp_path / "gate_20990101T000000Z.json").write_text(json.dumps(forged), encoding="utf-8")
    monkeypatch.setattr(gate, "OUT", tmp_path)  # aunque el «último informe» diga autorizado, se evalúa en vivo
    with pytest.raises(guard.FullTrainingRefused):
        tr.train(cfg, "full", 42, A0)
    assert stub_training == []


def test_tampered_parity_report_detected(tmp_path):
    rep = json.loads((ROOT / _latest_parity()).read_text(encoding="utf-8"))
    assert guard.parity_matches_report(_latest_parity())[0]  # el informe vigente coincide con el recálculo
    key = next(k for k, v in rep.items() if v["estado"] == "NO_VERIFICADO")
    rep[key]["estado"] = "PASA"
    fake = tmp_path / "parity_fake.json"
    fake.write_text(json.dumps(rep), encoding="utf-8")
    ok, why = guard.parity_matches_report(str(fake))
    assert not ok and "no coincide" in why


# ------------------------------------------------------------------ aceptación con compuerta SIMULADA válida

def test_full_accepted_with_simulated_valid_gate(monkeypatch, cfg, stub_training):
    before = _shas()
    monkeypatch.setattr(gate, "evaluate", simulated_gate())
    assert tr.train(cfg, "full", 42, A0) == "stub"
    (c, mode, seed, path, record), = stub_training
    assert mode == "full" and seed == 42 and record["autorizado"] is True
    assert record["criterios"] == {k: True for k in CRITS} and record["configuracion"] == A0
    assert record["huella_sha256"]["data/candidates/dev_v2_pilot/certification_ledger.jsonl"]
    assert _shas() == before  # la simulación no escribe aprobaciones ni toca el ledger


@pytest.mark.parametrize("failing", [[k] for k in CRITS])
def test_any_single_failing_criterion_blocks(monkeypatch, cfg, stub_training, failing):
    monkeypatch.setattr(gate, "evaluate", simulated_gate(fail=failing))
    with pytest.raises(guard.FullTrainingRefused) as e:
        tr.train(cfg, "full", 42, A0)
    assert any(m.startswith(failing[0]) for m in e.value.motivos) and stub_training == []


def test_config_or_seed_outside_frozen_grid_blocks(monkeypatch, cfg, stub_training):
    monkeypatch.setattr(gate, "evaluate", simulated_gate())
    with pytest.raises(guard.FullTrainingRefused) as e:
        tr.train(cfg, "full", 7, A0)
    assert any("semilla 7" in m for m in e.value.motivos)
    with pytest.raises(guard.FullTrainingRefused) as e:
        tr.train(cfg, "full", 42, "configs/otra_config.yaml")
    assert any("fuera de la rejilla" in m for m in e.value.motivos)
    assert stub_training == []


# ------------------------------------------------------------------ smoke/plan siguen disponibles, sin pasar por full

def test_smoke_does_not_consult_gate_and_is_not_authorized(monkeypatch, cfg, stub_training):
    monkeypatch.setattr(gate, "evaluate", lambda: (_ for _ in ()).throw(AssertionError("no debe consultarse")))
    tr.train(cfg, "smoke", 42, A0)
    (_, mode, _, _, record), = stub_training
    assert mode == "smoke" and record is None


def test_internal_full_without_gate_record_refused():
    with pytest.raises(RuntimeError, match="sin autorización"):
        tr._run_training({}, "full", 42, A0, None)
    with pytest.raises(RuntimeError, match="sin autorización"):
        tr._run_training({}, "full", 42, A0, {"autorizado": False})


def test_plan_mode_still_available(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["train", "--config", A0, "--mode", "plan", "--seed", "42"])
    tr.main()
    assert json.loads(capsys.readouterr().out)["pasos_optimizador"] == 100


def test_generator_rejects_adapters_without_authorized_full_run(monkeypatch, tmp_path):
    for p in ("configs/qlora_v20_grid.yaml", *yaml.safe_load(
            (ROOT / "configs/qlora_v20_grid.yaml").read_text(encoding="utf-8"))["configuraciones"].values()):
        (tmp_path / p).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / p, tmp_path / p)
    monkeypatch.setattr(gen, "ROOT", tmp_path)
    monkeypatch.setattr(gen, "GRID", tmp_path / "configs/qlora_v20_grid.yaml")
    c = yaml.safe_load((ROOT / A0).read_text(encoding="utf-8"))
    exp = f"{c['experiment']['id']}_s42"
    adir = tmp_path / "outputs/adapters" / f"{exp}_full" / f"epoch_{c['training']['num_train_epochs']}"
    adir.mkdir(parents=True)
    (adir / "adapter_config.json").write_text(json.dumps({"r": c["lora"]["r"],
                                                          "target_modules": c["lora"]["target_modules"]}))
    (adir / "adapter_model.safetensors").write_bytes(b"pesos sinteticos")
    mpath = tmp_path / "outputs/metrics" / f"{exp}_full.json"
    mpath.parent.mkdir(parents=True)
    with pytest.raises(SystemExit, match="no procede"):  # sin métricas
        gen.resolve_model("A0", 42)
    good_sha = hashlib.sha256(b"pesos sinteticos").hexdigest()
    for bad in ({"tipo_ejecucion": "prueba_tecnica_smoke_no_autorizada_como_entrenamiento", "compuerta": None,
                 "adapter_model_sha256": good_sha},
                {"tipo_ejecucion": "entrenamiento_completo_autorizado", "compuerta": {"autorizado": True},
                 "adapter_model_sha256": "0" * 64}):
        mpath.write_text(json.dumps(bad))
        with pytest.raises(SystemExit, match="no procede"):
            gen.resolve_model("A0", 42)
    mpath.write_text(json.dumps({"tipo_ejecucion": "entrenamiento_completo_autorizado",
                                 "compuerta": {"autorizado": True}, "adapter_model_sha256": good_sha}))
    assert gen.resolve_model("A0", 42)["adaptador"]["adapter_model_sha256"] == good_sha
