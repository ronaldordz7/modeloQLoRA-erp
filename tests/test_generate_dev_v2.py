"""Generador dev_v2 con modelos SIMULADOS y benchmark sintético; integración con evaluate_dev_v2 (G6), comparación
entre modelos y utilidades de memoria. Sin pesos reales, sin GPU, sin tocar la certificación del piloto."""
import ast
import hashlib
import json
import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from evaluation import compare_dev_v2 as cmp  # noqa: E402
from evaluation import evaluate_dev_v2 as ev  # noqa: E402
from evaluation import generate_dev_v2 as gen  # noqa: E402
from test_evaluate_dev_v2 import CASES, DSN, build_benchmark, pg  # noqa: E402

GEN_CFG = yaml.safe_load(gen.GEN_CONFIG.read_text(encoding="utf-8"))
INFO = {"modelo": "A0", "base_model_id": "XGenerationLab/XiYanSQL-QwenCoder-7B-2504",
        "adaptador": {"ruta": "simulado", "semilla_entrenamiento": 42}}


class FakeBackend:
    """Modelo simulado: responde en el orden de las entradas (los prompts sintéticos pueden repetirse) con texto de
    chat que envuelve un SQL. Solo recibe el prompt."""

    def __init__(self, inputs, answers):
        self.queue = [(x["prompt"], answers[x["id"]]) for x in inputs]
        self.seen = []

    def describe(self):
        return {"base_model_revision": "simulada", "chat_template_sha256": "simulado", "versiones": {"torch": "n/a"}}

    def generate(self, prompt):
        expected_prompt, sql = self.queue[len(self.seen)]
        assert prompt == expected_prompt
        self.seen.append(prompt)
        return f"```sql\n{sql};\n```\nExplicación que debe descartarse."


def _generate(tmp_path, answers=None, label="A0_s42"):
    paths = build_benchmark(tmp_path)
    inputs = gen.load_generation_inputs(**paths)
    answers = answers or {cid: sql for cid, (sql, _) in CASES.items()}
    be = FakeBackend(inputs, answers)
    pred, meta = gen.run(inputs, be, INFO, GEN_CFG, label, 42, paths["manifest"], out_dir=tmp_path / "preds")
    return paths, inputs, be, pred, meta


# =========================================================================== entradas del generador

def test_generator_inputs_exclude_gold_and_match_training_template(tmp_path):
    paths = build_benchmark(tmp_path)
    inputs = gen.load_generation_inputs(**paths)
    assert [x["id"] for x in inputs] == list(CASES) and all(set(x) == {"id", "prompt"} for x in inputs)
    from evaluation.contract_parity import parts, serialization_ok
    for x in inputs:
        gold = CASES[x["id"]][0]
        assert gold not in x["prompt"] and gold[:30] not in x["prompt"]
        p = parts(x["prompt"])
        assert serialization_ok(p) and x["prompt"].endswith("```sql")


def test_generator_stops_before_loading_model_if_not_certified(tmp_path, monkeypatch):
    paths = build_benchmark(tmp_path, freeze=False)
    with pytest.raises(ev.BenchmarkRejected):
        gen.load_generation_inputs(**paths)

    def boom(*a, **k):
        raise AssertionError("no debe cargarse ningún modelo")
    monkeypatch.setattr(gen, "HFBackend", boom)
    monkeypatch.setattr(sys, "argv", ["generate_dev_v2.py", "--model", "base", *sum(
        ([f"--{k}", str(v)] for k, v in paths.items()), [])])
    with pytest.raises(SystemExit, match="detenida"):
        gen.main()


def test_real_pilot_is_refused_and_ledger_untouched():
    before = (ev.PILOT / "certification_ledger.jsonl").read_bytes()
    with pytest.raises(ev.BenchmarkRejected):
        gen.load_generation_inputs()
    assert (ev.PILOT / "certification_ledger.jsonl").read_bytes() == before


def test_forbidden_benchmark_paths(tmp_path):
    paths = build_benchmark(tmp_path)
    bad = tmp_path / "validation_xiyansql.jsonl"
    bad.write_bytes(paths["records"].read_bytes())
    with pytest.raises(ev.BenchmarkRejected):
        gen.load_generation_inputs(**{**paths, "records": bad})


def test_tampered_frozen_prompt_is_rejected(tmp_path):
    paths = build_benchmark(tmp_path)
    recs = [json.loads(l) for l in paths["records"].read_text().splitlines()]
    recs[0]["prompt"] = "otro prompt"
    paths["records"].write_text("".join(json.dumps(r) + "\n" for r in recs))
    with pytest.raises(ev.BenchmarkRejected, match="prompt congelado"):
        gen.load_generation_inputs(**paths)


# =========================================================================== variante de proyección (exploratoria)

def test_projection_variant_only_adds_block_and_keeps_schema_and_evidence(tmp_path):
    paths = build_benchmark(tmp_path)
    inputs = gen.load_generation_inputs(**paths)
    out, meta = gen.projection_variant_inputs(inputs, paths["records"], "proyeccion_v1")
    from evaluation.contract_parity import parts
    for a, b in zip(inputs, out):
        block = f"〖Projection contract〗\n{meta['variante_texto']}\n\n"
        assert b["prompt"].replace(block, "", 1) == a["prompt"] and b["prompt"].count(block) == 1
        pa, pb = parts(a["prompt"]), parts(b["prompt"])
        assert pa["schema"] == pb["schema"] and b["prompt"].endswith("```sql")
        assert b["prompt"].index(pa["evidence"]) < b["prompt"].index(block)
        assert CASES[a["id"]][0] not in b["prompt"]
    assert meta["prompts_base_sha256"] == hashlib.sha256("".join(x["prompt"] for x in inputs).encode()).hexdigest()
    assert set(meta["registro_proyeccion"]) == {x["id"] for x in inputs}


def test_projection_instruction_uses_only_policy_catalog():
    cat = gen.projection_catalog()
    text = gen.projection_instruction(cat)
    for pending in ("ruc", "document_number"):  # P-DIM PROPUESTA_TECNICA: no se aplica
        assert not re.search(rf"\b{pending}\b", text)
    for ent, fields in cat["entidades"].items():
        assert f"{ent}({', '.join(fields)})" in text
    assert "<dimension>_id" in text and "exact metric name" in text


def test_projection_log_flags_from_request_only():
    cat = gen.projection_catalog()
    ok = gen.projection_log({"intent": "aggregate", "dimensions": ["supply"], "group_by": ["supply"]}, cat)
    assert ok["estado"] == "DETERMINADA" and ok["marcas"] == []
    pdim = gen.projection_log({"intent": "aggregate", "dimensions": ["supplier"], "group_by": ["supplier"]}, cat)
    assert pdim["estado"] == "DEPENDE_P-DIM" and "ruc" in pdim["marcas"][0]["detalle"]
    unk = gen.projection_log({"intent": "aggregate", "dimensions": ["mesa"], "group_by": ["mesa"]}, cat)
    assert unk["estado"] == "AMBIGUA_SIN_CATALOGO"
    lst = gen.projection_log({"intent": "list", "dimensions": ["supply"], "group_by": []}, cat)
    assert lst["estado"] == "POSIBLE_P-ATTR/P-DIM-OPC"
    rol = gen.projection_log({"intent": "aggregate", "dimensions": ["parent_account"], "group_by": ["x"]}, cat)
    assert rol["estado"] == "AMBIGUA_ALIAS_ROL"


def test_projection_variant_requires_exploratory_track(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["generate_dev_v2.py", "--model", "base", "--variante-prompt", "proyeccion_v1"])
    with pytest.raises(SystemExit, match="solo se admite con --exploratorio"):
        gen.main()


def test_projection_variant_writes_to_separate_exploratory_dir(monkeypatch):
    seen = {}

    class Dummy:
        def __init__(self, *a, **k):
            pass

        def describe(self):
            return {}

    def fake_run(inputs, backend, info, gen_cfg, label, seed, manifest, out_dir, prefix, extra_meta):
        seen.update(out_dir=out_dir, meta=extra_meta, prompts=[x["prompt"] for x in inputs])
        return Path("p"), Path("m")
    monkeypatch.setattr(gen, "HFBackend", Dummy)
    monkeypatch.setattr(gen, "run", fake_run)
    monkeypatch.setattr(sys, "argv", ["generate_dev_v2.py", "--model", "base", "--exploratorio",
                                      "--variante-prompt", "proyeccion_v1", "--label", "x"])
    gen.main()
    assert seen["out_dir"] == ev.EXPLORATORY_DIR / "prompt_proyeccion_v1" / "predictions"
    assert seen["meta"]["variante_prompt"] == "proyeccion_v1" and seen["meta"]["certificacion"] == ev.EXPLORATORY_TAG
    assert all("〖Projection contract〗" in p for p in seen["prompts"])


# =========================================================================== modelos, chat template, extracción

def test_model_resolution_is_restricted():
    with pytest.raises(SystemExit):
        gen.resolve_model("v17", 42)  # modelos históricos: no admitidos
    with pytest.raises(SystemExit, match="No existe el adaptador"):
        gen.resolve_model("A0", 42)  # aún no hay adaptadores entrenados
    assert gen.resolve_model("base", None)["adaptador"] is None


def test_chat_inputs_user_only_with_generation_prompt():
    class Tok:
        def apply_chat_template(self, msgs, **kw):
            self.msgs, self.kw = msgs, kw
            return "ok"
    t = Tok()
    gen.chat_inputs(t, "P")
    assert t.msgs == [{"role": "user", "content": "P"}] and t.kw["add_generation_prompt"] is True


def test_extract_sql_is_the_established_rule():
    src = (ROOT / "scripts/sonda_saldo_warmstart_v183.py").read_text(encoding="utf-8")
    fn = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "extract_sql")
    ns = {"re": re}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "established", "exec"), ns)
    samples = ["```sql\nSELECT 1;\n```", "SELECT a FROM t; SELECT 2", "SQL: SELECT 1", "```sql\nSELECT x",
               "  texto ```SELECT y``` resto", "SELECT 'a;b' FROM t"]
    assert all(gen.extract_sql(s) == ns["extract_sql"](s) for s in samples)


def test_generation_parameters_are_fixed_and_greedy():
    g = GEN_CFG["generacion"]
    assert g == {"do_sample": False, "num_beams": 1, "max_new_tokens": 384, "repetition_penalty": 1.0}


# =========================================================================== integración con el evaluador (G6)

def test_generator_output_flows_into_evaluator_with_metadata(tmp_path):
    paths, inputs, be, pred, meta_p = _generate(tmp_path)
    assert all(CASES[i][0] not in p for p, i in zip(be.seen, CASES))  # el modelo nunca vio el Gold
    cases = ev.load_certified_benchmark(**paths)
    preds, meta = ev.load_predictions(pred, cases, paths["manifest"])
    assert set(preds) == {c["id"] for c in cases}
    assert meta["modelo"] == "A0" and meta["semilla"] == 42 and meta["parametros_generacion"]["do_sample"] is False
    for k in ("generation_config_sha256", "plantilla_prompt_sha256", "prompts_sha256", "manifest_sha256",
              "predicciones_sha256", "extraccion", "base_model_revision", "adaptador", "versiones"):
        assert meta[k] is not None, k
    res = ev.evaluate(cases, preds, None)
    assert res["resumen"]["EM_local_no_spider"]["em_estructural"] == 1.0


def _rewrite(pred, meta_p, lines):
    body = "".join(lines).encode()
    pred.write_bytes(body)
    meta = json.loads(meta_p.read_text())
    meta["predicciones_sha256"] = hashlib.sha256(body).hexdigest()
    meta_p.write_text(json.dumps(meta))


@pytest.mark.parametrize("kind", ["duplicada", "faltante", "ajena"])
def test_evaluator_rejects_duplicate_missing_or_foreign_predictions(tmp_path, kind):
    paths, _, _, pred, meta_p = _generate(tmp_path)
    lines = pred.read_text().splitlines(keepends=True)
    lines = {"duplicada": lines + lines[:1], "faltante": lines[1:],
             "ajena": lines + [json.dumps({"id": "SYN-9999", "sql": "SELECT 1"}) + "\n"]}[kind]
    _rewrite(pred, meta_p, lines)
    with pytest.raises(ev.PredictionsRejected, match={"duplicada": "duplicadas", "faltante": "faltantes",
                                                      "ajena": "fuera del manifiesto"}[kind]):
        ev.load_predictions(pred, ev.load_certified_benchmark(**paths), paths["manifest"])


def test_evaluator_rejects_tampered_file_missing_meta_or_other_manifest(tmp_path):
    paths, _, _, pred, meta_p = _generate(tmp_path)
    cases = ev.load_certified_benchmark(**paths)
    pred.write_text(pred.read_text().replace("SELECT", "select", 1))  # editada sin regenerar
    with pytest.raises(ev.PredictionsRejected, match="hash"):
        ev.load_predictions(pred, cases, paths["manifest"])
    other = tmp_path / "otro_manifest.json"
    other.write_text("{}")
    with pytest.raises(ev.PredictionsRejected):
        ev.load_predictions(pred, cases, other)
    meta_p.unlink()
    with pytest.raises(ev.PredictionsRejected, match="meta"):
        ev.load_predictions(pred, cases, paths["manifest"])


def test_generator_never_overwrites(tmp_path):
    paths, inputs, be, _, _ = _generate(tmp_path)
    with pytest.raises(SystemExit, match="no se sobrescribe"):
        gen.run(inputs, be, INFO, GEN_CFG, "A0_s42", 42, paths["manifest"], out_dir=tmp_path / "preds")


@pg
def test_generator_to_evaluator_ex_on_local_postgres(tmp_path):
    answers = {cid: sql for cid, (sql, _) in CASES.items()}
    answers["SYN-0003"] = answers["SYN-0003"].replace("SELECT c.nombre", "SELECT DISTINCT c.nombre")  # un fallo
    paths, _, _, pred, _ = _generate(tmp_path, answers)
    cases = ev.load_certified_benchmark(**paths)
    preds, _ = ev.load_predictions(pred, cases, paths["manifest"])
    s = ev.evaluate(cases, preds, DSN, with_mutants=False)["resumen"]["EX"]
    assert s["aciertos"] == 2 and s["denominador_discriminantes"] == 3 and s["no_discriminantes"] == ["SYN-0004"]


# =========================================================================== comparación entre modelos

def _report(model, seed, ex_by_case, manifest="m1"):
    casos = {cid: {"ejecucion": {"ex": v, "discriminante": True}} for cid, v in ex_by_case.items()}
    tot = {"micro": {"f1": 0.5}, "macro_f1": 0.5}
    return {"procedencia": {"manifest_sha256": manifest, "modelo": {"modelo": model, "semilla": seed}},
            "casos": casos,
            "resumen": {"EX": {"EX": sum(ex_by_case.values()) / len(ex_by_case), "EX_contrato": None},
                        "EM_local_no_spider": {"em_texto": 0.0, "em_estructural": 0.1},
                        "PRF": {"estricto": {"TOTAL": tot}, "normalizado": {"TOTAL": tot}}}}


def test_compare_models_paired_and_guards():
    ids = [f"C{i}" for i in range(10)]
    reps = [_report("A0", s, {i: k < 5 for k, i in enumerate(ids)}) for s in (42, 43)] + \
           [_report("B", s, {i: k < 8 for k, i in enumerate(ids)}) for s in (42, 43)]
    res = cmp.compare(reps, "A0")
    d = res["diferencias_vs_referencia"]["B"]
    assert d["delta_EX_media"] == pytest.approx(0.3) and d["gana"] == 3 and d["pierde"] == 0
    assert d["ic95_bootstrap"][0] <= 0.3 <= d["ic95_bootstrap"][1]
    assert res["modelos"]["B"]["EX"]["media"] == pytest.approx(0.8) and res["TS"] == "NO IMPLEMENTADO"
    with pytest.raises(SystemExit, match="manifiestos distintos"):
        cmp.compare(reps + [_report("A1", 42, {"C0": True}, manifest="m2")], "A0")
    with pytest.raises(SystemExit, match="semillas repetidas"):
        cmp.compare(reps + [_report("B", 42, {"C0": True})], "A0")


# =========================================================================== memoria (CPU, modelo de juguete)

def test_masked_logits_loss_equals_hf_loss_on_tiny_qwen2():
    import torch
    from transformers import Qwen2Config, Qwen2ForCausalLM
    from training.memory_utils_v2 import masked_lm_loss
    torch.manual_seed(0)
    cfg = Qwen2Config(vocab_size=97, hidden_size=32, intermediate_size=64, num_hidden_layers=2,
                      num_attention_heads=4, num_key_value_heads=2, max_position_embeddings=64,
                      tie_word_embeddings=False)
    model = Qwen2ForCausalLM(cfg).float()
    ids = torch.randint(0, 97, (1, 20))
    labels = ids.clone()
    labels[0, :13] = -100
    batch = {"input_ids": ids, "attention_mask": torch.ones_like(ids), "labels": labels}
    ref = model(**batch).loss
    ref.backward()
    g_ref = [p.grad.clone() for p in model.parameters()]
    model.zero_grad()
    got = masked_lm_loss(model, batch)
    got.backward()
    assert torch.allclose(ref, got, atol=1e-6)
    assert all(torch.allclose(a, p.grad, atol=1e-6) for a, p in zip(g_ref, model.parameters()))


def test_memory_estimate_components():
    from training.memory_utils_v2 import estimate
    c = {"vocab_size": 152064, "hidden_size": 3584, "intermediate_size": 18944, "num_hidden_layers": 28,
         "num_attention_heads": 28, "num_key_value_heads": 4, "tie_word_embeddings": False}
    full = estimate(c, 2_523_136, 818, 235)
    assert full["embed_y_lm_head"] == pytest.approx(2 * 152064 * 3584 * 4 / 1024 ** 3)
    assert estimate(c, 2_523_136, 818, 235, emb_fp32=False)["embed_y_lm_head"] == pytest.approx(
        full["embed_y_lm_head"] / 2)
    masked = estimate(c, 2_523_136, 818, 235, logits_solo_etiquetados=True)
    assert masked["logits_y_perdida"] < full["logits_y_perdida"] / 3
