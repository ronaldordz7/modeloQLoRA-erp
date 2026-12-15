"""Pruebas offline de src/evaluation/contract_parity.py (sin modelo, sin ERP, sin test congelado)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from evaluation.contract_parity import (canonical, chat_template_calls, extract_template, mschema_ok, parts,  # noqa: E402
                                        render, serialization_ok)

REQ = {"intent": "aggregate", "metrics": ["m"], "comparison": None}
SCHEMA = "〖DB_ID〗 los_betos\n〖Schema〗\n# Table: t\n[\n(id:INTEGER, Primary Key),\n(x:VARCHAR(20), Nullable)\n]"


def prompt(req_a=REQ, req_b=REQ, open_="〖", close="〗"):
    a = canonical(req_a) if isinstance(req_a, dict) else req_a
    b = canonical(req_b) if isinstance(req_b, dict) else req_b
    return (f"{open_}用户问题{close}\n{a}\n\n〖数据库schema〗\n{SCHEMA}\n\n〖参考信息〗\nev\n\n"
            f"〖用户问题〗\n{b}\n\n```sql")


def test_serialization_detects_unsorted_spaced_and_mismatched():
    assert serialization_ok(parts(prompt()))
    assert not serialization_ok(parts(prompt(req_b={**REQ, "limit": 5})))
    assert not serialization_ok(parts(prompt(req_a=json.dumps(REQ), req_b=json.dumps(REQ))))  # con espacios, sin ordenar


def test_official_brackets_are_flagged():
    assert parts(prompt(open_="【", close="】"))["usa_corchete_oficial"]
    assert not parts(prompt())["usa_corchete_oficial"]


def test_mschema_format():
    assert mschema_ok(SCHEMA)
    assert not mschema_ok(SCHEMA.replace("(id:INTEGER, Primary Key)", "id INTEGER PRIMARY KEY"))
    assert not mschema_ok(SCHEMA.replace("los_betos", "otra_db"))


def test_inference_templates_render_training_prompts_byte_identical():
    rows = [json.loads(l) for l in (ROOT / "data/processed/v2.0_safe_base_400/train_xiyansql.jsonl")
            .read_text(encoding="utf-8").splitlines()[:5]]
    from data.audit_contract_sql_consistency import parse_prompt
    t = extract_template(ROOT / "src/evaluation/evaluate_exact_match_xiyansql.py")
    for r in rows:
        text = r["messages"][0]["content"]
        q, ev, _, _ = parse_prompt(text)
        assert render(t, q, parts(text)["schema"], ev) == text


def test_chat_template_static_check(tmp_path):
    good = tmp_path / "g.py"
    good.write_text("tok.apply_chat_template([{'role':'user','content':p}], tokenize=False, add_generation_prompt=True)\n")
    bad = tmp_path / "b.py"
    bad.write_text("tok.apply_chat_template([{'role':'system','content':s},{'role':'user','content':p}], tokenize=False)\n")
    assert chat_template_calls(good) == [{"linea": 1, "add_generation_prompt": True, "rol_system": False}]
    c = chat_template_calls(bad)[0]
    assert not c["add_generation_prompt"] and c["rol_system"]


# --------------------------------------------------------------------------- recepción de ejemplos de producción

def _ctx_and_training_prompt():
    from evaluation.contract_parity import STAGING
    rows = [json.loads(l) for l in STAGING.read_text(encoding="utf-8").splitlines() if l.strip()]
    saldo = next(r for r in rows if r["id"].startswith("LB-V183"))
    text = saldo["messages"][0]["content"]
    p = parts(text)
    from data.audit_contract_sql_consistency import parse_prompt
    ctx = {"orders": {tuple(p["orden"])}, "train_schemas": {p["schema"]},
           "train_evidences": {parse_prompt(text)[1]}, "saldo_evidences": {parse_prompt(text)[1]}}
    return ctx, text, saldo["messages"][1]["content"]


def _example(text, sql, **kw):
    return {"ruta": "saldo_cuenta", "anonimizado": True, "suministrado_por": "responsable ERP", "fecha": "2026-11-07",
            "prompt_text": text, "mensajes_chat": [{"role": "user", "content": text}], "add_generation_prompt": True,
            "sql_generado_por_el_modelo": sql, "proyeccion_esperada_por_produccion":
            ["account_code", "account_type", "total_debit", "total_credit"], **kw}


def test_identical_production_example_passes_every_element():
    from evaluation.contract_parity import check_production_example, intake_problems
    ctx, text, sql = _ctx_and_training_prompt()
    ex = _example(text, sql)
    assert intake_problems(ex) == []
    assert {k: v[0] for k, v in check_production_example(ex, ctx).items()} == dict.fromkeys(
        ("serializacion_json", "chat_template", "delimitadores", "orden_secciones", "m_schema", "evidence",
         "proyeccion", "filtros"), "PASA")


def test_production_divergences_are_detected():
    from evaluation.contract_parity import V184_EVIDENCE_MARK, check_production_example
    ctx, text, sql = _ctx_and_training_prompt()
    ev_old = next(iter(ctx["saldo_evidences"]))
    patched = text.replace(ev_old, ev_old + " " + V184_EVIDENCE_MARK + "; omit ORDER BY unless requested.")
    r = check_production_example(_example(patched, sql), ctx)
    assert r["evidence"][0] == "FALLA" and "v1.8.4" in r["evidence"][1]
    sys_msgs = _example(text, sql, mensajes_chat=[{"role": "system", "content": "x"}, {"role": "user", "content": text}])
    assert check_production_example(sys_msgs, ctx)["chat_template"][0] == "FALLA"
    assert check_production_example(_example(text, sql + " AND je.status = 'P'"), ctx)["filtros"][0] == "FALLA"
    other = text.replace("(id:INTEGER, Primary Key)", "(id:INTEGER, Primary Key, Nullable)", 1)
    assert check_production_example(_example(other, sql), ctx)["m_schema"][0] == "FALLA"


def test_intake_rejects_unanonymized_or_placeholder_examples():
    from evaluation.contract_parity import intake_problems
    ctx, text, sql = _ctx_and_training_prompt()
    assert intake_problems(_example(text, sql, anonimizado=False))
    assert any("RUC" in e for e in intake_problems(_example(text + " 20123456789", sql)))
    assert intake_problems(_example("<texto exacto>", sql))
    assert intake_problems(_example(text, sql, ruta="otra"))


def test_deliberate_differences_are_classified_not_failed():
    from evaluation.contract_parity import run
    res = run()
    assert res["D.probar_prompt_saldo_ab_v184"]["estado"] == "DIFERENCIA_DELIBERADA"
    assert res["D.probar_prompt_saldo_ab_compacto"]["estado"] == "DIFERENCIA_NO_DOCUMENTADA"
    assert res["D.sonda_saldo_warmstart_v183"]["estado"] == "PARAMETRIZACION_DE_VALORES"
    assert res["I.prompts_dev_v2"]["estado"] == "PASA"
    assert all(res[f"P.{r}.evidence"]["estado"] == "NO_VERIFICADO" for r in ("saldo_cuenta", "familia", "libre"))
