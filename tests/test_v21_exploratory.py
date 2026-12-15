"""v2.1 exploratorio (NO_CERTIFICADO): evaluación adicional congelada, TRAIN v2.1, separación y protección del
entrenamiento. Sin GPU, sin cargar modelos."""
import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from data import eval_v21_extra as evx  # noqa: E402
from data.audit_contract_sql_consistency import parse_prompt  # noqa: E402
from data.leakage_audit_v20 import keys  # noqa: E402
from training import train_qlora_xiyansql_v2 as tr  # noqa: E402
from training.full_training_guard import FullTrainingRefused  # noqa: E402

CFG = "configs/exploratory/qlora_v21_struct_qv_constant.yaml"
D21 = ROOT / "data/candidates/v2.1_struct_exploratory"
D20 = ROOT / "data/candidates/v2.0_struct_exploratory"
V17 = ROOT / "data/processed/v1.7_json_v1.0_balanced/train_xiyansql.jsonl"


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def rows(p):
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


@pytest.fixture(scope="module")
def man21():
    return json.loads((D21 / "manifest_train.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def train21(man21):
    return rows(ROOT / man21["archivo"])


def test_eval_set_frozen_30_cases_five_per_family_not_certified():
    recs = evx.load_frozen()  # verifica los SHA-256 del manifiesto
    man = json.loads(evx.MANIFEST.read_text(encoding="utf-8"))
    assert len(recs) == 30 and set(man["familias"].values()) == {5} and len(man["familias"]) == 6
    assert man["certificacion"] == "NO_CERTIFICADA" and man["revision_humana"].startswith("PENDIENTE")
    assert all(r["certificacion"] == "NO_CERTIFICADA" and r["revision_humana"] == "PENDIENTE" for r in recs)
    fx = json.loads(evx.FIXTURES.read_text(encoding="utf-8"))
    for r in recs:
        assert r["pregunta"] and r["sql"] and r["tablas_esperadas"] and r["errores_habituales"]
        assert r["evidence"].endswith("Output columns, in this order: " + ", ".join(r["salida"]) + ".")
        assert fx[r["id"]] and all(s["expected_cols"] == r["salida"] for s in fx[r["id"]])
    assert man["autocomprobacion_evaluador"]["EX_gold"] == "30/30"


def test_eval_set_is_a_valid_exploratory_benchmark_for_the_evaluator():
    from evaluation import evaluate_dev_v2 as ev
    cases = ev.load_exploratory_benchmark(evx.RECORDS, evx.FIXTURES)
    assert len(cases) == 30
    from evaluation.generate_dev_v2 import load_exploratory_inputs
    inputs = load_exploratory_inputs(evx.RECORDS, evx.FIXTURES)  # prompts = plantilla de entrenamiento, sin Gold
    assert all(set(x) == {"id", "prompt"} for x in inputs)


def test_train_v21_keeps_v17_and_v20x_intact(man21, train21):
    man20 = json.loads((D20 / "manifest_train.json").read_text(encoding="utf-8"))
    v20x = D20 / "train_v17_400_mas_235.jsonl"
    assert sha(v20x) == man20["sha256"] and sha(V17) == man20["originales_intactos_sha256"]
    lines = (ROOT / man21["archivo"]).read_text(encoding="utf-8").splitlines()
    assert lines[:635] == v20x.read_text(encoding="utf-8").splitlines()
    assert lines[:400] == V17.read_text(encoding="utf-8").splitlines()
    assert sha(ROOT / man21["archivo"]) == man21["sha256"] and man21["registros"] == len(train21) == 635 + man21["nuevos"]
    assert man21["certificacion"] == "NO_CERTIFICADA" and len({r["id"] for r in train21}) == len(train21)
    assert sum(man21["por_categoria"].values()) == man21["nuevos"] <= 180


def test_train_v21_new_examples_do_not_leak_eval_or_dev(man21, train21):
    new = [keys(parse_prompt(r["messages"][0]["content"])[0], r["messages"][1]["content"]) for r in train21[635:]]
    ev_keys = [keys(r["request"], r["sql"]) for r in evx.load_frozen()]
    dev = [keys(r["request"], r["sql"]) for r in rows(ROOT / "data/candidates/dev_v2_pilot/pilot_20.jsonl")]
    for lvl in ("sql_exacto", "sql_normalizado", "esqueleto", "firma_solicitud", "firma_plantilla"):
        assert not {k[lvl] for k in new} & {k[lvl] for k in ev_keys}, lvl
        assert not {k[lvl] for k in new} & {k[lvl] for k in dev}, lvl
    old = [keys(parse_prompt(r["messages"][0]["content"])[0], r["messages"][1]["content"]) for r in train21[:635]]
    assert not {k["sql_normalizado"] for k in new} & {k["sql_normalizado"] for k in old}
    for lvl in ("sql_exacto", "sql_normalizado", "esqueleto"):  # la evaluación tampoco coincide con TRAIN alguno
        assert not {k[lvl] for k in ev_keys} & {k[lvl] for k in old + new}, lvl


@pytest.fixture
def stub(monkeypatch):
    calls = []
    monkeypatch.setattr(tr, "_run_training", lambda *a: calls.append(a) or "stub")
    return calls


def test_v21_config_accepted_only_as_exploratory(stub, man21):
    tr.train(tr.load_config(CFG), "exploratorio", 42, CFG)
    (_, mode, _, _, rec), = stub
    assert mode == "exploratorio" and rec["certificacion"] == "NO_CERTIFICADA" and rec["receta_igual_v17"]
    assert rec["registros"] == man21["registros"] and rec["salidas"] == "outputs/exploratory_v20"


def test_full_mode_refused_for_v21_config(stub):
    with pytest.raises(FullTrainingRefused):
        tr.train(tr.load_config(CFG), "full", 42, CFG)
    assert stub == []


# --------------------------------------------------------------------------- inferencia v2.1 (solo pista exploratoria)

def test_v21_adapter_registered_only_for_exploratory_generation(monkeypatch):
    from evaluation import evaluate_dev_v2 as ev
    from evaluation import generate_dev_v2 as gen
    with pytest.raises(SystemExit):
        gen.resolve_model("v21", 42)  # el camino certificado no lo admite
    monkeypatch.setattr(sys, "argv", ["generate_dev_v2.py", "--model", "v21"])
    with pytest.raises(SystemExit, match="solo se admite con --exploratorio"):
        gen.main()
    met = json.loads((ROOT / gen.EXPLORATORY_ADAPTERS["v21"]["metricas"]).read_text(encoding="utf-8"))
    assert met["certificacion"] == "NO_CERTIFICADA" and met["exploratorio"]["config"] == CFG
    w = ROOT / gen.EXPLORATORY_ADAPTERS["v21"]["ruta"] / "adapter_model.safetensors"
    if w.is_file():  # el adaptador solo existe tras el entrenamiento exploratorio
        info = gen.resolve_exploratory_adapter("v21")
        assert info["adaptador"]["adapter_model_sha256"] == met["adapter_model_sha256"] == sha(w)
        assert info["adaptador"]["train"] == met["exploratorio"]["train"]


def test_generator_subdir_is_exploratory_only_and_separate(monkeypatch):
    from evaluation import evaluate_dev_v2 as ev
    from evaluation import generate_dev_v2 as gen
    monkeypatch.setattr(sys, "argv", ["generate_dev_v2.py", "--model", "base", "--subdir-exploratorio", "eval_v21"])
    with pytest.raises(SystemExit, match="exige --exploratorio"):
        gen.main()
    seen = {}

    class Dummy:
        def __init__(self, *a, **k):
            pass

        def describe(self):
            return {}
    monkeypatch.setattr(gen, "HFBackend", Dummy)
    monkeypatch.setattr(gen, "run", lambda inputs, *a, out_dir, prefix, extra_meta: seen.update(
        out_dir=out_dir, meta=extra_meta, n=len(inputs)) or (Path("p"), Path("m")))
    monkeypatch.setattr(sys, "argv", ["generate_dev_v2.py", "--model", "base", "--exploratorio", "--label", "x",
                                      "--subdir-exploratorio", "eval_v21", "--records", str(evx.RECORDS),
                                      "--fixtures", str(evx.FIXTURES)])
    gen.main()
    assert seen["out_dir"] == ev.EXPLORATORY_DIR / "eval_v21" / "predictions" and seen["n"] == 30
    assert seen["meta"]["certificacion"] == ev.EXPLORATORY_TAG
    assert seen["meta"]["huella_piloto_sha256"] == ev.pilot_fingerprint(evx.RECORDS, evx.FIXTURES)


def test_untokenizable_prediction_is_syntax_error_not_crash():
    from evaluation import evaluate_dev_v2 as ev
    ast_, cat, why = ev.validate_sql("SELECT si.id FROM sales_invoice si WHERE si.note = 'abierta")
    assert ast_ is None and cat == "SINTACTICO" and why
