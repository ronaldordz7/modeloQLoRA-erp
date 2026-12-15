"""Modo `exploratorio` del entrenador (NO_CERTIFICADO) y datos estructurales (sin GPU, sin cargar modelos)."""
import hashlib
import json
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from evaluation import generate_dev_v2 as gen  # noqa: E402
from training import exploratory_training_v20 as ex  # noqa: E402
from training import train_qlora_xiyansql_v2 as tr  # noqa: E402
from training.full_training_guard import FullTrainingRefused  # noqa: E402

CFG = "configs/exploratory/qlora_v20x_struct_qv_constant.yaml"
D = ROOT / "data/candidates/v2.0_struct_exploratory"
V17 = ROOT / "data/processed/v1.7_json_v1.0_balanced/train_xiyansql.jsonl"


@pytest.fixture
def stub(monkeypatch):
    calls = []
    monkeypatch.setattr(tr, "_run_training", lambda *a: calls.append(a) or "stub")
    return calls


def test_exploratory_config_accepted_with_v17_recipe(stub):
    cfg = tr.load_config(CFG)
    tr.train(cfg, "exploratorio", 42, CFG)
    (_, mode, seed, _, rec), = stub
    assert mode == "exploratorio" and rec["certificacion"] == "NO_CERTIFICADA" and rec["receta_igual_v17"]
    assert rec["registros"] == 635 and rec["nuevos"] == 235 and rec["salidas"] == "outputs/exploratory_v20"


def test_grid_config_cannot_use_exploratory_mode(stub):
    a0 = "configs/qlora_v20_A0_qv_constant.yaml"
    with pytest.raises(ex.ExploratoryRefused) as e:
        tr.train(tr.load_config(a0), "exploratorio", 42, a0)
    assert any("rejilla" in m for m in e.value.motivos) and stub == []


def test_full_mode_still_refused_for_exploratory_config(stub):
    with pytest.raises(FullTrainingRefused):
        tr.train(tr.load_config(CFG), "full", 42, CFG)
    assert stub == []


@pytest.mark.parametrize("path, value, motivo", [
    (("lora", "r"), 16, "LoRA"), (("lora", "target_modules"), ["q_proj", "k_proj", "v_proj"], "LoRA"),
    (("training", "learning_rate"), 2e-4, "receta"), (("training", "lr_scheduler"), "cosine", "receta"),
    (("training", "num_train_epochs"), 2, "receta"), (("model", "quantization"), "int8", "modelo"),
    (("exploratorio", "etiqueta"), "CERTIFICADA", "etiqueta"), (("dataset", "train_examples"), 640, "manifiesto"),
])
def test_recipe_or_label_change_refused(monkeypatch, tmp_path, path, value, motivo):
    cfg = yaml.safe_load((ROOT / CFG).read_text(encoding="utf-8"))
    cfg[path[0]][path[1]] = value
    with pytest.raises(ex.ExploratoryRefused) as e:
        ex.check(cfg, CFG, 42)
    assert any(motivo in m for m in e.value.motivos), e.value.motivos


def test_seed_and_location_enforced():
    cfg = yaml.safe_load((ROOT / CFG).read_text(encoding="utf-8"))
    with pytest.raises(ex.ExploratoryRefused, match="semilla"):
        ex.check(cfg, CFG, 43)
    with pytest.raises(ex.ExploratoryRefused, match="configs/exploratory"):
        ex.check(cfg, "configs/qlora_v17_json_v10_balanced.yaml", 42)


def test_internal_exploratory_without_check_refused():
    with pytest.raises(RuntimeError, match="NO_CERTIFICADA"):
        tr._run_training({}, "exploratorio", 42, CFG, None)


def test_dataset_manifest_and_originals_intact():
    man = json.loads((D / "manifest_train.json").read_text(encoding="utf-8"))
    train = ROOT / man["archivo"]
    assert hashlib.sha256(train.read_bytes()).hexdigest() == man["sha256"] and man["certificacion"] == "NO_CERTIFICADA"
    assert train.read_text(encoding="utf-8").splitlines()[:400] == V17.read_text(encoding="utf-8").splitlines()
    assert man["originales_intactos_sha256"] == hashlib.sha256(V17.read_bytes()).hexdigest()
    new = [json.loads(l) for l in train.read_text(encoding="utf-8").splitlines()[400:]]
    assert len(new) == 235 and all(r["id"].startswith("LB-XSTR-") for r in new)
    val = json.loads((D / "validacion.json").read_text(encoding="utf-8"))
    approved = {json.loads(l)["id"] for l in (D / "aprobados.jsonl").read_text(encoding="utf-8").splitlines()}
    assert approved == {r["id"] for r in new} and not (approved & set(val["rechazos"]))
    assert all(json.loads(l)["equivalencia"] == {"alternativa": "EQUIVALENTE_EN_ESCENARIOS", "incorrecta": "NO_EQUIVALENTE"}
               for l in (D / "aprobados.jsonl").read_text(encoding="utf-8").splitlines())
    sample = [json.loads(l) for l in (D / "muestra_revision_manual.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(sample) == 24 and all(s["estado"] == "PENDIENTE_REVISION_MANUAL" and not s["veredicto"] for s in sample)


def test_new_examples_do_not_reuse_dev_content():
    pilot = [json.loads(l) for l in (ROOT / "data/candidates/dev_v2_pilot/pilot_20.jsonl").read_text(
        encoding="utf-8").splitlines() if l.strip()]
    new = [json.loads(l) for l in (D / "aprobados.jsonl").read_text(encoding="utf-8").splitlines()]
    sqls = {r["messages"][1]["content"].strip() for r in new}
    evid = " ".join(r["messages"][0]["content"] for r in new)
    for p in pilot:
        assert p["sql"].strip() not in sqls
        assert p["evidence"] not in evid  # ninguna evidencia del DEV copiada


def test_certified_path_never_accepts_exploratory_adapter():
    with pytest.raises(SystemExit):
        gen.resolve_model("struct", 42)  # el camino certificado lo rechaza exista o no el adaptador
    spec = gen.EXPLORATORY_ADAPTERS["struct"]
    weights = ROOT / spec["ruta"] / "adapter_model.safetensors"
    if not weights.is_file():  # aún no entrenado
        with pytest.raises(SystemExit, match="exploratorio NO_CERTIFICADO|No existe"):
            gen.resolve_exploratory_adapter("struct")
        return
    # Ya entrenado: solo la pista exploratoria lo admite, y con los hashes de sus propias métricas NO_CERTIFICADA.
    info = gen.resolve_exploratory_adapter("struct")
    met = json.loads((ROOT / spec["metricas"]).read_text(encoding="utf-8"))
    assert met["certificacion"] == "NO_CERTIFICADA" and met["tipo_ejecucion"] == "exploratorio_no_certificado"
    assert info["adaptador"]["adapter_model_sha256"] == met["adapter_model_sha256"] == \
        hashlib.sha256(weights.read_bytes()).hexdigest()
    assert info["adaptador"]["ruta"].startswith("outputs/exploratory_v20/")


def test_exploratory_adapter_refused_without_exploratory_metrics(tmp_path, monkeypatch):
    fake = tmp_path / "metricas.json"
    fake.write_text(json.dumps({"tipo_ejecucion": "entrenamiento_completo_autorizado", "certificacion": None}))
    spec = {**gen.EXPLORATORY_ADAPTERS["struct"], "metricas": str(fake)}
    monkeypatch.setitem(gen.EXPLORATORY_ADAPTERS, "struct", spec)
    with pytest.raises(SystemExit, match="exploratorio NO_CERTIFICADO"):
        gen.resolve_exploratory_adapter("struct")
