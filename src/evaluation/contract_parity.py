#!/usr/bin/env python3
"""Pruebas de paridad del contrato: entrenamiento (T) vs inferencia en modeloQLoRA (I) vs producción (P).

  ./venvQLoRA/bin/python src/evaluation/contract_parity.py

Estados: PASA, FALLA, NO_VERIFICADO (sin evidencia; nunca se supone cómo funciona producción).
Producción solo se compara con ejemplos reales anonimizados en data/contract_parity/production_examples/*.json
(formato: data/contract_parity/production_example_TEMPLATE.json). No carga modelos ni tokenizadores; no accede al ERP.
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

STAGING = ROOT / "data/processed/v2.0_safe_base_400/train_xiyansql.jsonl"
V17 = ROOT / "data/processed/v1.7_json_v1.0_balanced/train_xiyansql.jsonl"
PROD_DIR = ROOT / "data/contract_parity/production_examples"
TEMPLATE_FILES = ["src/evaluation/evaluate_exact_match_xiyansql.py", "src/evaluation/evaluate_qlora_v163.py",
                  "src/evaluation/compare_input_modes.py"]
INFER_SCRIPTS = ["scripts/evaluar_metricas_sql_v1.py", "scripts/evaluar_ex_saldo_oct2026.py",
                 "scripts/sonda_saldo_warmstart_v183.py", "scripts/probar_prompt_saldo_ab_compacto.py",
                 "scripts/evaluar_v19_7.py", "src/evaluation/evaluate_exact_match_xiyansql.py",
                 "src/evaluation/evaluate_qlora_v163.py", "src/evaluation/compare_input_modes.py"]
SALDO_COLS = ["account_code", "account_type", "total_debit", "total_credit"]


# --------------------------------------------------------------------------- análisis de un prompt

def parts(text: str) -> dict:
    reqs = re.findall(r"〖用户问题〗\n(\{[^\n]*\})", text)
    m_s = re.search(r"〖数据库schema〗\n(.*?)\n\n〖参考信息〗", text, re.S)
    m_e = re.search(r"〖参考信息〗\n(.*?)\n\n〖用户问题〗", text, re.S)
    return {"delimitadores": sorted(set(re.findall(r"[〖【]([^〗】]+)[〗】]", text))),
            "usa_corchete_oficial": "【" in text, "solicitudes": reqs,
            "schema": m_s.group(1) if m_s else None, "evidence": m_e.group(1) if m_e else None,
            "orden": [s for s in re.findall(r"〖(用户问题|数据库schema|参考信息)〗", text)],
            "termina_en_sql": text.endswith("```sql")}


def canonical(req: dict) -> str:
    return json.dumps(req, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def serialization_ok(p: dict) -> bool:
    return len(p["solicitudes"]) == 2 and p["solicitudes"][0] == p["solicitudes"][1] and \
        canonical(json.loads(p["solicitudes"][0])) == p["solicitudes"][0]


MSCHEMA_LINE = re.compile(r"^\((\w+):([^,()]+(?:\(\d+(?:,\d+)?\))?)(, Primary Key)?(, Nullable)?\),?$")


def mschema_ok(schema: str) -> bool:
    if not schema or not schema.startswith("〖DB_ID〗 los_betos\n〖Schema〗\n"):
        return False
    in_table = False
    for line in schema.splitlines()[2:]:
        if line.startswith("# Table: ") or line in ("[", "]") or line.startswith("〖Foreign keys〗") or \
                re.fullmatch(r"\w+\.\w+=\w+\.\w+", line):
            in_table = line == "[" or (in_table and line != "]")
            continue
        if not MSCHEMA_LINE.match(line):
            return False
    return True


# --------------------------------------------------------------------------- plantillas de inferencia (estático)

def extract_template(path: Path) -> str | None:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "PROMPT_TEMPLATE" for t in node.targets):
            return ast.literal_eval(node.value)
    return None


def render(template: str, req: dict, schema: str, evidence: str) -> str:
    fields = {"dialect": "PostgreSQL", "question": canonical(req), "db_schema": schema, "evidence": evidence,
              "request": canonical(req), "schema": schema}
    names = re.findall(r"\{(\w+)\}", template)
    return template.format(**{n: fields.get(n, "") for n in names})


def chat_template_calls(path: Path) -> list[dict]:
    """Llamadas a apply_chat_template: ¿solo mensaje 'user' y add_generation_prompt=True?"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "apply_chat_template":
            kw = {k.arg: k.value for k in node.keywords}
            agp = kw.get("add_generation_prompt")
            src = ast.get_source_segment(path.read_text(encoding="utf-8"), node) or ""
            out.append({"linea": node.lineno, "add_generation_prompt": isinstance(agp, ast.Constant) and agp.value,
                        "rol_system": "'system'" in src or '"system"' in src})
    return out


# --------------------------------------------------------------------------- diferencias deliberadas y producción

DELIBERATE = [
    {"script": "scripts/probar_prompt_saldo_ab_v184.py", "marca": "prompt.replace(OLD_EVIDENCE, NEW_EVIDENCE",
     "tipo": "EVIDENCIA", "documento": "LEEME_PROMPT_AB_V184.md",
     "cambio": "brazo B de la A/B v1.8.4: evidencia de saldo ampliada (proyección estricta de 4 columnas)",
     "uso": "solo diagnóstico A/B; no para seleccionar modelos en dev_v2"},
    {"script": "scripts/probar_prompt_saldo_ab_compacto.py", "marca": "prompt.replace(OLD_EVIDENCE, NEW_EVIDENCE",
     "tipo": "EVIDENCIA", "documento": None,
     "cambio": "variante compacta de la A/B v1.8.4 (evidencia ampliada)", "uso": "solo diagnóstico A/B"},
    {"script": "scripts/evaluar_ex_saldo_oct2026.py", "marca": ".replace(OLD_EVIDENCE, NEW_EVIDENCE",
     "tipo": "EVIDENCIA", "documento": "LEEME_EVALUADOR.md",
     "cambio": "evidencia ampliada + sustitución de código de cuenta y fechas; lee Neon",
     "uso": "ninguno bajo las restricciones actuales (usa Neon)"},
    {"script": "scripts/sonda_saldo_warmstart_v183.py", "marca": "prompt.replace(before, after)",
     "tipo": "PARAMETRIZACION_DE_VALORES", "documento": "LEEME_AJUSTE_RAPIDO_V183.md",
     "cambio": "solo fechas del período (aserción: 2 apariciones en el prompt)", "uso": "sonda de saldo"},
    {"script": "scripts/sonda_saldo_v183.py", "marca": "prompt.replace(before, after)",
     "tipo": "PARAMETRIZACION_DE_VALORES", "documento": None,
     "cambio": "solo fechas del período (aserción: 2 apariciones en el prompt)", "uso": "sonda de saldo"},
]
ROUTES = ("saldo_cuenta", "familia", "libre")
ELEMENTS = ("serializacion_json", "chat_template", "delimitadores", "orden_secciones", "m_schema", "evidence",
            "proyeccion", "filtros")
INTAKE_REQUIRED = ("ruta", "anonimizado", "suministrado_por", "fecha", "prompt_text", "mensajes_chat",
                   "add_generation_prompt")
V184_EVIDENCE_MARK = "Return only account_code, account_type, total_debit, total_credit"


def intake_problems(ex: dict) -> list[str]:
    errs = [f"falta {k}" for k in INTAKE_REQUIRED if ex.get(k) in (None, "")]
    if ex.get("ruta") not in ROUTES:
        errs.append(f"ruta debe ser una de {ROUTES}")
    if ex.get("anonimizado") is not True:
        errs.append("anonimizado debe ser true")
    blob = json.dumps(ex, ensure_ascii=False)
    if re.search(r"\b\d{11}\b", blob):
        errs.append("posible RUC real (11 dígitos): anonimizar")
    if re.search(r"(postgres(ql)?|mysql)://|password|apikey|api_key|secret", blob, re.I):
        errs.append("posible credencial o cadena de conexión")
    if str(ex.get("prompt_text", "")).startswith("<"):
        errs.append("prompt_text sigue siendo el marcador de la plantilla")
    return errs


def check_production_example(ex: dict, ctx: dict) -> dict:
    """Compara un ejemplo real anonimizado con el contrato de entrenamiento. → {elemento: (estado, detalle)}."""
    p = parts(ex["prompt_text"])
    out = {"serializacion_json": ("PASA" if serialization_ok(p) else "FALLA", "")}
    msgs = ex.get("mensajes_chat") or []
    out["chat_template"] = ("PASA" if [m.get("role") for m in msgs] == ["user"] and
                            msgs[0].get("content") == ex["prompt_text"] and ex.get("add_generation_prompt") is True
                            else "FALLA", "solo mensaje user, idéntico a prompt_text, add_generation_prompt=True")
    out["delimitadores"] = ("PASA" if not p["usa_corchete_oficial"] and p["delimitadores"] else "FALLA",
                            p["delimitadores"])
    out["orden_secciones"] = ("PASA" if {tuple(p["orden"])} == ctx["orders"] and p["termina_en_sql"] else "FALLA", "")
    if not mschema_ok(p["schema"]):
        out["m_schema"] = ("FALLA", "formato M-Schema inválido")
    elif p["schema"] in ctx["train_schemas"]:
        out["m_schema"] = ("PASA", "idéntico a un bloque de entrenamiento")
    else:
        out["m_schema"] = ("FALLA", "formato válido pero distinto byte a byte de los bloques de entrenamiento")
    evs = ctx["saldo_evidences"] if ex["ruta"] == "saldo_cuenta" else ctx["train_evidences"]
    if p["evidence"] in evs:
        out["evidence"] = ("PASA", "idéntica a una evidencia de entrenamiento")
    elif p["evidence"] and V184_EVIDENCE_MARK in p["evidence"]:
        out["evidence"] = ("FALLA", "producción usa la evidencia ampliada v1.8.4; el entrenamiento usa la original")
    else:
        out["evidence"] = ("FALLA", "evidencia ausente o distinta de las de entrenamiento")
    sql = ex.get("sql_generado_por_el_modelo") or ""
    if ex["ruta"] == "saldo_cuenta":
        declared = ex.get("proyeccion_esperada_por_produccion")
        out["proyeccion"] = (("PASA" if declared == SALDO_COLS else "FALLA", declared) if declared
                             else ("NO_VERIFICADO", "el ejemplo no declara la proyección exigida"))
    else:
        out["proyeccion"] = ("NO_VERIFICADO", "sin proyección de referencia para esta ruta")
    if sql and not sql.startswith("<"):
        status = bool(re.search(r"\b(je|journal_entry)\.status\b", sql))
        out["filtros"] = ("FALLA" if status else "PASA",
                          "el SQL del modelo no debe filtrar status (P-4 lo añade producción); postprocesado: "
                          + str(ex.get("postprocesado_produccion") or "no declarado"))
    else:
        out["filtros"] = ("NO_VERIFICADO", "el ejemplo no incluye el SQL generado")
    return out


# --------------------------------------------------------------------------- informe

def run() -> dict:
    from data.audit_contract_sql_consistency import parse_prompt
    rows = [json.loads(l) for l in STAGING.read_text(encoding="utf-8").splitlines() if l.strip()]
    prompts = [r["messages"][0]["content"] for r in rows]
    P = [parts(t) for t in prompts]
    res = {}

    def put(k, estado, detalle):
        res[k] = {"estado": estado, "detalle": detalle}

    # T (consistencia interna del entrenamiento)
    put("T.serializacion_json", "PASA" if all(serialization_ok(p) for p in P) else "FALLA",
        f"{sum(serialization_ok(p) for p in P)}/{len(P)} solicitudes compactas, ordenadas y duplicadas idénticas")
    put("T.delimitadores", "PASA" if all(not p["usa_corchete_oficial"] for p in P) else "FALLA",
        "todos usan 〖〗 (la plantilla oficial de XiYan usa 【】: verificar contra producción)")
    orders = {tuple(p["orden"]) for p in P}
    put("T.orden_secciones", "PASA" if len(orders) == 1 and all(p["termina_en_sql"] for p in P) else "FALLA",
        f"{len(orders)} secuencia(s) de secciones distinta(s) en {len(P)} prompts; todos terminan en ```sql: "
        f"{all(p['termina_en_sql'] for p in P)}")
    put("T.m_schema", "PASA" if all(mschema_ok(p["schema"]) for p in P) else "FALLA",
        f"{sum(mschema_ok(p['schema']) for p in P)}/{len(P)} bloques con formato M-Schema válido")
    saldo = [(r, parse_prompt(r["messages"][0]["content"])[0]) for r in rows if r["id"].startswith("LB-V183")]
    import sqlglot
    proj_ok = all([e.alias_or_name for e in sqlglot.parse_one(r["messages"][1]["content"], read="postgres").expressions]
                  == SALDO_COLS for r, _ in saldo)
    put("T.proyeccion_saldo", "PASA" if proj_ok else "FALLA", f"{len(saldo)} registros saldo con 4 columnas exactas")
    status_free = not any(re.search(r"\b(je|journal_entry)\.status\b", r["messages"][1]["content"]) for r in rows)
    filt = all(re.search(r"\baa\.code\s*=", r["messages"][1]["content"]) and q.get("filters") for r, q in saldo)
    put("T.filtros_obligatorios", "PASA" if status_free and filt else "FALLA",
        "sin journal_entry.status (P-4 lo añade producción según documentación); filtro de cuenta en saldo")
    # I (inferencia dentro de modeloQLoRA)
    tmpl_res = {}
    for f in TEMPLATE_FILES:
        t = extract_template(ROOT / f)
        if t is None:
            tmpl_res[f] = "sin PROMPT_TEMPLATE"
            continue
        ok = 0
        for r in rows[:100]:
            q, ev, _, _ = parse_prompt(r["messages"][0]["content"])
            sch = parts(r["messages"][0]["content"])["schema"]
            ok += render(t, q, sch, ev) == r["messages"][0]["content"]
        tmpl_res[f] = f"{ok}/100 prompts idénticos byte a byte"
    put("I.plantillas_inferencia", "PASA" if all(v.startswith("100/100") for v in tmpl_res.values()) else "FALLA",
        tmpl_res)
    calls = {f: chat_template_calls(ROOT / f) for f in INFER_SCRIPTS + ["src/data/prepare_training_data.py"]}
    bad = {f: c for f, c in calls.items() if any(not x["add_generation_prompt"] or x["rol_system"] for x in c
                                                 if f != "src/data/prepare_training_data.py")}
    put("I.chat_template", "PASA" if not bad else "FALLA",
        {"llamadas_revisadas": sum(len(c) for c in calls.values()), "con_diferencias": bad,
         "jinja_adaptadores_sha256_unicos": sorted({hashlib.sha256(p.read_bytes()).hexdigest()[:12]
                                                    for p in (ROOT / "outputs/adapters").glob("*/chat_template.jinja")})})
    # I.evidence: plantillas base (sin sustituciones) → evidencia de entrenamiento; scripts con cambios registrados
    put("I.evidence_plantillas_base", res["I.plantillas_inferencia"]["estado"],
        "las plantillas base reproducen la evidencia de entrenamiento byte a byte (ver I.plantillas_inferencia)")
    for d in DELIBERATE:
        src = (ROOT / d["script"]).read_text(encoding="utf-8") if (ROOT / d["script"]).exists() else ""
        doc = ROOT / "docs/historial" / d["documento"] if d["documento"] else None
        documented = bool(doc and doc.exists() and Path(d["script"]).stem in doc.read_text(encoding="utf-8"))
        if d["marca"] not in src:
            estado = "PASA"  # ya no aplica la modificación
        elif d["tipo"] == "PARAMETRIZACION_DE_VALORES":
            estado = "PARAMETRIZACION_DE_VALORES"
        else:
            estado = "DIFERENCIA_DELIBERADA" if documented else "DIFERENCIA_NO_DOCUMENTADA"
        put(f"D.{Path(d['script']).stem}", estado, {"cambio": d["cambio"], "documento": d["documento"] if documented
                                                   else None, "uso_permitido": d["uso"]})
    # I.prompts_dev_v2: los prompts del piloto siguen el formato de entrenamiento
    pil = [json.loads(l) for l in (ROOT / "data/candidates/dev_v2_pilot/pilot_20.jsonl").read_text(
        encoding="utf-8").splitlines() if l.strip()]
    pp = [parts(r["prompt"]) for r in pil]
    ok = [serialization_ok(x) and {tuple(x["orden"])} == orders and x["termina_en_sql"] and mschema_ok(x["schema"])
          and not x["usa_corchete_oficial"] for x in pp]
    put("I.prompts_dev_v2", "PASA" if all(ok) else "FALLA",
        f"{sum(ok)}/{len(pp)} prompts del piloto con serialización, delimitadores, orden y M-Schema de entrenamiento")
    # P (producción): por ruta; solo ejemplos reales anonimizados
    ctx = {"orders": orders, "train_schemas": {x["schema"] for x in P},
           "train_evidences": {parse_prompt(t)[1] for t in prompts},
           "saldo_evidences": {parse_prompt(r["messages"][0]["content"])[1] for r, _ in saldo}}
    examples = {}
    for f in sorted(PROD_DIR.glob("*.json")) if PROD_DIR.exists() else []:
        ex_ = json.loads(f.read_text(encoding="utf-8"))
        problems = intake_problems(ex_)
        if problems:
            put(f"P.archivo[{f.name}]", "FALLA", problems)
            continue
        examples.setdefault(ex_["ruta"], []).append((f.name, ex_))
    for ruta in ROUTES:
        if ruta not in examples:
            for k in ELEMENTS:
                put(f"P.{ruta}.{k}", "NO_VERIFICADO", "sin ejemplo real anonimizado de esta ruta")
            continue
        for name, ex_ in examples[ruta]:
            for k, (estado, det) in check_production_example(ex_, ctx).items():
                put(f"P.{ruta}.{k}[{name}]", estado, det)
    return res


def main():
    res = run()
    out = ROOT / "audits/contract_parity" / f"parity_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("x", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=2)
    for k, v in res.items():
        print(f"{k:32} {v['estado']:14} {v['detalle'] if not isinstance(v['detalle'], dict) else ''}")
    print("->", out.relative_to(ROOT))


if __name__ == "__main__":
    main()
