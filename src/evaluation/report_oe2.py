#!/usr/bin/env python3
"""Informe de métricas OE2 (EXPLORATORIO, NO_CERTIFICADO) a partir de informes y predicciones YA GUARDADOS.

  ./venvQLoRA/bin/python src/evaluation/report_oe2.py

Solo lectura: no genera, no ejecuta SQL y no recalcula EX (lo toma de evaluate_dev_v2). Reutiliza aggregate_prf
(evaluador) y wilson / mcnemar_exact / bootstrap_ci / _block / _paired (compare_dev_v2). Conjuntos separados: DEV
exploratorio (20) y evaluación adicional (30). Modelos sin post-proceso: base, v1.7, v2.0x, v2.1.
TS y VES: NO DISPONIBLE (ver informe). Salida: outputs/exploratory_v20/informe_oe2/<fecha>/ (nunca sobrescribe).
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from evaluation import compare_dev_v2 as cmp  # noqa: E402
from evaluation import evaluate_dev_v2 as ev  # noqa: E402

P = ROOT / "outputs/exploratory_v20"
MODELS = [("base", "Base"), ("v17", "QLoRA v1.7"), ("struct", "QLoRA v2.0x"), ("v21", "QLoRA v2.1")]
SETS = {
    "DEV20": {"titulo": "DEV exploratorio (20 casos)", "records": ROOT / "data/candidates/dev_v2_pilot/pilot_20.jsonl",
              "metrics": P / "comparacion_v21_dev/metrics", "label": "dev_{m}",
              "pred": P / "predictions/dev_v2_exploratorio_{m}.jsonl", "familia": "family_id"},
    "EVAL30": {"titulo": "Evaluación adicional (30 casos)", "records": ROOT / "data/candidates/v2.1_eval_extra/eval_30.jsonl",
               "metrics": P / "eval_v21_extra/metrics", "label": "eval30_{m}",
               "pred": P / "eval_v21_extra/predictions/dev_v2_exploratorio_eval30_{m}.jsonl", "familia": "familia"},
}
TRAINING = {"v17": ROOT / "outputs/metrics/xiyansql_v17_json_v10_balanced_full.json",
            "struct": P / "metrics/xiyansql_v20x_struct_qv_constant_s42_exploratorio.json",
            "v21": P / "metrics/xiyansql_v21_struct_qv_constant_s42_exploratorio.json"}
GOALS = {"EM": 0.75, "EX": 0.60, "VES": 0.60, "TS": 0.73}
CLAUSES = ev.CLAUSES + ("TOTAL",)


def rows(p: Path):
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def difficulty(sql: str, tables) -> str:
    """Criterios pre-registrados del paquete v2 (independent_v21), aplicados al Gold. Precedencia: CTE/EXISTS/
    jerarquía → AVANZADA; si no, INTERMEDIA; si no, BASICA; si no (≥3 tablas sin agregación) → AVANZADA."""
    from benchmarks import independent_v21 as ind
    s, used = ind.structures(sql, tables)
    if s & {"CTE", "EXISTS", "JERARQUIA"}:
        return "AVANZADA"
    for d in ("INTERMEDIA", "BASICA", "AVANZADA"):
        if ind.difficulty_ok(d, s, used):
            return d
    return "SIN_CLASIFICAR"


def load_set(key: str, tables) -> dict:
    cfg = SETS[key]
    recs = rows(cfg["records"])
    meta = {r["id"]: {"familia": r.get(cfg["familia"]), "dificultad": difficulty(r["sql"], tables)} for r in recs}
    out = {"modelos": {}, "casos": meta}
    for m, name in MODELS:
        lab = cfg["label"].format(m=m)
        rep_p = sorted(cfg["metrics"].glob(f"dev_v2_exploratorio_eval_{lab}_2*.json"))[-1]
        pred_p = Path(str(cfg["pred"]).format(m=m))
        pmeta = json.loads(pred_p.with_name(pred_p.name.removesuffix(".jsonl") + ".meta.json").read_text(encoding="utf-8"))
        out["modelos"][m] = {"nombre": name, "label": lab, "informe": rep_p, "pred": pred_p,
                             "rep": json.loads(rep_p.read_text(encoding="utf-8")), "meta": pmeta,
                             "sql": {x["id"]: x["sql"] for x in rows(pred_p)},
                             "pred_sha": hashlib.sha256(pred_p.read_bytes()).hexdigest()}
    # Mismas comprobaciones que la comparación principal (crudo, íntegro, mismos casos y parámetros).
    items = [(d["rep"], d["meta"], d["pred_sha"]) for d in out["modelos"].values()]
    cmp.compare_exploratory(items, [{"id": i} for i in meta], [d["label"] for d in out["modelos"].values()])
    return out


def components_table(rep: dict, ids: list[str]) -> list[dict]:
    out = []
    for mode in ("normalizado", "estricto"):
        per = [rep["casos"][i][f"prf_{mode}"] for i in ids]
        agg = ev.aggregate_prf(per)
        for c in CLAUSES:
            tp = g = p = 0
            for case in per:
                ks = ev.CLAUSES if c == "TOTAL" else (c,)
                tp += sum(case[k]["tp"] for k in ks)
                g += sum(case[k]["gold"] for k in ks)
                p += sum(case[k]["pred"] for k in ks)
            mi = agg[c]["micro"]
            out.append({"modo": mode, "clausula": c, "TP": tp, "FP": p - tp, "FN": g - tp,
                        "componentes_gold": g, "componentes_pred": p, "precision": mi["precision"],
                        "recall": mi["recall"], "f1_micro": mi["f1"], "f1_macro": agg[c]["macro_f1"],
                        "casos_activos": agg[c]["casos_activos"]})
    return out


def macro_pr(rep: dict, ids: list[str], mode: str) -> tuple:
    """Macro P y R (media por caso sobre TOTAL; solo casos con denominador > 0)."""
    ps, rs = [], []
    for i in ids:
        c = rep["casos"][i][f"prf_{mode}"]
        tp, g, p = (sum(c[k][x] for k in ev.CLAUSES) for x in ("tp", "gold", "pred"))
        if p:
            ps.append(tp / p)
        if g:
            rs.append(tp / g)
    return (sum(ps) / len(ps) if ps else None, sum(rs) / len(rs) if rs else None)


def validity(d: dict, ids: list[str]) -> dict:
    cats = Counter()
    valid = executable = 0
    for i in ids:
        _, cat, _ = ev.validate_sql(d["sql"].get(i, ""))
        valid += cat is None
        err = d["rep"]["casos"][i]["ejecucion"].get("error")
        executable += err is None
        if err:
            cats[err["categoria"]] += 1
    return {"casos": len(ids), "sql_valido_sqlglot": valid, "ejecutables": executable,
            "errores": dict(cats), "errores_sintacticos": cats.get("SINTACTICO", 0),
            "errores_semanticos": cats.get("SEMANTICO", 0)}


def pct(x):
    return "–" if x is None else f"{100 * x:.1f} %"


def ci(c):
    return "–" if not c or c[0] is None else f"[{100 * c[0]:.1f}; {100 * c[1]:.1f}]"


def compute():
    from benchmarks.dev_v2_pilot.run_pilot import union_schema
    tables, _ = union_schema()
    res = {}
    for key in SETS:
        s = load_set(key, tables)
        ids = sorted(s["casos"])
        groups = {"TOTAL": ids}
        for g in ("BASICA", "INTERMEDIA", "AVANZADA", "SIN_CLASIFICAR"):
            gi = [i for i in ids if s["casos"][i]["dificultad"] == g]
            if gi:
                groups[f"dificultad:{g}"] = gi
        if key == "EVAL30":
            for f in sorted({v["familia"] for v in s["casos"].values()}):
                groups[f"familia:{f}"] = [i for i in ids if s["casos"][i]["familia"] == f]
        mods = {}
        for m, d in s["modelos"].items():
            mods[m] = {"nombre": d["nombre"], "informe": str(d["informe"].relative_to(ROOT)),
                       "predicciones": str(d["pred"].relative_to(ROOT)),
                       "bloques": {g: cmp._block(d["rep"], gi) for g, gi in groups.items()},
                       "em_texto": sum(d["rep"]["casos"][i]["em_texto"] for i in ids),
                       "macro_PR": {mo: macro_pr(d["rep"], ids, mo) for mo in ("normalizado", "estricto")},
                       "macro_F1": {mo: ev.aggregate_prf([d["rep"]["casos"][i][f"prf_{mo}"] for i in ids])["TOTAL"]
                                    ["macro_f1"] for mo in ("normalizado", "estricto")},
                       "componentes": components_table(d["rep"], ids), "validez": validity(d, ids),
                       "longitud_media_sql_caracteres": sum(len(d["sql"].get(i, "")) for i in ids) / len(ids)}
        keys = [m for m, _ in MODELS]
        pares = {}
        for a_i, a in enumerate(keys):
            for b in keys[a_i + 1:]:
                pares[f"{s['modelos'][b]['nombre']} vs {s['modelos'][a]['nombre']}"] = {
                    g: cmp._paired(s["modelos"][a]["rep"], s["modelos"][b]["rep"], gi) for g, gi in groups.items()
                    if g == "TOTAL" or g.startswith("dificultad:")}
        res[key] = {"titulo": SETS[key]["titulo"], "n": len(ids), "grupos": {g: len(v) for g, v in groups.items()},
                    "modelos": mods, "pareadas": pares,
                    "escenarios_por_caso": Counter(len(v["fixtures"]) for v in
                                                   ev.load_exploratory_benchmark(SETS[key]["records"],
                                                                                 _fixtures(key))),
                    "params": s["modelos"]["v21"]["meta"]["parametros_generacion"]}
    train = {}
    for m, p in TRAINING.items():
        t = json.loads(p.read_text(encoding="utf-8"))
        train[m] = {k: t.get(k) for k in ("optimizer_steps", "train_loss_mean", "segundos_total_pasos",
                                          "peak_vram_gib", "max_input_tokens")}
        sp = t.get("segundos_por_paso")
        train[m]["segundos_por_paso_medio"] = sum(sp) / len(sp) if sp else None
        train[m]["registros_train"] = (t.get("exploratorio") or {}).get("registros")
        if train[m]["registros_train"] is None and t.get("config_path"):
            import yaml
            cfg = yaml.safe_load((ROOT / t["config_path"]).read_text(encoding="utf-8"))
            train[m]["registros_train"] = (cfg.get("dataset") or {}).get("train_examples")
    res["_entrenamiento"] = train
    res["_ts"], res["_ves"] = load_ts_ves()
    if res["_ts"]:  # coherencia: la suite TS contiene los escenarios originales, así que TS=1 ⇒ EX=1
        bad = [f"{k}/{m}/{i}" for k in SETS for m, _ in MODELS
               for i, v in res["_ts"]["conjuntos"][k]["modelos"][m]["por_caso"].items()
               if v["ts"] and not load_case_ex(res, k, m, i)]
        res["_ts_coherencia"] = "sin incoherencias" if not bad else f"INCOHERENCIAS: {bad}"
    return res


_EX_CACHE = {}


def load_case_ex(res, key, m, cid) -> bool:
    if (key, m) not in _EX_CACHE:
        rep = json.loads((ROOT / res[key]["modelos"][m]["informe"]).read_text(encoding="utf-8"))
        _EX_CACHE[(key, m)] = {i: c["ejecucion"]["ex"] for i, c in rep["casos"].items()}
    return _EX_CACHE[(key, m)][cid]


def _fixtures(key):
    return (ROOT / "data/candidates/dev_v2_pilot/pilot_20_fixtures.json" if key == "DEV20"
            else ROOT / "data/candidates/v2.1_eval_extra/eval_30_fixtures.json")


TS_DIR, VES_DIR = P / "oe2_ts_ves/ts", P / "oe2_ts_ves/ves"


def load_ts_ves() -> tuple[dict | None, dict | None]:
    """Últimos resultados de ts_local_v21 / ves_local_v21 (si existen); verifica la suite TS congelada."""
    ts = ves = None
    fs = sorted(TS_DIR.glob("resultados_*.json"))
    if fs:
        ts = json.loads(fs[-1].read_text(encoding="utf-8"))
        if ts["manifest_sha256"] != hashlib.sha256((TS_DIR / "manifest.json").read_bytes()).hexdigest():
            raise SystemExit("Resultados TS de otra suite")
        ts["_archivo"] = str(fs[-1].relative_to(ROOT))
    fs = sorted(VES_DIR.glob("resultados_*.json"))
    if fs:
        ves = json.loads(fs[-1].read_text(encoding="utf-8"))
        ves["_archivo"] = str(fs[-1].relative_to(ROOT))
    return ts, ves


def _status(val, goal, cii):
    ok = "Cumple" if val >= goal else "No cumple"
    if ok == "Cumple" and cii and cii[0] < goal:
        ok = "Cumple (solo estimación puntual; IC95 incluye valores bajo la meta)"
    return ok


def oe2_rows(res) -> list[dict]:
    out = []
    ts, ves = res.get("_ts"), res.get("_ves")
    for key in SETS:
        for m, d in res[key]["modelos"].items():
            b = d["bloques"]["TOTAL"]
            n = b["casos"]
            for met, val, num, den, cii in (("EM", b["EM_estructural"]["tasa"], b["EM_estructural"]["aciertos"], n,
                                             cmp.wilson(b["EM_estructural"]["aciertos"], n)),
                                            ("EX", b["EX"]["tasa"], b["EX"]["aciertos"], b["discriminantes"],
                                             b["EX"]["ic95_wilson"])):
                out.append({"conjunto": key, "modelo": d["nombre"], "metrica": met, "valor": val, "meta": GOALS[met],
                            "estado": _status(val, GOALS[met], cii), "consultas": den, "aciertos": num, "ic95": cii})
            if ts:
                t = ts["conjuntos"][key]["modelos"][m]
                cii = cmp.wilson(t["TS"], t["n"])
                out.append({"conjunto": key, "modelo": d["nombre"], "metrica": "TS", "valor": t["TS"] / t["n"],
                            "meta": GOALS["TS"], "estado": _status(t["TS"] / t["n"], GOALS["TS"], cii),
                            "consultas": t["n"], "aciertos": t["TS"], "ic95": cii})
            else:
                out.append({"conjunto": key, "modelo": d["nombre"], "metrica": "TS", "valor": None, "meta": GOALS["TS"],
                            "estado": "No medido (NO DISPONIBLE)", "consultas": 0, "aciertos": None, "ic95": None})
            if ves:
                v = ves["conjuntos"][key][m]
                val = v["VES"] / 100
                st = _status(val, GOALS["VES"], None) if v["fiable"] else \
                    "No fiable (criterios de estabilidad no superados): no se usa para el cumplimiento"
                out.append({"conjunto": key, "modelo": d["nombre"], "metrica": "VES", "valor": val, "meta": GOALS["VES"],
                            "estado": st, "consultas": v["n"], "aciertos": v["correctas_en_base_VES"],
                            "ic95": [v["VES_mitad_par"] / 100, v["VES_mitad_impar"] / 100], "fiable": v["fiable"]})
            else:
                out.append({"conjunto": key, "modelo": d["nombre"], "metrica": "VES", "valor": None, "meta": GOALS["VES"],
                            "estado": "No medido (NO DISPONIBLE)", "consultas": 0, "aciertos": None, "ic95": None})
    return out


DEFS = {
    "EM": "Exact Match estructural LOCAL: igualdad del AST de SQLGlot re-renderizado (postgres, identificadores "
          "normalizados). No es la Exact Set Match oficial de Spider. Unidad: consulta.",
    "EX": "Execution Accuracy: Gold y predicción en PostgreSQL local aislado sobre TODOS los escenarios del caso; acierto "
          "si coinciden nº de columnas, clase de tipo y valores (multiconjunto, o secuencia si se pide orden) en todos "
          "y la predicción no da error. Unidad: consulta (solo casos discriminantes).",
    "VES": "VES CLÁSICO adaptado a PostgreSQL local (no es BIRD oficial ni R-VES): 100·(1/N)·Σ 1(Vₙ=V̂ₙ)·"
           "√(media_limpia(t_gold/t_pred)). Base sintética de ≈2 M filas con FK validadas; equivalencia de resultados en "
           "esa base antes de medir; tiempo de servidor (EXPLAIN ANALYZE, TIMING OFF); 3 calentamientos, hasta 100 "
           "iteraciones con orden alternado y atípicos fuera de media ± 3σ; incorrectas = 0. Unidad: consulta.",
    "TS": "TS LOCAL adaptada a PostgreSQL (no es la TS oficial de Spider): acierto solo si la predicción coincide con "
          "el Gold en TODOS los escenarios de una suite por consulta = escenarios originales + bases aleatorias "
          "destiladas para distinguir al Gold de sus mutantes (Zhong, Yu y Klein, 2020), congelada por SHA-256 antes de "
          "ejecutar las predicciones. Unidad: consulta.",
}


def write_outputs(res, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=False)
    oe2 = oe2_rows(res)
    with (out_dir / "informe_oe2.json").open("x", encoding="utf-8") as fh:
        json.dump({"certificacion": "NO_CERTIFICADA", "resultados": res, "oe2": oe2}, fh, ensure_ascii=False, indent=1,
                  default=str)
    with (out_dir / "metricas_por_modelo.csv").open("x", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["conjunto", "modelo", "grupo", "metrica", "valor", "numerador", "denominador", "ic95_inf",
                    "ic95_sup", "certificacion"])
        for key in SETS:
            for d in res[key]["modelos"].values():
                for g, b in d["bloques"].items():
                    for met, v, num, den, c in (
                            ("EX", b["EX"]["tasa"], b["EX"]["aciertos"], b["discriminantes"], b["EX"]["ic95_wilson"]),
                            ("EX_contrato", b["EX_contrato"]["tasa"], b["EX_contrato"]["aciertos"], b["discriminantes"],
                             b["EX_contrato"]["ic95_wilson"]),
                            ("EM_estructural", b["EM_estructural"]["tasa"], b["EM_estructural"]["aciertos"], b["casos"],
                             cmp.wilson(b["EM_estructural"]["aciertos"], b["casos"])),
                            ("precision_normalizado_micro", b["precision_normalizado"], "", "", None),
                            ("recall_normalizado_micro", b["recall_normalizado"], "", "", None),
                            ("F1_normalizado_micro", b["F1_normalizado"], "", "", None),
                            ("precision_estricto_micro", b["precision_estricto"], "", "", None),
                            ("recall_estricto_micro", b["recall_estricto"], "", "", None),
                            ("F1_estricto_micro", b["F1_estricto"], "", "", None)):
                        w.writerow([key, d["nombre"], g, met, v, num, den, c[0] if c else "", c[1] if c else "",
                                    "NO_CERTIFICADA"])
                for mo in ("normalizado", "estricto"):
                    mp, mr = d["macro_PR"][mo]
                    for met, v in ((f"precision_{mo}_macro", mp), (f"recall_{mo}_macro", mr),
                                   (f"F1_{mo}_macro", d["macro_F1"][mo])):
                        w.writerow([key, d["nombre"], "TOTAL", met, v, "", "", "", "", "NO_CERTIFICADA"])
                va = d["validez"]
                for met in ("sql_valido_sqlglot", "ejecutables", "errores_sintacticos", "errores_semanticos"):
                    w.writerow([key, d["nombre"], "TOTAL", met, va[met] / va["casos"], va[met], va["casos"], "", "",
                                "NO_CERTIFICADA"])
        for met in ("VES", "TS"):
            w.writerow(["TODOS", "TODOS", "TOTAL", met, "NO_DISPONIBLE", "", "", "", "", "NO_CERTIFICADA"])
    with (out_dir / "componentes_sql.csv").open("x", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["conjunto", "modelo", "modo", "clausula", "TP", "FP", "FN", "componentes_gold", "componentes_pred",
                    "precision", "recall", "f1_micro", "f1_macro", "casos_activos"])
        for key in SETS:
            for d in res[key]["modelos"].values():
                for c in d["componentes"]:
                    w.writerow([key, d["nombre"], c["modo"], c["clausula"], c["TP"], c["FP"], c["FN"],
                                c["componentes_gold"], c["componentes_pred"], c["precision"], c["recall"],
                                c["f1_micro"], c["f1_macro"], c["casos_activos"]])
    md = render_report(res, oe2)
    (out_dir / "INFORME_OE2.md").write_text(md, encoding="utf-8")
    one = render_one_page(res, oe2)
    (out_dir / "RESUMEN_DOCENTE.md").write_text(one, encoding="utf-8")
    return one


def model_table(res, key) -> list[str]:
    L = ["| Métrica | " + " | ".join(d["nombre"] for d in res[key]["modelos"].values()) + " |",
         "|---|" + "---|" * len(MODELS)]
    ms = list(res[key]["modelos"].values())
    T = [d["bloques"]["TOTAL"] for d in ms]
    L.append("| EX (IC95 Wilson) | " + " | ".join(f"{b['EX']['aciertos']}/{b['discriminantes']} = {pct(b['EX']['tasa'])} "
                                                f"{ci(b['EX']['ic95_wilson'])}" for b in T) + " |")
    L.append("| EX_contrato | " + " | ".join(f"{b['EX_contrato']['aciertos']}/{b['discriminantes']} = "
                                           f"{pct(b['EX_contrato']['tasa'])}" for b in T) + " |")
    L.append("| EM estructural local | " + " | ".join(f"{b['EM_estructural']['aciertos']}/{b['casos']} = "
                                                     f"{pct(b['EM_estructural']['tasa'])}" for b in T) + " |")
    L.append("| EM texto normalizado | " + " | ".join(f"{d['em_texto']}/{res[key]['n']}" for d in ms) + " |")
    for mo in ("normalizado", "estricto"):
        L.append(f"| Precision micro ({mo}) | " + " | ".join(pct(b[f"precision_{mo}"]) for b in T) + " |")
        L.append(f"| **Recall / Sensibilidad micro ({mo})** | " + " | ".join(f"**{pct(b[f'recall_{mo}'])}**"
                                                                            for b in T) + " |")
        L.append(f"| F1 micro ({mo}) | " + " | ".join(pct(b[f"F1_{mo}"]) for b in T) + " |")
        L.append(f"| Precision / Recall / F1 macro ({mo}) | " + " | ".join(
            f"{pct(d['macro_PR'][mo][0])} / {pct(d['macro_PR'][mo][1])} / {pct(d['macro_F1'][mo])}" for d in ms) + " |")
    tot = [next(c for c in d["componentes"] if c["modo"] == "normalizado" and c["clausula"] == "TOTAL") for d in ms]
    L.append("| TP / FP / FN (normalizado, total) | " + " | ".join(f"{c['TP']} / {c['FP']} / {c['FN']}" for c in tot) + " |")
    L.append("| SQL válido (SQLGlot) | " + " | ".join(f"{d['validez']['sql_valido_sqlglot']}/{d['validez']['casos']}"
                                                  for d in ms) + " |")
    L.append("| Consultas ejecutables | " + " | ".join(f"{d['validez']['ejecutables']}/{d['validez']['casos']}"
                                                    for d in ms) + " |")
    L.append("| Errores sintácticos / semánticos | " + " | ".join(
        f"{d['validez']['errores_sintacticos']} / {d['validez']['errores_semanticos']}" for d in ms) + " |")
    L.append("| Longitud media del SQL (caracteres) | " + " | ".join(f"{d['longitud_media_sql_caracteres']:.0f}"
                                                                    for d in ms) + " |")
    return L


def render_report(res, oe2) -> str:
    fecha = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    L = [f"# Informe de métricas XiYanSQL — objetivo OE2 (EXPLORATORIO, NO CERTIFICADO) — {fecha}", "",
         "> **Estado.** Todas las cifras proceden de dos conjuntos exploratorios (DEV de 20 casos y evaluación "
         "adicional de 30 casos) **sin revisión humana independiente** ni certificación. No son un benchmark "
         "certificado y no se deben combinar entre sí. La evaluación principal es **sin post-proceso**.", "",
         "## 1. Condiciones", "",
         f"- Modelos: XiYanSQL-QwenCoder-7B-2504 base y adaptadores QLoRA v1.7, v2.0x y v2.1 (r=8, q/v).",
         f"- Generación idéntica para los cuatro: {json.dumps(res['EVAL30']['params'])}; extracción `extract_sql_v1`; "
         "mismos prompts (plantilla de entrenamiento con M-Schema y evidence).",
         "- Evaluador `evaluate_dev_v2.py` en PostgreSQL local aislado (READ ONLY, esquema temporal).",
         f"- Escenarios por caso: DEV {dict(res['DEV20']['escenarios_por_caso'])}; adicional "
         f"{dict(res['EVAL30']['escenarios_por_caso'])} (nº de escenarios → nº de casos).",
         "- Dificultad: derivada del SQL Gold con los criterios pre-registrados del paquete independiente v2 "
         "(BASICA: sin agregación, ≤2 tablas; INTERMEDIA: agregación/GROUP BY sin CTE/EXISTS/jerarquía; AVANZADA: CTE, "
         "EXISTS, jerarquía o ≥3 tablas). No la asignó una persona.", ""]
    L += ["## 2. Tabla de cumplimiento OE2", "",
          "| Conjunto | Modelo | Métrica | Valor | Meta | Estado | Consultas | IC95 |", "|---|---|---|---|---|---|---|---|"]
    for r in oe2:
        L.append(f"| {r['conjunto']} | {r['modelo']} | {r['metrica']} | "
                 f"{'NO DISPONIBLE' if r['valor'] is None else pct(r['valor'])} | {pct(r['meta'])} | {r['estado']} | "
                 f"{r['consultas'] or '–'} | {ci(r['ic95'])} |")
    L += ["", "### Tabla final: cuatro métricas del OE2 + Precision, Recall y F1", ""] + final_table(res, oe2)
    L += ["", "**Definiciones y método:**", ""] + [f"- **{k}** — {v}" for k, v in DEFS.items()] + [""]
    for key in SETS:
        L += [f"## 3. {res[key]['titulo']}: todas las métricas", ""] + model_table(res, key) + [""]
        L += [f"### Por grupo ({res[key]['titulo']}) — EX, EX_contrato y F1 normalizado", "",
              "| Grupo | n | " + " | ".join(d["nombre"] for d in res[key]["modelos"].values()) + " |",
              "|---|---|" + "---|" * len(MODELS)]
        for g, n in res[key]["grupos"].items():
            if g == "TOTAL":
                continue
            cells = []
            for d in res[key]["modelos"].values():
                b = d["bloques"][g]
                cells.append(f"{b['EX']['aciertos']} ({b['EX_contrato']['aciertos']}) · {pct(b['F1_normalizado'])}")
            L.append(f"| {g} | {n} | " + " | ".join(cells) + " |")
        L += ["", f"### Comparación pareada de EX ({res[key]['titulo']})", "",
              "| Comparación | Grupo | ΔEX | IC95 bootstrap | Solo B acierta | Solo A acierta | McNemar p exacto |",
              "|---|---|---|---|---|---|---|"]
        for k, gs in res[key]["pareadas"].items():
            for g, p in gs.items():
                L.append(f"| {k} | {g} | {pct(p['delta_EX'])} | {ci(p['ic95_bootstrap'])} | {p['solo_B_acierta']} | "
                         f"{p['solo_A_acierta']} | {p['mcnemar_p_exacto']:.4f} |")
        L += ["", "Seis comparaciones por conjunto: con corrección de Bonferroni, α = 0,05/6 ≈ 0,0083.", "",
              f"### Precision, Recall y F1 por componente SQL — modo normalizado ({res[key]['titulo']})", "",
              "| Componente | " + " | ".join(f"{d['nombre']} P / R / F1 (TP·FP·FN)" for d in res[key]["modelos"].values())
              + " |", "|---|" + "---|" * len(MODELS)]
        for c in CLAUSES:
            cells = []
            for d in res[key]["modelos"].values():
                x = next(y for y in d["componentes"] if y["modo"] == "normalizado" and y["clausula"] == c)
                cells.append(f"{pct(x['precision'])} / {pct(x['recall'])} / {pct(x['f1_micro'])} "
                             f"({x['TP']}·{x['FP']}·{x['FN']})")
            L.append(f"| {c} | " + " | ".join(cells) + " |")
        L.append("")
    tr = res["_entrenamiento"]
    L += ["## 4. Métricas de entrenamiento, inferencia y eficiencia disponibles", "",
          "| Modelo | Ejemplos TRAIN | Pasos | Loss media | s/paso | Tiempo total (s) | VRAM pico (GiB) | Tokens máx. entrada |",
          "|---|---|---|---|---|---|---|---|"]
    names = dict(MODELS)
    for m, t in tr.items():
        f = lambda v, n=2: "–" if v is None else (f"{v:.{n}f}" if isinstance(v, float) else str(v))  # noqa: E731
        L.append(f"| {names[m]} | {f(t['registros_train'])} | {f(t['optimizer_steps'])} | {f(t['train_loss_mean'], 4)} | "
                 f"{f(t['segundos_por_paso_medio'], 1)} | {f(t['segundos_total_pasos'], 0)} | {f(t['peak_vram_gib'])} | "
                 f"{f(t['max_input_tokens'])} |")
    L += ["", "- Inferencia: decodificación voraz, `max_new_tokens=384`, GPU RTX 5060 Laptop (8 GB), nf4. **Latencia y "
          "tokens/s por consulta: NO REGISTRADOS** por el generador; no se estiman a partir de marcas de tiempo de "
          "archivos.", "- Tiempo de ejecución SQL: medido solo en la base VES (sección 5).", ""]
    L += ts_ves_section(res)
    L += ["## 6. Recall / Sensibilidad aplicada al proyecto", "", RECALL_TEXT, "",
          "## 7. Limitaciones", "", LIMITS, ""]
    return "\n".join(L)


def final_table(res, oe2) -> list[str]:
    L = ["| Conjunto | Modelo | EM (≥75 %) | EX (≥60 %) | TS local (≥73 %) | VES local (≥60 %) | Precision | "
         "Recall / Sensibilidad | F1 | EX_contrato |", "|---|---|---|---|---|---|---|---|---|---|"]
    mark = lambda r: ("–" if r["valor"] is None else pct(r["valor"])) + (  # noqa: E731
        " ✔" if r["estado"].startswith("Cumple") else " ✘" if r["estado"] == "No cumple" else
        " (no fiable)" if r["estado"].startswith("No fiable") else " (no medido)")
    for key in SETS:
        for d in res[key]["modelos"].values():
            row = {r["metrica"]: r for r in oe2 if r["conjunto"] == key and r["modelo"] == d["nombre"]}
            b = d["bloques"]["TOTAL"]
            L.append(f"| {key} | {d['nombre']} | {mark(row['EM'])} | {mark(row['EX'])} | {mark(row['TS'])} | "
                     f"{mark(row['VES'])} | {pct(b['precision_normalizado'])} | {pct(b['recall_normalizado'])} | "
                     f"{pct(b['F1_normalizado'])} | {pct(b['EX_contrato']['tasa'])} |")
    return L + ["", "✔ cumple la meta (estimación puntual) · ✘ no cumple · P/R/F1: micro, modo normalizado, unidad "
                "componente SQL.", ""]


def ts_ves_section(res) -> list[str]:
    ts, ves = res.get("_ts"), res.get("_ves")
    L = ["## 5. TS local y VES local: método, cobertura y resultados", ""]
    if ts:
        L += ["**TS local adaptada a PostgreSQL** (`src/evaluation/ts_local_v21.py`; resultados en "
              f"`{ts['_archivo']}`). No es la TS oficial de Spider (`taoyds/test-suite-sql-eval`, SQLite y suites "
              "publicadas para otros conjuntos).",
              "- Suite por consulta: escenarios originales + 60 bases aleatorias generadas desde el esquema del caso y las "
              "constantes del Gold (fechas ±1 día, números, cadenas; NULL en anulables; varias filas hijas por padre; tablas "
              "vacías), destiladas de forma voraz para distinguir al Gold de sus mutantes (typed_mutants: BORDE, "
              "PREDICADO, JOIN, NULL, EXISTS, AGREGADO, ORDEN, LIMIT) + 2 bases con resultado Gold no vacío. Se descartan "
              "bases donde el Gold falla o cuyo resultado depende del orden físico de las filas.",
              "- Construida y congelada con SHA-256 **antes** de leer predicciones; TS=1 solo si la predicción coincide "
              "con el Gold en todos los escenarios (misma comparación que EX).", "",
              "| Conjunto | Escenarios (orig. + sint.) | Mutantes distinguidos | Bases descartadas (Gold falla / orden ambiguo) | "
              "Casos con discriminación insuficiente |", "|---|---|---|---|---|"]
        for key, r in ts["conjuntos"].items():
            c = r["cobertura"]
            L.append(f"| {key} | {c['escenarios_totales']} ({c['escenarios_originales']} + {c['escenarios_sinteticos']}) | "
                     f"{c['mutantes_distinguidos']}/{c['mutantes']} | {c['bases_invalidas_gold_falla']} / "
                     f"{c['bases_orden_ambiguo']} | {', '.join(c['casos_discriminacion_insuficiente']) or 'ninguno'} "
                     f"(no distinguidos: {c['no_distinguidos_por_categoria'] or '–'}) |")
        L += ["", "| Conjunto | " + " | ".join(n for _, n in MODELS) + " |", "|---|" + "---|" * len(MODELS)]
        for key, r in ts["conjuntos"].items():
            L.append(f"| TS {key} | " + " | ".join(f"{r['modelos'][m]['TS']}/{r['modelos'][m]['n']} "
                                                  f"({pct(r['modelos'][m]['TS'] / r['modelos'][m]['n'])})"
                                                  for m, _ in MODELS) + " |")
        L += ["", f"Coherencia TS ⇒ EX (TS=1 implica EX=1): {res.get('_ts_coherencia', '–')}.", ""]
    if ves:
        b = ves["base"]
        L += ["**VES clásico adaptado a PostgreSQL local** (`src/evaluation/ves_local_v21.py`; resultados en "
              f"`{ves['_archivo']}`). No es un resultado oficial de BIRD ni R-VES.",
              f"- Base sintética: {b['filas_totales']:,} filas en 16 tablas (PostgreSQL {b['version_postgresql']}), "
              f"generada en {b['segundos_generacion']} s con semilla fija; {b['fk_validadas']} FK validadas por "
              "PostgreSQL; dominios de texto = valores por defecto + literales de los Gold; fechas 2024–2029.",
              f"- Protocolo: {json.dumps(ves['protocolo'], ensure_ascii=False)}.",
              "- La equivalencia Gold/predicción se verifica en la misma base antes de medir; las incorrectas aportan 0. "
              "El tiempo es el del servidor, sin red ni GPU.", "",
              "| Conjunto | Modelo | VES local | Correctas en base VES | VES mitades (par / impar) | Pares medibles "
              "(≥1 ms) | Mediana t_gold / t_pred (ms) | Fiable |", "|---|---|---|---|---|---|---|---|"]
        for key, ms in ves["conjuntos"].items():
            for m, n in MODELS:
                v = ms[m]
                f2 = lambda x: "–" if x is None else f"{x:.2f}"  # noqa: E731
                L.append(f"| {key} | {n} | {v['VES']:.1f} | {v['correctas_en_base_VES']}/{v['n']} | "
                         f"{v['VES_mitad_par']:.1f} / {v['VES_mitad_impar']:.1f} | {100 * v['pares_medibles']:.0f} % | "
                         f"{f2(v['mediana_gold_ms'])} / {f2(v['mediana_pred_ms'])} | {'sí' if v['fiable'] else 'NO'} |")
        L += ["", "VES puede superar 100 si las predicciones correctas son más rápidas que el Gold (cociente > 1). "
              "La corrección en la base VES puede diferir de EX: es otra base, con muchas más filas.", ""]
    return L


RECALL_TEXT = (
    "- **Unidad de comparación:** el *componente* SQL, es decir, un fragmento del árbol sintáctico de una cláusula: "
    "cada expresión del SELECT, la tabla del FROM, cada JOIN con su condición, cada condición unida por AND en "
    "WHERE/HAVING, cada expresión de GROUP BY, cada clave de ORDER BY y cada CTE. Gold y predicción se comparan como "
    "multiconjuntos por cláusula y por consulta, y los conteos se suman en todo el conjunto (micro).\n"
    "- **TP** = componentes de la predicción que también están en el Gold; **FP** = componentes predichos que no están "
    "en el Gold; **FN** = componentes del Gold que la predicción omitió.\n"
    "- **Precision** = TP / (TP + FP): de lo que el modelo escribió, cuánto era correcto.\n"
    "- **Recall o Sensibilidad** = TP / (TP + FN): de lo que la consulta correcta necesitaba (tablas, uniones, filtros, "
    "agrupaciones), cuánto incluyó el modelo. Un Recall bajo en JOIN o WHERE significa que el modelo **omite** uniones "
    "o filtros; un Recall alto con Precision baja indica que añade componentes de más.\n"
    "- **F1** = 2·P·R / (P + R). **Micro** suma TP/FP/FN de todas las consultas; **macro** promedia por consulta.\n"
    "- **Normalizado** ignora alias, calificación de columnas y el orden de operandos (=, <>, a>b ≡ b<a); **estricto** "
    "compara el texto del fragmento tal cual. No detecta equivalencias semánticas (BETWEEN ↔ >= AND <=, IN ↔ OR, "
    "subconsulta ↔ JOIN): esas solo las mide EX.\n"
    "- No es la sensibilidad de un clasificador binario: no hay una clase negativa; mide la cobertura de la estructura "
    "correcta. La medida de acierto **por consulta** es EX.")
LIMITS = (
    "- Muestras pequeñas (20 y 30 consultas): los intervalos de confianza son amplios.\n"
    "- Sin revisión humana independiente: los casos DEV y la evaluación adicional los redactó el autor del proyecto, el "
    "mismo que construyó los datos de entrenamiento v2.0x/v2.1 (separación verificada solo por firmas hash).\n"
    "- Una semilla de entrenamiento por modelo y decodificación voraz; un solo esquema (los_betos).\n"
    "- EM es local (AST normalizado), no la Exact Set Match oficial de Spider, y es más severa que esta; por eso el EM "
    "bajo no implica SQL incorrecto (EX lo mide).\n"
    "- TS y VES son adaptaciones LOCALES a PostgreSQL: la suite TS se genera desde el Gold y sus mutantes (no es la "
    "suite oficial de Spider) y VES se mide en una base sintética, con tiempos de servidor en un portátil (no es BIRD "
    "ni R-VES); no son comparables con cifras publicadas. Ningún resultado está certificado.")


def render_one_page(res, oe2) -> str:
    E, D = res["EVAL30"]["modelos"], res["DEV20"]["modelos"]
    def ex(d): b = d["bloques"]["TOTAL"]; return f"{b['EX']['aciertos']}/{b['discriminantes']} ({pct(b['EX']['tasa'])})"  # noqa: E701,E702
    def rc(d): return pct(d["bloques"]["TOTAL"]["recall_normalizado"])  # noqa: E704
    def em(d): b = d["bloques"]["TOTAL"]; return f"{b['EM_estructural']['aciertos']}/{b['casos']} ({pct(b['EM_estructural']['tasa'])})"  # noqa: E701,E702
    L = ["# XiYanSQL — resumen de métricas para OE2 (exploratorio, NO certificado)", "",
         "Modelo base XiYanSQL-QwenCoder-7B frente a sus ajustes QLoRA, sin post-proceso. Dos conjuntos exploratorios "
         "independientes entre sí: DEV (20 consultas) y evaluación adicional (30).", "",
         "| | Base | v1.7 | v2.0x | **v2.1** |", "|---|---|---|---|---|",
         "| EX, adicional (30) | " + " | ".join(ex(E[m]) for m, _ in MODELS) + " |",
         "| EX, DEV (20) | " + " | ".join(ex(D[m]) for m, _ in MODELS) + " |",
         "| Recall/Sensibilidad, adicional | " + " | ".join(rc(E[m]) for m, _ in MODELS) + " |",
         "| Recall/Sensibilidad, DEV | " + " | ".join(rc(D[m]) for m, _ in MODELS) + " |",
         "| F1 normalizado, adicional | " + " | ".join(pct(E[m]["bloques"]["TOTAL"]["F1_normalizado"]) for m, _ in MODELS) + " |",
         "| EM estructural, adicional | " + " | ".join(em(E[m]) for m, _ in MODELS) + " |", "",
         "**Cumplimiento OE2 (QLoRA v2.1):**", "", "| Métrica | Meta | DEV (20) | Adicional (30) |", "|---|---|---|---|"]
    for met in ("EM", "EX", "VES", "TS"):
        cells = []
        for key in SETS:
            r = next(x for x in oe2 if x["conjunto"] == key and x["modelo"] == "QLoRA v2.1" and x["metrica"] == met)
            cells.append("No medido" if r["valor"] is None else f"{pct(r['valor'])} — {r['estado']}")
        L.append(f"| {met} | ≥ {pct(GOALS[met])} | " + " | ".join(cells) + " |")
    pv = res["EVAL30"]["pareadas"]["QLoRA v2.1 vs Base"]["TOTAL"]
    pd = res["DEV20"]["pareadas"]["QLoRA v2.1 vs Base"]["TOTAL"]
    L += ["", f"**Aprendizaje por fine-tuning (v2.1 frente a base):** ΔEX = {pct(pv['delta_EX'])} en la evaluación "
          f"adicional (IC95 {ci(pv['ic95_bootstrap'])}, McNemar p = {pv['mcnemar_p_exacto']:.3f}) y "
          f"{pct(pd['delta_EX'])} en DEV (IC95 {ci(pd['ic95_bootstrap'])}, p = {pd['mcnemar_p_exacto']:.3f}).", "",
          "**Recall / Sensibilidad:** proporción de los componentes de la consulta correcta (tablas, uniones, filtros, "
          "agrupaciones, orden) que el modelo reproduce: TP / (TP + FN), con componentes comparados por cláusula tras "
          "normalizar alias.", "",
          "**Limitaciones:** 20 y 30 consultas, redactadas por el autor del proyecto sin revisión humana independiente; "
          "una semilla; EM local más estricta que la de Spider; TS y VES son adaptaciones locales a PostgreSQL (suite "
          "destilada desde el Gold y sus mutantes; base sintética de ≈2 M filas), no cifras oficiales de Spider ni "
          "BIRD. Ningún resultado está certificado.", "", "**Tabla final OE2 + Precision, Recall y F1:**", ""]
    L += final_table(res, oe2)
    return "\n".join(L)


def main():
    res = compute()
    out_dir = P / "informe_oe2" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    one = write_outputs(res, out_dir)
    print(one)
    print()
    print((out_dir / "INFORME_OE2.md").read_text(encoding="utf-8"))
    print("->", out_dir)


if __name__ == "__main__":
    main()
