#!/usr/bin/env python3
"""Evaluación INDEPENDIENTE de v2.1 (NO_CERTIFICADA): paquete ciego, validación, congelación y pre-registro.

Perfiles (versiones del paquete; ninguno se sobrescribe):
  v1  20 casos complejos centrados en el planificador (paquete_autor_v1, congelado_v1). Se conserva tal cual.
  v2  60 casos generales por dificultad (20 BASICA, 20 INTERMEDIA, 20 AVANZADA) para la comparación de aprendizaje
      base / v2.0x / v2.1 SIN post-proceso (paquete_autor_v2, congelado_v2).

  ./venvQLoRA/bin/python src/benchmarks/independent_v21.py --step build --perfil v2
  XIYAN_LOCAL_PG_DSN=... ./venvQLoRA/bin/python src/benchmarks/independent_v21.py --step validate --perfil v2 \
      --submission X.jsonl
  XIYAN_LOCAL_PG_DSN=... ./venvQLoRA/bin/python src/benchmarks/independent_v21.py --step freeze --perfil v2 \
      --submission X.jsonl --revisado-por "<responsable>"
  ./venvQLoRA/bin/python src/benchmarks/independent_v21.py --step check-system

Los casos los redacta y verifica una persona distinta del autor del proyecto. Este módulo NO contiene casos: entrega
esquema, vocabulario y plantilla (sin SQL de DEV, de la evaluación adicional ni del TRAIN) y valida en PostgreSQL
local aislado lo que el autor entregue. El sistema evaluado (sistema_congelado.json, perfil v1) y los modelos de la
comparación (preregistro_comparacion_v2.json) quedan fijados por hash ANTES de recibir los casos. Nada de estos
conjuntos puede usarse para ajustar modelos, reglas ni TRAIN.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

TAG = "NO_CERTIFICADA"
OUT = ROOT / "data/candidates/v2.1_independent"
PACKAGE = OUT / "paquete_autor_v1"
FROZEN = OUT / "congelado_v1"
SYSTEM_LOCK = OUT / "sistema_congelado.json"
INSTRUCTIONS = ROOT / "docs/benchmarks/INSTRUCCIONES_AUTOR_INDEPENDIENTE_V21.md"
TRAIN_V21 = ROOT / "data/candidates/v2.1_struct_exploratory/train_v20x_635_mas_149.jsonl"
EVAL30 = ROOT / "data/candidates/v2.1_eval_extra/eval_30.jsonl"
PLANNER_R3_META = (ROOT / "outputs/exploratory_v20/plan_granularidad_v1_eval30/predictions/"
                   "dev_v2_exploratorio_eval30_v21_plan_r3.meta.json")
REQUEST_KEYS = ("comparison", "conditions", "dimensions", "domain", "filters", "group_by", "intent", "limit",
                "metrics", "order_by", "subject", "time")
CATEGORIES = {"DOS_RUTAS": (4, 6), "JERARQUIA": (3, 5), "AGREGACION": (3, 5), "FUERA_ALCANCE": (3, 5)}
TOTAL = (15, 20)
SCENARIO_TYPES = ("DUPLICACION_IMPORTES", "ENTIDAD_SIN_ACTIVIDAD", "LIMITE_FECHAS", "ERROR_JOIN")
MIN_CASES_PER_TYPE = 5
DECLARATION = ("Redacté y verifiqué estos casos de forma independiente, sin ver consultas, respuestas ni resultados "
               "anteriores del proyecto.")
LEAK_REJECT = ("sql_exacto", "sql_normalizado", "esqueleto")
# Lo que el sistema evaluado necesita intacto: pesos v2.1, planificador r3 y su catálogo, generación y evaluación.
SYSTEM_FILES = {
    "adaptador_v21_pesos": "outputs/exploratory_v20/adapters/xiyansql_v21_struct_qv_constant_s42_exploratorio/epoch_1/"
                           "adapter_model.safetensors",
    "adaptador_v21_config": "outputs/exploratory_v20/adapters/xiyansql_v21_struct_qv_constant_s42_exploratorio/epoch_1/"
                            "adapter_config.json",
    "planificador_r3": "src/evaluation/plan_two_routes_v21.py",
    "catalogo_metricas_planificador": "src/data/struct_v20_exploratory.py",
    "generador": "src/evaluation/generate_dev_v2.py",
    "configuracion_generacion": "configs/generation_dev_v2.yaml",
    "evaluador": "src/evaluation/evaluate_dev_v2.py",
    "plantilla_prompt": "src/evaluation/evaluate_exact_match_xiyansql.py",
}

# --------------------------------------------------------------------------- perfil v2: 60 casos por dificultad
PACKAGE_V2 = OUT / "paquete_autor_v2"
FROZEN_V2 = OUT / "congelado_v2"
PREREG_V2 = OUT / "preregistro_comparacion_v2.json"
INSTRUCTIONS_V2 = ROOT / "docs/benchmarks/INSTRUCCIONES_AUTOR_INDEPENDIENTE_V21_G60.md"
CATEGORIES_V2 = {"BASICA": (20, 20), "INTERMEDIA": (20, 20), "AVANZADA": (20, 20)}
SCENARIO_TYPES_V2 = ("LIMITE_FECHAS", "ERROR_JOIN", "DUPLICACION_IMPORTES", "ENTIDAD_SIN_ACTIVIDAD", "VALORES_NULOS",
                     "UMBRAL_FILTRO")
MIN_CASES_PER_TYPE_V2 = {"LIMITE_FECHAS": 12, "ERROR_JOIN": 15, "DUPLICACION_IMPORTES": 6,
                         "ENTIDAD_SIN_ACTIVIDAD": 6, "VALORES_NULOS": 6, "UMBRAL_FILTRO": 10}
# Mínimos de estructuras DETECTADAS en el sql_gold dentro de cada dificultad.
MIN_STRUCTURES_V2 = {"BASICA": {"WHERE": 12, "JOIN": 6},
                     "INTERMEDIA": {"GROUP_BY": 12, "FECHAS": 6, "HAVING": 2},
                     "AVANZADA": {"CTE": 4, "EXISTS": 4, "JERARQUIA": 3, "MULTIPLES_RELACIONES": 4}}
DIVERSITY_V2 = {"tablas_distintas_total": 12, "tablas_distintas_por_dificultad": 6, "max_casos_por_tabla": 24}
# Modelos de la comparación principal (sin post-proceso) y archivos que deben seguir intactos.
COMPARISON_FILES_V2 = {
    "adaptador_v20x_pesos": "outputs/exploratory_v20/adapters/xiyansql_v20x_struct_qv_constant_s42_exploratorio/epoch_1/"
                            "adapter_model.safetensors",
    "adaptador_v20x_config": "outputs/exploratory_v20/adapters/xiyansql_v20x_struct_qv_constant_s42_exploratorio/"
                             "epoch_1/adapter_config.json",
    "comparador": "src/evaluation/compare_dev_v2.py",
    "validador_paquete": "src/benchmarks/independent_v21.py",
}
# Valores que deben aparecer en las predicciones (verificados por compare_dev_v2 --preregistro).
EXPECTED_RUN_V2 = {"base_model_id": "XGenerationLab/XiYanSQL-QwenCoder-7B-2504",
                   "base_model_revision": "681ba8b35480da7fd297b40fd3bb1e709148df2b",
                   "chat_template_sha256": "cd8e9439f0570856fd70470bf8889ebd8b5d1107207f67a5efb46e342330527f"}


def profile(perfil: str = "v1") -> dict:
    """Parámetros de cada versión del paquete (leídos en tiempo de llamada)."""
    if perfil == "v1":
        return {"nombre": "v1", "package": PACKAGE, "frozen": FROZEN, "instructions": INSTRUCTIONS,
                "categories": CATEGORIES, "total": TOTAL, "types": SCENARIO_TYPES,
                "min_types": {t: MIN_CASES_PER_TYPE for t in SCENARIO_TYPES}, "id_re": r"IND21-\d{2}",
                "id_ejemplo": "IND21-01  (IND21-01 … IND21-20, únicos)", "leak_reject": LEAK_REJECT,
                "all_types_category": "DOS_RUTAS"}
    if perfil == "v2":
        return {"nombre": "v2", "package": PACKAGE_V2, "frozen": FROZEN_V2, "instructions": INSTRUCTIONS_V2,
                "categories": CATEGORIES_V2, "total": (60, 60), "types": SCENARIO_TYPES_V2,
                "min_types": MIN_CASES_PER_TYPE_V2, "id_re": r"IND60-\d{2}",
                "id_ejemplo": "IND60-01  (IND60-01 … IND60-60, únicos)",
                "leak_reject": ("sql_exacto", "sql_normalizado"), "all_types_category": None}
    raise SystemExit(f"Perfil desconocido: {perfil}")


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def rows(p: Path) -> list[dict]:
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


# =========================================================================== build: paquete ciego + pre-registro

def vocabulary() -> dict:
    """Vocabulario de las solicitudes del TRAIN v2.1 (solo nombres; ningún SQL) + definiciones de negocio."""
    from data.audit_contract_sql_consistency import parse_prompt
    from data.struct_v20_exploratory import M
    reqs = [parse_prompt(r["messages"][0]["content"])[0] for r in rows(TRAIN_V21)]
    reqs = [r for r in reqs if isinstance(r, dict)]
    cond = json.loads((ROOT / "configs/condition_catalog_v1.1_draft.json").read_text(encoding="utf-8"))["conditions"]

    def names(key, sub=None):
        out = set()
        for r in reqs:
            v = r.get(key)
            for x in (v if isinstance(v, list) else [v]):
                x = x.get(sub) if sub and isinstance(x, dict) else x
                if isinstance(x, str):
                    out.add(x)
        return sorted(out)
    metrics = names("metrics")
    return {
        "aviso": "Vocabulario conocido por el sistema. Puede usar otros nombres si los define en evidence.",
        "claves_solicitud": list(REQUEST_KEYS),
        "intents": names("intent"),
        "dominios": names("domain"),
        "dimensiones": names("dimensions"),
        "metricas": {m: (M[m][3] if m in M else "definición: descríbala en evidence") for m in metrics},
        "conceptos_fecha": names("time", "concept"),
        "campos_filtro": names("filters", "field"),
        "operadores_filtro": names("filters", "operator"),
        "condiciones": {c: {ctx: v["meaning"] for ctx, v in d["contexts"].items()} for c, d in cond.items()},
        "formato": {"time": {"concept": "<concepto>", "start": "AAAA-MM-DD", "end_exclusive": "AAAA-MM-DD",
                             "grain": "null | day | month"},
                    "filters": [{"field": "<campo>", "operator": "<op>", "value": "<valor>"}],
                    "order_by": [{"field": "<columna de salida>", "direction": "asc | desc"}],
                    "comparison": "null o un objeto que describa los dos periodos/grupos comparados"},
    }


def template(perfil: str = "v1") -> dict:
    p = profile(perfil)
    return {
        "_formato": "Una línea JSON por caso; la última línea es la declaración (ver instrucciones).",
        "id": p["id_ejemplo"],
        "categoria": " | ".join(p["categories"]),
        "pregunta": "Pregunta de negocio en español",
        "request": {k: "…" for k in REQUEST_KEYS},
        "evidence": "Definiciones de negocio en inglés (sin SQL y sin la lista de columnas de salida)",
        "sql_gold": "Una sola sentencia SELECT de PostgreSQL",
        "salida": ["columna_1", "columna_2", "…"],
        "tablas_esperadas": ["tabla_1", "tabla_2"],
        "escenarios": [{"nombre": "texto breve", "tipos": list(p["types"][:1]),
                        "datos": {"tabla": [{"columna": "valor"}]},
                        "esperado": [["valor col 1", "valor col 2"]]}],
        "errores_habituales": [{"tipo": "uno de " + " | ".join(p["types"]), "descripcion": "qué hace mal",
                                "sql": "SELECT incorrecto pero plausible"}],
        "notas": "opcional: ambigüedades o decisiones de interpretación",
    }


def coverage(perfil: str = "v1") -> dict:
    p = profile(perfil)
    out = {"total_casos": {"min": p["total"][0], "max": p["total"][1]},
           "categorias": {k: {"min": a, "max": b} for k, (a, b) in p["categories"].items()},
           "tipos_escenario": list(p["types"]),
           "minimo_casos_por_tipo": (MIN_CASES_PER_TYPE if perfil == "v1" else p["min_types"]),
           "por_caso": {"escenarios_min": 2, "errores_habituales_min": 2, "escenario_con_filas_min": 1}}
    if perfil == "v1":
        out["DOS_RUTAS_cubre_todos_los_tipos"] = True
    else:
        out["criterios_dificultad"] = {
            "BASICA": "sin agregaciones, GROUP BY, HAVING, CTE, subconsultas, EXISTS ni autouniones; como máximo 2 tablas",
            "INTERMEDIA": "con agregación o GROUP BY; sin CTE, EXISTS ni autouniones; como máximo 3 tablas",
            "AVANZADA": "con CTE, EXISTS/NOT EXISTS, jerarquía (autounión) o al menos 3 tablas relacionadas"}
        out["minimo_estructuras_por_dificultad"] = MIN_STRUCTURES_V2
        out["diversidad"] = DIVERSITY_V2
    return out


def system_hashes() -> dict:
    return {k: sha(ROOT / p) for k, p in SYSTEM_FILES.items()}


def comparison_hashes() -> dict:
    return {k: sha(ROOT / p) for k, p in COMPARISON_FILES_V2.items()}


def _write_package(p: dict, perfil: str, extra: dict | None = None) -> dict:
    from benchmarks.dev_v2_pilot.run_pilot import mschema, union_schema
    tables, fks = union_schema()
    pkg = p["package"]
    pkg.mkdir(parents=True)
    (pkg / "esquema_los_betos.mschema.txt").write_text(mschema(tables, fks, sorted(tables)) + "\n", encoding="utf-8")
    for name, obj in (("vocabulario_contrato.json", vocabulary()), ("plantilla_caso.json", template(perfil)),
                      ("cobertura_requerida.json", coverage(perfil))):
        (pkg / name).write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    shutil.copyfile(p["instructions"], pkg / p["instructions"].name)
    files = sorted(x.name for x in pkg.iterdir())
    man = {"paquete": pkg.name, "perfil": perfil, "certificacion": TAG,
           "fecha_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "archivos": {f: sha(pkg / f) for f in files}, "contiene_sql_de_casos_anteriores": False, **(extra or {})}
    (pkg / "MANIFIESTO_PAQUETE.json").write_text(json.dumps(man, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("->", pkg, files)
    return man


def step_build(perfil: str = "v1"):
    p = profile(perfil)
    if perfil == "v1":
        if PACKAGE.exists() or SYSTEM_LOCK.exists():
            raise SystemExit("El paquete o el pre-registro ya existen; no se sobrescriben")
        r3 = json.loads(PLANNER_R3_META.read_text(encoding="utf-8"))["planificacion"]["componente_sha256"]
        if sha(ROOT / SYSTEM_FILES["planificador_r3"]) != r3:
            raise SystemExit("El planificador actual no es el r3 evaluado; no se pre-registra")
        man = _write_package(p, perfil)
        lock = {"certificacion": TAG, "fecha_utc": man["fecha_utc"],
                "proposito": "Pre-registro: sistema evaluado en el conjunto independiente, fijado ANTES de recibir los "
                             "casos.",
                "modelo": "XiYanSQL v2.1 (xiyansql_v21_struct_qv_constant_s42_exploratorio)",
                "sistema": "v2.1 + planificador por granularidad r3 (post-proceso determinista)",
                "archivos": SYSTEM_FILES, "sha256": system_hashes(),
                "planificador_r3_sha256_registrado": r3,
                "reglas": ["Mismas predicciones v2.1 para modelo y sistema; el sistema solo añade el planificador r3.",
                           "Métricas del modelo en outputs/exploratory_v20/independiente_v21_modelo/ y del sistema en "
                           "outputs/exploratory_v20/independiente_v21_sistema/.",
                           "Prohibido ajustar el modelo, las reglas o el TRAIN con este conjunto."]}
        SYSTEM_LOCK.write_text(json.dumps(lock, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("->", SYSTEM_LOCK)
        return
    # v2: no toca sistema_congelado.json; lo exige intacto y añade el pre-registro de la comparación.
    if p["package"].exists() or PREREG_V2.exists():
        raise SystemExit("El paquete v2 o su pre-registro ya existen; no se sobrescriben")
    step_check_system()
    v1_man = PACKAGE / "MANIFIESTO_PAQUETE.json"
    man = _write_package(p, perfil, {"version_anterior": {"paquete": PACKAGE.name,
                                                          "manifiesto_sha256": sha(v1_man) if v1_man.exists() else None},
                                     "cambios": "60 casos generales por dificultad (20/20/20) para la comparación de "
                                                "aprendizaje; tipos de escenario ampliados; criterios de dificultad "
                                                "verificados en el sql_gold; mínimos de diversidad de tablas"})
    prereg = {"certificacion": TAG, "fecha_utc": man["fecha_utc"],
              "proposito": "Pre-registro de la comparación de aprendizaje, fijado ANTES de recibir los 60 casos.",
              "evaluacion_principal": {"modelos": {"base": "XiYanSQL-QwenCoder-7B-2504 sin adaptador",
                                                   "struct": "QLoRA v2.0x", "v21": "QLoRA v2.1"},
                                       "postproceso": "ninguno (sin reparación SQL ni planificación)",
                                       "referencia": "base",
                                       "metricas": ["EX", "EX_contrato", "EM estructural", "Precision", "Recall",
                                                    "F1 normalizado", "F1 estricto", "por dificultad",
                                                    "McNemar exacto", "IC95 bootstrap pareado", "IC95 Wilson"]},
              "evaluacion_secundaria": "v2.1 + planificador r3 sobre las MISMAS predicciones de v2.1",
              "sistema_congelado_sha256": sha(SYSTEM_LOCK),
              "archivos": COMPARISON_FILES_V2, "sha256": comparison_hashes(),
              "esperado_en_predicciones": EXPECTED_RUN_V2,
              "paquete_v2_manifiesto_sha256": sha(p["package"] / "MANIFIESTO_PAQUETE.json"),
              "reglas": ["Una única generación por modelo con los mismos prompts, parámetros y escenarios; se informa "
                         "tal como salga.",
                         "Prohibido ajustar modelos, reglas, TRAIN o casos a partir de estos resultados."]}
    PREREG_V2.write_text(json.dumps(prereg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("->", PREREG_V2)


def step_check_system() -> dict:
    lock = json.loads(SYSTEM_LOCK.read_text(encoding="utf-8"))
    now = system_hashes()
    diff = sorted(k for k, v in lock["sha256"].items() if now.get(k) != v)
    if diff:
        raise SystemExit(f"El sistema cambió desde el pre-registro: {diff}; no se puede evaluar en las mismas condiciones")
    print("Sistema idéntico al pre-registro:", ", ".join(sorted(now)))
    if PREREG_V2.exists():
        pre = json.loads(PREREG_V2.read_text(encoding="utf-8"))
        cur = comparison_hashes()
        diff = sorted(k for k, v in pre["sha256"].items() if cur.get(k) != v)
        if diff or pre["sistema_congelado_sha256"] != sha(SYSTEM_LOCK):
            raise SystemExit(f"La comparación cambió desde su pre-registro: {diff or ['sistema_congelado']}")
        print("Comparación idéntica a su pre-registro:", ", ".join(sorted(cur)))
    return now


# =========================================================================== validación

def output_sentence(cols) -> str:
    return "Output columns, in this order: " + ", ".join(cols) + "."


def split_submission(lines: list[dict]) -> tuple[list[dict], dict | None]:
    decl = [l for l in lines if l.get("declaracion") is True]
    return [l for l in lines if l.get("declaracion") is not True], (decl[-1] if decl else None)


def structures(sql: str, tables) -> tuple[set, set]:
    """Estructuras detectadas en el SQL y tablas reales que usa (las CTE no cuentan como tablas)."""
    from sqlglot import exp
    from evaluation import evaluate_dev_v2 as ev
    ast = ev.validate_sql(sql)[0]
    if ast is None:
        return set(), set()
    used = {t.name for t in ast.find_all(exp.Table) if t.name in tables}
    sels = list(ast.find_all(exp.Select))
    s = set()
    if ast.find(exp.Join):
        s.add("JOIN")
    if any(x.args.get("where") for x in sels):
        s.add("WHERE")
    if ast.find(exp.AggFunc):
        s.add("AGREGACION")
    if any(x.args.get("group") for x in sels):
        s.add("GROUP_BY")
    if any(x.args.get("having") for x in sels):
        s.add("HAVING")
    if re.search(r"'\d{4}-\d{2}-\d{2}", sql) or ast.find(exp.DateTrunc) or ast.find(exp.Extract):
        s.add("FECHAS")
    if any(x.args.get("order") or x.args.get("limit") for x in sels):
        s.add("ORDER_LIMIT")
    if ast.find(exp.With) or ast.args.get("with") or ast.args.get("with_"):
        s.add("CTE")
    if ast.find(exp.Exists):
        s.add("EXISTS")
    for x in sels:
        names = [t.name for t in x.find_all(exp.Table) if t.find_ancestor(exp.Select) is x and t.name in tables]
        if len(names) != len(set(names)):
            s.add("JERARQUIA")
    if len(used) >= 3:
        s.add("MULTIPLES_RELACIONES")
    if any(q.find_ancestor(exp.Exists) is None for q in ast.find_all(exp.Subquery)):
        s.add("SUBCONSULTA")
    return s, used


def difficulty_ok(cat: str, s: set, used: set) -> bool:
    if cat == "BASICA":
        return not s & {"AGREGACION", "GROUP_BY", "HAVING", "CTE", "SUBCONSULTA", "EXISTS", "JERARQUIA"} and len(used) <= 2
    if cat == "INTERMEDIA":
        return bool(s & {"AGREGACION", "GROUP_BY"}) and not s & {"CTE", "EXISTS", "JERARQUIA"} and len(used) <= 3
    if cat == "AVANZADA":
        return bool(s & {"CTE", "EXISTS", "JERARQUIA", "MULTIPLES_RELACIONES"})
    return False


def check_package(cases: list[dict], decl: dict | None, perfil: str = "v1", tables=None) -> list[str]:
    """Comprobaciones del conjunto (sin PostgreSQL): tamaño, categorías, tipos, ids, declaración y (v2) cobertura."""
    pr = profile(perfil)
    p = []
    lo, hi = pr["total"]
    if not lo <= len(cases) <= hi:
        p.append(f"se esperan {lo}–{hi} casos (hay {len(cases)})" if lo != hi else f"se esperan {lo} casos (hay {len(cases)})")
    ids = [c.get("id") for c in cases]
    if len(set(ids)) != len(ids) or not all(isinstance(i, str) and re.fullmatch(pr["id_re"], i) for i in ids):
        p.append(f"ids duplicados o fuera del formato {pr['id_re']}")
    for cat, (a, b) in pr["categories"].items():
        n = sum(c.get("categoria") == cat for c in cases)
        if not a <= n <= b:
            p.append(f"{cat}: {n} casos (se piden {a}–{b})" if a != b else f"{cat}: {n} casos (se piden {a})")
    if any(c.get("categoria") not in pr["categories"] for c in cases):
        p.append("categoría desconocida")
    for t in pr["types"]:
        n = sum(any(t in s.get("tipos", []) for s in c.get("escenarios", [])) for c in cases)
        if n < pr["min_types"][t]:
            p.append(f"tipo {t}: {n} casos (mínimo {pr['min_types'][t]})")
    if not decl or decl.get("texto") != DECLARATION or not decl.get("autor") or not decl.get("verificado_por") \
            or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(decl.get("fecha", ""))):
        p.append("falta la declaración de independencia completa (autor, verificado_por, fecha, texto exacto)")
    if perfil == "v2" and tables is not None:
        det = {c.get("id"): structures(c.get("sql_gold", ""), tables) for c in cases}
        for cat, mins in MIN_STRUCTURES_V2.items():
            mine = [det[c.get("id")][0] for c in cases if c.get("categoria") == cat]
            for st, m in mins.items():
                if sum(st in s for s in mine) < m:
                    p.append(f"{cat}: {sum(st in s for s in mine)} casos con {st} (mínimo {m})")
            used = set().union(*(det[c.get("id")][1] for c in cases if c.get("categoria") == cat)) if mine else set()
            if len(used) < DIVERSITY_V2["tablas_distintas_por_dificultad"]:
                p.append(f"{cat}: {len(used)} tablas distintas (mínimo {DIVERSITY_V2['tablas_distintas_por_dificultad']})")
        per_table = Counter(t for _, u in det.values() for t in u)
        if len(per_table) < DIVERSITY_V2["tablas_distintas_total"]:
            p.append(f"{len(per_table)} tablas distintas en total (mínimo {DIVERSITY_V2['tablas_distintas_total']})")
        over = sorted(t for t, n in per_table.items() if n > DIVERSITY_V2["max_casos_por_tabla"])
        if over:
            p.append(f"tablas usadas en más de {DIVERSITY_V2['max_casos_por_tabla']} casos: {over}")
    return p


def leak_sets() -> dict:
    """Firmas de DEV, evaluación adicional y TRAIN v2.1 (solo hashes; nunca se muestran al autor)."""
    from data.audit_contract_sql_consistency import parse_prompt
    from data.leakage_audit_v20 import collect, keys
    sets, _ = collect()
    prev = [k for _, k in sets["P"]]  # DEV
    prev += [keys(r["request"], r["sql"]) for r in rows(EVAL30)]
    prev += [keys(parse_prompt(r["messages"][0]["content"])[0], r["messages"][1]["content"]) for r in rows(TRAIN_V21)]
    return {lvl: {k[lvl] for k in prev} for lvl in LEAK_REJECT + ("firma_plantilla",)}


def validate_case(ex, c: dict, tables, fks, leaks: dict, perfil: str = "v1") -> tuple[list[str], dict | None]:
    """→ (problemas, registro listo para congelar). Ejecuta en el IsolatedExecutor dado."""
    import psycopg
    from benchmarks.dev_v2_pilot.review_import import same_result
    from benchmarks.dev_v2_pilot.run_pilot import mschema
    from data.leakage_audit_v20 import keys
    from data.struct_v20_exploratory import tables_of
    from evaluation import evaluate_dev_v2 as ev
    from evaluation import plan_two_routes_v21 as pl
    from evaluation.contract_parity import render
    from evaluation.generate_dev_v2 import training_template
    from evaluation.pg_equivalence.schema import parse_mschema
    pr = profile(perfil)
    types = pr["types"]
    why = []
    req, gold, salida = c.get("request"), c.get("sql_gold", ""), c.get("salida") or []
    if not isinstance(req, dict) or sorted(req) != sorted(REQUEST_KEYS):
        return [f"request debe tener exactamente las claves {list(REQUEST_KEYS)}"], None
    for f in ("pregunta", "evidence"):
        if not c.get(f):
            why.append(f"falta {f}")
    if "Output columns" in c.get("evidence", ""):
        why.append("evidence no debe incluir la lista de salida (se añade automáticamente)")
    errs = c.get("errores_habituales") or []
    if len(errs) < 2 or any(e.get("tipo") not in types or not e.get("sql") for e in errs):
        why.append("se piden ≥2 errores habituales, cada uno con tipo válido y sql")
    for s in [gold] + [e.get("sql", "") for e in errs]:
        if ev.validate_sql(s)[1]:
            return why + [f"SQL inválido: {ev.validate_sql(s)[2]}"], None
    names = [t for t in tables_of(gold) if t in tables]
    if sorted(names) != sorted(c.get("tablas_esperadas") or []):
        why.append(f"tablas_esperadas {c.get('tablas_esperadas')} ≠ tablas del sql_gold {names}")
    if any(t not in tables for t in c.get("tablas_esperadas") or []):
        why.append("tablas_esperadas fuera del esquema")
    st, used = structures(gold, tables)
    if perfil == "v2" and not difficulty_ok(c.get("categoria"), st, used):
        why.append(f"el sql_gold no cumple el criterio de dificultad {c.get('categoria')} "
                   f"(estructuras detectadas: {sorted(st)}, tablas: {len(used)})")
    k = keys(req, gold)
    hit = [l for l in pr["leak_reject"] if k[l] in leaks.get(l, set())]
    if hit:
        why.append(f"demasiado parecido a material anterior del proyecto ({hit}); reformule la consulta")
    schema_text = mschema(tables, fks, names)
    tabs, tfks = parse_mschema(schema_text)
    ordered = bool(req.get("order_by"))
    scen_in = c.get("escenarios") or []
    if len(scen_in) < 2:
        why.append("se piden ≥2 escenarios")
    if pr["all_types_category"] and c.get("categoria") == pr["all_types_category"] \
            and not set(types) <= {t for s in scen_in for t in s.get("tipos", [])}:
        why.append(f"un caso {pr['all_types_category']} debe cubrir los cuatro tipos de escenario")
    ex.setup(tabs, tfks)
    scen, rows_any, killed = [], False, set()
    for i, s in enumerate(scen_in):
        if not s.get("tipos") or set(s["tipos"]) - set(types):
            why.append(f"escenario {i}: tipos inválidos")
        data = s.get("datos") or {}
        if set(data) - set(tabs):
            why.append(f"escenario {i}: tablas fuera de tablas_esperadas {sorted(set(data) - set(tabs))}")
            continue
        try:
            ex.load(ev._fixture_data(tabs, tfks, data))
            g = ex.query(gold)
        except (ValueError, psycopg.Error, RuntimeError) as e:
            why.append(f"escenario {i}: datos o sql_gold fallan: {str(e).splitlines()[0][:200]}")
            continue
        if list(g[0]) != list(salida):
            why.append(f"escenario {i}: columnas del sql_gold {list(g[0])} ≠ salida {salida}")
        if not same_result(g[0], g[1], salida, s.get("esperado", []), ordered):
            why.append(f"escenario {i}: el sql_gold no devuelve el resultado esperado calculado a mano")
        rows_any |= bool(g[1])
        for j, e in enumerate(errs):
            if e.get("tipo") in s.get("tipos", []):
                try:
                    if not ev.compare_results(g, ex.query(e["sql"]), ordered)["ex"]:
                        killed.add(j)
                except (psycopg.Error, RuntimeError):
                    killed.add(j)
        scen.append({"fixture": data, "expected_cols": salida, "expected": s.get("esperado", []), "ordered": ordered,
                     "tipos": s["tipos"], "nombre": s.get("nombre", "")})
    if scen_in and not rows_any:
        why.append("ningún escenario devuelve filas")
    missing = sorted(set(range(len(errs))) - killed)
    if missing:
        why.append(f"errores habituales {missing} no se distinguen en ningún escenario de su tipo")
    evidence = c.get("evidence", "").rstrip() + " " + output_sentence(salida)
    alcance = pl.plan(req, schema_text, evidence, "")  # informativo: ¿el planificador r3 lo trataría?
    rec = {"id": c["id"], "familia": c.get("categoria"), "pregunta": c.get("pregunta"), "request": req,
           "evidence": evidence, "db_schema": schema_text, "sql": gold, "tablas_esperadas": names, "salida": salida,
           "errores_habituales": errs, "certificacion": TAG, "revision_humana": "AUTOR_INDEPENDIENTE_DECLARADO",
           "alcance_planificador_r3": alcance["estado"],
           "comparte_firma_plantilla_previa": k["firma_plantilla"] in leaks.get("firma_plantilla", set()),
           "prompt": render(training_template(), req, schema_text, evidence)}
    if perfil == "v2":
        rec["dificultad"] = c.get("categoria")
        rec["estructuras_detectadas"] = sorted(st)
        rec["comparte_esqueleto_previo"] = k["esqueleto"] in leaks.get("esqueleto", set())
    return why, {"record": rec, "fixtures": scen}


def run_validation(submission: Path, dsn: str, perfil: str = "v1") -> tuple[dict, list[dict], dict, dict | None]:
    from benchmarks.dev_v2_pilot.run_pilot import union_schema
    from evaluation import evaluate_dev_v2 as ev
    from evaluation.pg_equivalence.runner import assert_local_dsn
    assert_local_dsn(dsn)
    cases, decl = split_submission(rows(submission))
    tables, fks = union_schema()
    problems = {"_paquete": check_package(cases, decl, perfil, tables)}
    leaks = leak_sets()
    records, fixtures = [], {}
    with ev.IsolatedExecutor(dsn) as ex:
        for c in cases:
            why, out = validate_case(ex, c, tables, fks, leaks, perfil)
            if why:
                problems[c.get("id", "?")] = why
            if out:
                records.append(out["record"])
                fixtures[out["record"]["id"]] = out["fixtures"]
    if not any(problems.values()) and records:  # el evaluador debe reproducir el Gold en todos los casos
        cases_ev = [{"id": r["id"], "request": r["request"], "sql": r["sql"], "db_schema": r["db_schema"],
                     "fixtures": fixtures[r["id"]], "ordered": bool(r["request"].get("order_by"))} for r in records]
        res = ev.evaluate(cases_ev, {r["id"]: r["sql"] for r in records}, dsn, with_mutants=False)
        if res["resumen"]["EX"]["aciertos"] != len(records):
            problems["_paquete"].append("el evaluador no reproduce el sql_gold en todos los casos")
    problems = {k: v for k, v in problems.items() if v}
    return problems, records, fixtures, decl


def summary(records, perfil: str = "v1") -> dict:
    out = {"casos": len(records),
           "por_categoria": {k: sum(r["familia"] == k for r in records) for k in profile(perfil)["categories"]},
           "alcance_planificador_r3": {s: sum(r["alcance_planificador_r3"] == s for r in records)
                                       for s in ("PLANIFICADO", "SIN_CAMBIO")},
           "comparten_firma_plantilla_previa": sum(r["comparte_firma_plantilla_previa"] for r in records)}
    if perfil == "v2":
        out["comparten_esqueleto_previo"] = {k: sum(r["familia"] == k and r["comparte_esqueleto_previo"]
                                                    for r in records) for k in CATEGORIES_V2}
    return out


def step_validate(submission: Path, perfil: str = "v1"):
    problems, records, _, _ = run_validation(submission, os.environ.get("XIYAN_LOCAL_PG_DSN", ""), perfil)
    rep = {"perfil": perfil, "archivo": submission.name, "sha256": sha(submission), "valido": not problems,
           "problemas": problems, "resumen": summary(records, perfil),
           "fecha_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    out = OUT / "validaciones" / f"validacion_{perfil}_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("x", encoding="utf-8") as fh:
        json.dump(rep, fh, ensure_ascii=False, indent=1)
    print(json.dumps(rep, ensure_ascii=False, indent=1))
    print("->", out)
    return rep


def step_freeze(submission: Path, revisado_por: str, perfil: str = "v1"):
    frozen = profile(perfil)["frozen"]
    if frozen.exists():
        raise SystemExit("Ya existe un conjunto congelado; no se sobrescribe")
    if not revisado_por:
        raise SystemExit("--revisado-por es obligatorio (responsable que revisó el paquete antes de congelar)")
    step_check_system()
    if perfil == "v2" and not PREREG_V2.exists():
        raise SystemExit("Falta el pre-registro de la comparación (--step build --perfil v2)")
    problems, records, fixtures, decl = run_validation(submission, os.environ.get("XIYAN_LOCAL_PG_DSN", ""), perfil)
    if problems:
        print(json.dumps(problems, ensure_ascii=False, indent=1))
        raise SystemExit("La entrega no supera la validación; no se congela nada")
    frozen.mkdir(parents=True)
    rec_p, fx_p = frozen / "casos.jsonl", frozen / "fixtures.json"
    with rec_p.open("x", encoding="utf-8") as fh:
        fh.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records))
    with fx_p.open("x", encoding="utf-8") as fh:
        json.dump(fixtures, fh, ensure_ascii=False, indent=1)
    from evaluation import evaluate_dev_v2 as ev
    man = {"perfil": perfil, "certificacion": TAG, "fecha_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "autor": decl["autor"], "verificado_por": decl["verificado_por"], "fecha_declaracion": decl["fecha"],
           "declaracion": decl["texto"], "revisado_por": revisado_por,
           "entrega": {"archivo": submission.name, "sha256": sha(submission)},
           "archivos": {rec_p.name: sha(rec_p), fx_p.name: sha(fx_p)},
           "huella_exploratoria": ev.pilot_fingerprint(rec_p, fx_p),
           "sistema_congelado_sha256": sha(SYSTEM_LOCK), "validador_sha256": sha(Path(__file__)),
           "preregistro_comparacion_sha256": sha(PREREG_V2) if perfil == "v2" else None,
           "resumen": summary(records, perfil),
           "uso": "solo evaluación; prohibido ajustar modelo, reglas o TRAIN con estos casos"}
    with (frozen / "manifest.json").open("x", encoding="utf-8") as fh:
        json.dump(man, fh, ensure_ascii=False, indent=2)
    print(json.dumps(man, ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--step", choices=("build", "validate", "freeze", "check-system"), required=True)
    ap.add_argument("--perfil", choices=("v1", "v2"), default="v2")
    ap.add_argument("--submission", type=Path)
    ap.add_argument("--revisado-por", default="")
    a = ap.parse_args()
    if a.step in ("validate", "freeze") and not a.submission:
        raise SystemExit("--submission es obligatorio")
    {"build": lambda: step_build(a.perfil), "check-system": step_check_system,
     "validate": lambda: step_validate(a.submission, a.perfil),
     "freeze": lambda: step_freeze(a.submission, a.revisado_por, a.perfil)}[a.step]()


if __name__ == "__main__":
    main()
