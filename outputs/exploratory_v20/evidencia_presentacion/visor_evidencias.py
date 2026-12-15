#!/usr/bin/env python3
"""Visor de evidencias XiYanSQL (24 capturas, 8 etapas). Solo LEE resultados guardados: no entrena, no infiere, no
ejecuta PostgreSQL ni pruebas, no usa GPU ni red. Biblioteca estándar de Python únicamente.
Nunca abre el TEST ni la validación congelados (solo muestra su existencia por metadatos del sistema de archivos)."""
from __future__ import annotations

import csv
import glob
import hashlib
import json
import os
import sys
import textwrap
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
P = ROOT / "outputs/exploratory_v20"
M = ROOT / "outputs/metrics"
HUB = Path.home() / "modelos/huggingface-hub/models--XGenerationLab--XiYanSQL-QwenCoder-7B-2504"
HASHES = HERE / "hashes_fuentes.sha256"
STATE = HERE / ".ultima_captura"
W = 110
FROZEN = ["data/raw/xiyansql_v1.6.3/splits/test_7_frozen.jsonl",
          "data/raw/xiyansql_v1.6.3/splits/validation_7_frozen.jsonl",
          "data/processed/test_xiyansql.jsonl", "data/processed/validation_xiyansql.jsonl",
          "data/processed/v1.6.3_json_v1.0/validation_xiyansql.jsonl",
          "data/benchmarks/v1.8_gold/legacy_test_7_frozen.jsonl"]


# =========================================================================== utilidades de presentación

def latest(pattern: str) -> Path:
    fs = sorted(glob.glob(str(ROOT / pattern)))
    if not fs:
        raise FileNotFoundError(pattern)
    return Path(fs[-1])


def rel(p: Path) -> str:
    p = Path(p)
    try:
        return str(p.relative_to(ROOT))
    except ValueError:
        return str(p).replace(str(Path.home()), "~")


def j(p) -> dict:
    return json.loads(Path(p).read_text(encoding="utf-8"))


def jl(p) -> list:
    return [json.loads(x) for x in Path(p).read_text(encoding="utf-8").splitlines() if x.strip()]


def sha(p) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def mtime(p) -> str:
    return datetime.fromtimestamp(Path(p).stat().st_mtime).strftime("%Y-%m-%d %H:%M")


def pct(x, d=1):
    return "–" if x is None else f"{100 * x:.{d}f} %"


def recorded() -> dict:
    out = {}
    if HASHES.exists():
        for line in HASHES.read_text(encoding="utf-8").splitlines():
            if line.strip():
                h, path = line.split("  ", 1)
                out[path] = h
    return out


def table(headers, rows, widths=None):
    widths = widths or [max(len(str(h)), *(len(str(r[i])) for r in rows)) if rows else len(str(h))
                        for i, h in enumerate(headers)]
    while sum(widths) + 3 * len(widths) + 1 > W:  # reduce la columna más ancha hasta caber en W columnas
        k = widths.index(max(widths))
        widths[k] -= 1
    cut = lambda c, w: (c if len(c) <= w else c[:w - 1] + "…").ljust(w)  # noqa: E731
    fmt = lambda cells: "│ " + " │ ".join(cut(str(c), w) for c, w in zip(cells, widths)) + " │"  # noqa: E731
    sep = lambda l, m, r: l + m.join("─" * (w + 2) for w in widths) + r  # noqa: E731
    out = [sep("┌", "┬", "┐"), fmt(headers), sep("├", "┼", "┤")] + [fmt(r) for r in rows] + [sep("└", "┴", "┘")]
    return out


def kv(pairs):
    k = max(len(a) for a, _ in pairs)
    return [f"  {a.ljust(k)} : {b}" for a, b in pairs]


class Screen:
    def __init__(self, n, etapa, titulo):
        self.n, self.etapa, self.titulo, self.lines, self.sources = n, etapa, titulo, [], []

    def add(self, *ls):
        for x in ls:
            self.lines.extend(x if isinstance(x, list) else [x])

    def src(self, *paths, nota=""):
        for p in paths:
            self.sources.append((Path(p), nota))

    def render(self) -> str:
        e = ETAPAS[self.etapa]
        head = [("═" * W), f" XiYanSQL · EVIDENCIA {self.n:02d}/24 · ETAPA {self.etapa}/8 — {e[0]}".ljust(W),
                f" {self.titulo}".ljust(W),
                f" Periodo de la etapa (según fechas de archivos y metadatos): {e[1]}".ljust(W), "═" * W]
        rec = recorded()
        foot = ["─" * W, " FUENTES (archivos reales leídos por esta pantalla):"]
        for p, nota in self.sources:
            r = rel(p)
            if p.is_file():
                h = sha(p)
                st = "hash verificado ✔" if rec.get(r) == h else ("HASH DISTINTO ✘" if r in rec else "sin hash registrado")
                foot.append(f"  · {r}")
                foot.append(f"      modificado {mtime(p)} · sha256 {h[:16]}… · {st}" + (f" · {nota}" if nota else ""))
            else:
                foot.append(f"  · {r}  (directorio / metadatos)" + (f" · {nota}" if nota else ""))
        foot += [" Estado: EXPLORATORIO · NO CERTIFICADO · resultados guardados (ninguna ejecución nueva).", "═" * W]
        out = []
        home = str(Path.home())
        for line in head + [""] + self.lines + [""] + foot:
            line = line.replace(home, "~")  # sin rutas personales en pantalla
            if len(line) <= W or line.lstrip().startswith(("│", "┌", "├", "└")):
                out.append(line)
            else:  # texto largo: se parte respetando la sangría
                ind = " " * (len(line) - len(line.lstrip()) + 2)
                out += textwrap.wrap(line, W, subsequent_indent=ind, break_long_words=True)
        return "\n".join(out)


ETAPAS = {
    1: ("PUNTO DE PARTIDA: MODELO BASE Y DATOS INICIALES", "29-sep-2026 → 10-oct-2026"),
    2: ("ENTRENAMIENTOS DE OCTUBRE Y LÍNEA BASE v1.7", "10-oct-2026 → 12-oct-2026"),
    3: ("PRIMERAS MODIFICACIONES PARA MEJORAR EL MODELO", "12-oct-2026 → 07-nov-2026"),
    4: ("DIAGNÓSTICO Y BENCHMARK", "07-nov-2026 → 08-nov-2026"),
    5: ("ENTRENAMIENTO v2.0x", "08-nov-2026"),
    6: ("CORRECCIÓN Y NUEVO DATASET", "08-nov-2026"),
    7: ("MODELO FINAL v2.1", "08-nov-2026"),
    8: ("MÉTRICAS OE2 Y CIERRE", "08-nov-2026"),
}


def train_rows(m: dict, extra=()) -> list:
    keys = [("optimizer_steps", "Pasos de optimización"), ("train_examples_used", "Ejemplos usados"),
            ("training_examples", "Ejemplos usados"), ("train_loss_mean", "Loss media de entrenamiento"),
            ("training_loss_mean", "Loss media de entrenamiento"), ("validation_loss", "Loss de validación (7 históricos)"),
            ("peak_vram_gib", "VRAM pico (GiB)"), ("learning_rate", "Learning rate"), ("mode", "Modo")] + list(extra)
    out = []
    for k, lab in keys:
        if k in m and m[k] is not None:
            v = m[k]
            out.append((lab, f"{v:.4f}" if isinstance(v, float) else str(v)))
    return out


# =========================================================================== capturas

def c01():
    s = Screen(1, 1, "Modelo base XiYanSQL-QwenCoder-7B-2504 y receta QLoRA de partida")
    cfg_p = next(HUB.glob("snapshots/*/config.json"), None)
    rev = (HUB / "refs/main").read_text().strip() if (HUB / "refs/main").exists() else "no registrada"
    size = sum(f.stat().st_size for f in (HUB / "blobs").glob("*")) if (HUB / "blobs").exists() else 0
    pairs = [("Modelo", "XGenerationLab/XiYanSQL-QwenCoder-7B-2504"), ("Revisión (refs/main)", rev),
             ("Ubicación (fuera del proyecto)", rel(HUB)), ("Tamaño de los pesos", f"{size / 2**30:.1f} GiB (4 shards)")]
    if cfg_p:
        c = j(cfg_p)
        pairs += [("Arquitectura", ", ".join(c.get("architectures", []))), ("Capas", c.get("num_hidden_layers")),
                  ("Dimensión oculta", c.get("hidden_size")), ("Vocabulario", c.get("vocab_size")),
                  ("Tipo de pesos", c.get("torch_dtype")), ("Fecha del snapshot", mtime(cfg_p.parent))]
        s.src(cfg_p, nota="config del modelo (no son pesos)")
    s.add(" Modelo de partida (descargado antes del proyecto de ajuste):", kv([(a, str(b)) for a, b in pairs]), "")
    y = ROOT / "configs/qlora_v17_json_v10_balanced.yaml"
    vals = {}
    for line in y.read_text(encoding="utf-8").splitlines():
        t = line.strip()
        for k in ("quantization", "r", "alpha", "learning_rate", "max_length", "seed", "num_train_epochs"):
            if t.startswith(k + ":"):
                vals.setdefault(k, t.split(":", 1)[1].strip())
    s.add(" Receta QLoRA usada desde v1.7 (valores leídos de la configuración):",
          table(["Cuantización", "Rango r", "Alpha", "Módulos", "Learning rate", "Long. máx.", "Semilla"],
                [[vals.get("quantization"), vals.get("r"), vals.get("alpha"), "q_proj, v_proj", vals.get("learning_rate"),
                  vals.get("max_length"), vals.get("seed")]]),
          " Los adaptadores LoRA (~10 MB) NO contienen los 7B parámetros: requieren este modelo base.")
    s.src(y, nota="valores de configuración")
    return s


def c02():
    s = Screen(2, 1, "Datos iniciales v1.6.3: 100 ejemplos de entrenamiento y splits congelados")
    tr = ROOT / "data/raw/xiyansql_v1.6.3/splits/train_100.jsonl"
    pr = ROOT / "data/processed/train_xiyansql.jsonl"
    v163 = ROOT / "data/processed/v1.6.3_json_v1.0/train_xiyansql.jsonl"
    rows = [[rel(p), len(jl(p)), mtime(p)] for p in (tr, pr, v163)]
    s.add(" Conjuntos de entrenamiento iniciales (registros contados ahora):",
          table(["Archivo", "Registros", "Fecha del archivo"], rows), "",
          " Splits congelados (NO se abren; solo metadatos del sistema de archivos):",
          table(["Archivo congelado", "Tamaño (bytes)", "Fecha"],
                [[f, (ROOT / f).stat().st_size, mtime(ROOT / f)] for f in FROZEN if (ROOT / f).exists()]),
          " El TEST congelado no se usó en ninguna etapa de esta evaluación.")
    s.src(tr, pr, v163)
    return s


def c03():
    s = Screen(3, 1, "Primer smoke (10-oct) y primer entrenamiento completo v1.6.3 (100 ejemplos)")
    f = [M / "xiyansql_smoke_v1.json", M / "xiyansql_v163_json_v10_smoke.json", M / "xiyansql_v163_json_v10_full.json"]
    data = [j(x) for x in f]
    labs = ["smoke_v1", "v1.6.3 smoke", "v1.6.3 completo"]
    keys = ["mode", "optimizer_steps", "train_examples_used", "train_loss_mean", "validation_loss", "peak_vram_gib"]
    rows = [[lab, mtime(x)] + [("–" if d.get(k) is None else f"{d[k]:.4f}" if isinstance(d[k], float) else d[k])
                                for k in keys] for lab, x, d in zip(labs, f, data)]
    s.add(" Resultados guardados por el script de entrenamiento (JSON; no se re-ejecuta nada):",
          table(["Ejecución", "Fecha", "Modo", "Pasos", "Ejemplos", "Loss train", "Loss val.", "VRAM GiB"], rows),
          " Validación = 7 casos históricos (no el TEST).")
    s.src(*f)
    return s


def c04():
    s = Screen(4, 2, "Comparación A/B por ejecución: modelo base vs v1.6.3 (7 casos históricos)")
    a = M / "ab_execution_v1.6.3_20261010T194448Z.json"
    d = j(a)
    s.add(" Descripción guardada:", "   " + d.get("descripcion", "")[:W - 4], "",
          table(["Variante", "Coincide con el Gold", "Incorrecto"],
                [[k, v.get("coincide"), v.get("incorrecto")] for k, v in d["resumen"].items()]),
          " Variantes A/B tal como se registraron en el experimento de origen:",
          "   " + str(d.get("experimento_origen")))
    rows = []
    for x in ("xiyansql_base_json_exact_match.json", "xiyansql_v163_json_v10_exact_match.json"):
        m = j(M / x)["metrics"]
        rows.append([x.replace("xiyansql_", "").replace("_exact_match.json", ""),
                     f"{m['exact_match_textual']['correct']}/{m['exact_match_textual']['total']}",
                     f"{m['execution_accuracy_historical']['correct']}/{m['execution_accuracy_historical']['total']}"])
        s.src(M / x)
    s.add("", " Re-evaluación posterior (12-oct) con el mismo criterio:",
          table(["Modelo", "EM textual", "EX histórica"], rows))
    s.src(a)
    return s


def c05():
    s = Screen(5, 2, "Línea base v1.7 (balanced, 400 ejemplos): dataset, entrenamiento y ejecución")
    man = ROOT / "data/processed/v1.7_json_v1.0_balanced/dataset_manifest.json"
    full = M / "xiyansql_v17_json_v10_balanced_full.json"
    ex = M / "xiyansql_v17_json_v10_balanced_qlora_execution.json"
    md = j(man)
    s.add(" Dataset (manifiesto):", kv([("Versión", md.get("dataset_version")), ("Contrato", md.get("contract_version")),
                                       ("Registros TRAIN", len(jl(ROOT / "data/processed/v1.7_json_v1.0_balanced/train_xiyansql.jsonl"))),
                                       ("TEST congelado usado", md.get("frozen_test_used"))]), "",
          " Entrenamiento (resultado guardado, 11-oct):", kv(train_rows(j(full))), "")
    e = j(ex)["summary"]
    s.add(" Ejecución en PostgreSQL (7 casos históricos):",
          table(["Modelo", "Coincide", "Incorrecto"], [[k, v["coincide"], v["incorrecto"]] for k, v in e.items()]))
    s.src(man, full, ex)
    return s


def c06():
    s = Screen(6, 2, "Comparativa histórica en validación de 7 casos (12-oct): base, v1.6.3 y v1.7")
    rows = []
    for lab, x in (("Base", "xiyansql_base_json_exact_match.json"), ("v1.6.3", "xiyansql_v163_json_v10_exact_match.json"),
                   ("v1.7", "xiyansql_v17_json_v10_balanced_exact_match.json")):
        m = j(M / x)["metrics"]
        rows.append([lab, f"{m['exact_match_textual']['correct']}/7", f"{m['exact_match_normalized']['correct']}/7",
                     f"{m['execution_accuracy_historical']['correct']}/7 ({m['execution_accuracy_historical']['percent']} %)",
                     mtime(M / x)])
        s.src(M / x)
    s.add(table(["Modelo", "EM textual", "EM normalizada", "EX histórica", "Fecha"], rows),
          "", " Lectura: v1.7 pasa de 3/7 a 4/7 en ejecución; EM = 0 en todos (motiva métricas por componente).",
          " Muestra de 7 casos: solo orientativa.")
    return s


def c07():
    s = Screen(7, 3, "Experimento v1.7.1: 964 ejemplos (400 + 564 estructurales) y métricas")
    man = ROOT / "data/processed/v1.7.1_json_v1.0_semantic/dataset_manifest.json"
    full = M / "xiyansql_v171_json_v10_semantic_full.json"
    ex = M / "xiyansql_v171_json_v10_semantic_qlora_execution.json"
    em = M / "xiyansql_v171_json_v10_semantic_exact_match.json"
    log = ROOT / "outputs/logs/xiyansql_v171_semantic_full.log"
    md = j(man)
    s.add(kv([("Ejemplos v1.7 conservados", md.get("original_balanced_sft")),
              ("Nuevos candidatos estructurales", md.get("new_structural_candidates")), ("Total TRAIN", md.get("total_train"))]),
          "", " Entrenamiento (resultado guardado, 12-oct):", kv(train_rows(j(full))))
    e, m = j(ex)["summary"], j(em)["metrics"]
    s.add("", f" Ejecución 7 casos: base {e['base_json']['coincide']}/7 → v1.7.1 {e['qlora_json']['coincide']}/7 · "
              f"EM textual {m['exact_match_textual']['correct']}/7 · igual que v1.7 (sin mejora pese a 2,4× datos)")
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    head = [x for x in lines if x.startswith(("Modo:", "Experimento:", "Registros verificados", "trainable params"))]
    steps = [x for x in lines if x.startswith("Epoch ")]
    s.add("", f" Líneas REALES del log de entrenamiento ({len(steps)} pasos registrados):",
          ["   " + x for x in head] + ["   " + x for x in steps[:3]] + ["   …"] + ["   " + x for x in steps[-3:]])
    s.src(man, full, ex, em, log)
    return s


def c08():
    s = Screen(8, 3, "Experimento v1.8.3: datos incrementales (saldo de cuenta), warm-start y resultados")
    ds = [("v1.8.3_saldo_contract", "400 v1.7 + 24 contractuales"), ("v1.8.3_saldo_warmstart", "100 replay + 24 contractuales")]
    rows = []
    for d, desc in ds:
        p = ROOT / f"data/processed/{d}/train_xiyansql.jsonl"
        r = jl(p)
        c = Counter(x["id"][:9] for x in r)
        rows.append([d, len(r), ", ".join(f"{k}…: {v}" for k, v in c.items()), mtime(p)])
        s.src(p)
    s.add(table(["Dataset", "Registros", "Origen por prefijo de id", "Fecha"], rows))
    full = M / "xiyansql_v183_saldo_warmstart_full.json"
    ast = M / "xiyansql_v183_warmstart_validation_7_ast.json"
    s.add("", " Entrenamiento warm-start (desde v1.7, resultado guardado):", kv(train_rows(j(full))),
          "   Nota registrada: " + j(full).get("note", "")[:W - 22])
    a = j(ast)
    s.add("", f" Validación 7 casos (AST local): parse {a['parse_ok']}/7 · solo lectura {a['read_only_ok']}/7 · "
              f"F1 micro {a['micro_f1']:.3f}")
    s.src(full, ast)
    return s


def c09():
    s = Screen(9, 3, "Experimento v1.9: composición de 400 ejemplos, entrenamiento y comparación")
    p = ROOT / "data/processed/v1.9_curated_candidate/train_xiyansql.jsonl"
    c = Counter(x["id"][:9] for x in jl(p))
    s.add(" Composición (conteo real por prefijo de id):",
          table(["Origen", "Registros"], [["LB-GOLD (base v1.7 curada)", c.get("LB-GOLD-0", 0)],
                                          ["LB-V183-S (contractuales saldo)", c.get("LB-V183-S", 0)],
                                          ["TOTAL", sum(c.values())]]))
    full = M / "xiyansql_v19_curated_candidate_full.json"
    off = M / "xiyansql_metricas_offline_v1_v17_v183_v19.json"
    s.add("", " Entrenamiento (resultado guardado, 07-nov):", kv(train_rows(j(full))))
    o = j(off)["models"]
    rows = [[k, v["parse_ok"], v["em_sqlglot_normalizado"], f"{v['overall_components_micro']['precision']:.3f}",
             f"{v['overall_components_micro']['recall']:.3f}", f"{v['overall_components_micro']['f1']:.3f}"]
            for k, v in o.items()]
    s.add("", " Comparación offline en 7 casos históricos (07-nov):",
          table(["Modelo", "Parse OK", "EM norm.", "Precision", "Recall", "F1"], rows),
          " Conclusión registrada: ninguna variante supera claramente a v1.7 → se necesita un benchmark mayor.")
    s.src(p, full, off)
    return s


def c10():
    s = Screen(10, 4, "Piloto DEV de 20 consultas: características (sin mostrar SQL Gold)")
    p = ROOT / "data/candidates/dev_v2_pilot/pilot_20.jsonl"
    fx = ROOT / "data/candidates/dev_v2_pilot/pilot_20_fixtures.json"
    r = jl(p)
    f = j(fx)
    rows = [[k, v] for k, v in Counter(x["request"]["intent"] for x in r).most_common()]
    rows2 = [[k, v] for k, v in Counter(x["request"]["domain"] for x in r).most_common()]
    s.add(kv([("Consultas", len(r)), ("Familias distintas", len({x["family_id"] for x in r})),
              ("Escenarios PostgreSQL", sum(len(v) for v in f.values())),
              ("Estado", ", ".join(f"{k} ({v})" for k, v in Counter(x["estado"] for x in r).items()))]), "")
    t1, t2 = table(["Intención", "N"], rows), table(["Dominio", "N"], rows2)
    for i in range(max(len(t1), len(t2))):
        s.add((t1[i] if i < len(t1) else " " * len(t1[0])) + "    " + (t2[i] if i < len(t2) else ""))
    s.src(p, fx)
    return s


def _dev_metrics(path):
    d = j(path)
    r = d["resumen"]
    cs = d["casos"]
    return {"EX": r["EX"]["aciertos"], "EXc": sum(c["ejecucion"]["ex_contrato"] for c in cs.values()),
            "F1n": r["PRF"]["normalizado"]["TOTAL"]["micro"]["f1"], "F1e": r["PRF"]["estricto"]["TOTAL"]["micro"]["f1"],
            "err": sum(r["EX"]["errores"].values()), "casos": cs}


def c11():
    s = Screen(11, 4, "Evaluación exploratoria en el DEV de 20: modelo base frente a v1.7")
    b, v = P / "metrics/dev_v2_exploratorio_eval_base_20261108T033754Z.json", P / "metrics/dev_v2_exploratorio_eval_v17_20261108T035358Z.json"
    mb, mv = _dev_metrics(b), _dev_metrics(v)
    s.add(table(["Métrica", "Base", "v1.7"],
                [["EX (resultado = Gold en PostgreSQL)", f"{mb['EX']}/20", f"{mv['EX']}/20"],
                 ["EX_contrato (además nombres de columna)", f"{mb['EXc']}/20", f"{mv['EXc']}/20"],
                 ["F1 componentes (normalizado)", pct(mb["F1n"]), pct(mv["F1n"])],
                 ["F1 componentes (estricto)", pct(mb["F1e"]), pct(mv["F1e"])],
                 ["Errores de ejecución", mb["err"], mv["err"]]]),
          " Mismo prompt, mismos parámetros de generación y mismo evaluador. Evaluación EXPLORATORIA (no certificada).")
    s.src(b, v)
    return s


def c12():
    s = Screen(12, 4, "Diagnóstico de fallos estructurales de v1.7 que motivaron v2.0x")
    v = P / "metrics/dev_v2_exploratorio_eval_v17_20261108T035358Z.json"
    cs = _dev_metrics(v)["casos"]
    st = Counter(c["ejecucion"]["estado"] for c in cs.values())
    s.add(" Estado de las 20 consultas de v1.7:", table(["Estado", "Consultas"], [[k, n] for k, n in st.most_common()]))
    doc = P / "analysis/COMPARACION_BASE_V17.md"
    rows = []
    for line in doc.read_text(encoding="utf-8").splitlines():
        if line.startswith("| ") and not line.startswith("| Tipo") and not line.startswith("| Métrica") and "---" not in line:
            parts = [x.strip() for x in line.strip("|").split("|")]
            if len(parts) == 3 and parts[1][:4].isdigit():
                rows.append([parts[0][:30], parts[1][:22], parts[2][:46]])
    s.add("", " Tipos de fallo registrados en el análisis guardado:", table(["Tipo", "Casos DEV", "Detalle"], rows),
          " Esto orientó v2.0x: jerarquías, CTE de dos fuentes, EXISTS y proyección ordenada.")
    s.src(v, doc, nota="análisis guardado")
    return s


def c13():
    s = Screen(13, 5, "Dataset v2.0x: 635 ejemplos = 400 anteriores + 235 nuevos estructurales")
    man = ROOT / "data/candidates/v2.0_struct_exploratory/manifest_train.json"
    tr = ROOT / "data/candidates/v2.0_struct_exploratory/train_v17_400_mas_235.jsonl"
    md = j(man)
    ids = [x["id"] for x in jl(tr)]
    fam = Counter(i.rsplit("-", 1)[0] for i in ids[400:])
    s.add(kv([("Fecha del manifiesto", md["fecha_utc"]), ("Registros", md["registros"]), ("Originales v1.7", md["originales"]),
              ("Nuevos", md["nuevos"]), ("Primeras 400 líneas idénticas a v1.7", md["primeras_400_lineas_identicas"]),
              ("SHA-256 TRAIN", md["sha256"][:32] + "…"), ("Certificación", md["certificacion"])]), "",
          " Nuevos ejemplos por familia (prefijo de id):", table(["Familia", "Ejemplos"], [[k, v] for k, v in fam.most_common()]))
    s.src(man, tr)
    return s


def c14():
    s = Screen(14, 5, "Entrenamiento v2.0x: 159 pasos, loss, recursos y adaptador")
    m = P / "metrics/xiyansql_v20x_struct_qv_constant_s42_exploratorio.json"
    d = j(m)
    sp = d.get("segundos_por_paso") or []
    ad = P / "adapters/xiyansql_v20x_struct_qv_constant_s42_exploratorio/epoch_1/adapter_model.safetensors"
    s.add(kv([("Pasos", d["optimizer_steps"]), ("Scheduler / warmup", f"{d['scheduler']} / {d['warmup_steps']}"),
              ("Loss media", f"{d['train_loss_mean']:.4f}"), ("VRAM pico (GiB)", f"{d['peak_vram_gib']:.2f}"),
              ("Tokens máx. entrada", d.get("max_input_tokens")),
              ("Tiempo por paso (medio)", f"{sum(sp) / len(sp):.1f} s" if sp else "–"),
              ("Tiempo total de pasos", f"{d.get('segundos_total_pasos', 0) / 60:.0f} min"),
              ("Desborde a memoria compartida", d.get("desborde_memoria_compartida")), ("Tipo", d["tipo_ejecucion"]),
              ("Adaptador (tamaño)", f"{ad.stat().st_size / 2**20:.1f} MiB"),
              ("SHA-256 adaptador registrado", d["adapter_model_sha256"][:32] + "…"),
              ("SHA-256 adaptador actual", sha(ad)[:32] + "…  " + ("✔ coincide" if sha(ad) == d["adapter_model_sha256"] else "✘"))]),
          "", " Resultado guardado por el script de entrenamiento (no se re-entrena).")
    s.src(m, ad)
    return s


def c15():
    s = Screen(15, 5, "Resultados de v2.0x en el DEV, diagnóstico y experimento de prompt descartado")
    v17 = _dev_metrics(P / "metrics/dev_v2_exploratorio_eval_v17_20261108T035358Z.json")
    st = P / "metrics/dev_v2_exploratorio_eval_struct_20261108T150505Z.json"
    pr = latest("outputs/exploratory_v20/prompt_proyeccion_v1/metrics/*.json")
    a, b = _dev_metrics(st), _dev_metrics(pr)
    s.add(table(["Métrica", "v1.7", "v2.0x", "v2.0x + prompt proyección (descartado)"],
                [["EX", f"{v17['EX']}/20", f"{a['EX']}/20", f"{b['EX']}/20"],
                 ["EX_contrato", f"{v17['EXc']}/20", f"{a['EXc']}/20", f"{b['EXc']}/20"],
                 ["F1 normalizado", pct(v17["F1n"]), pct(a["F1n"]), pct(b["F1n"])],
                 ["Errores de ejecución", v17["err"], a["err"], b["err"]]]))
    fails = Counter(c["ejecucion"]["estado"] for c in a["casos"].values() if not c["ejecucion"]["ex"])
    s.add("", " Fallos restantes de v2.0x por estado: " + ", ".join(f"{k} {v}" for k, v in fails.items()),
          " El prompt con contrato de proyección no mejoró el modelo → se descartó (evidencia conservada).")
    s.src(st, pr)
    return s


def c16():
    s = Screen(16, 6, "Reparación SQL determinista: 8/20 → 9/20 (resultado SEPARADO del modelo)")
    st = _dev_metrics(P / "metrics/dev_v2_exploratorio_eval_struct_20261108T150505Z.json")
    cp = latest("outputs/exploratory_v20/correccion_v1/metrics/*.json")
    co = _dev_metrics(cp)
    gan = [i for i in st["casos"] if co["casos"][i]["ejecucion"]["ex"] and not st["casos"][i]["ejecucion"]["ex"]]
    s.add(table(["Métrica", "v2.0x (modelo)", "v2.0x + reparación (sistema)"],
                [["EX", f"{st['EX']}/20", f"{co['EX']}/20"], ["EX_contrato", f"{st['EXc']}/20", f"{co['EXc']}/20"],
                 ["Errores de ejecución", st["err"], co["err"]]]),
          "", " Casos recuperados por la reparación: " + (", ".join(gan) or "ninguno"),
          " Reglas: R1 alias reservado renombrado; R2 orden de métricas según la solicitud. Sin Gold ni GPU.",
          " Se informa aparte: NO es una mejora del modelo.")
    s.src(P / "metrics/dev_v2_exploratorio_eval_struct_20261108T150505Z.json", cp)
    return s


def c17():
    s = Screen(17, 6, "Dataset v2.1: 784 ejemplos, seis familias y verificaciones")
    man = ROOT / "data/candidates/v2.1_struct_exploratory/manifest_train.json"
    md = j(man)
    s.add(kv([("Fecha del manifiesto", md["fecha_utc"]), ("Registros", md["registros"]), ("Base v2.0x conservada", md["base_v20x"]),
              ("Nuevos", md["nuevos"]), ("Primeras 635 líneas idénticas a v2.0x", md["primeras_635_lineas_identicas"]),
              ("IDs únicos", md["ids_unicos"]), ("Aprobados por validación PostgreSQL", md["aprobados_validacion"]),
              ("Rechazados por superar 1024 tokens", len(md["rechazados_por_longitud"])),
              ("Tokens máx.", md["tokens"].get("max") if isinstance(md["tokens"], dict) else md["tokens"])]), "",
          table(["Familia", "Objetivo", "Aceptados"],
                [[k, t, v] for (k, v), t in zip(md["por_categoria"].items(), (40, 40, 30, 30, 20, 20))]
                + [["TOTAL nuevos", 180, sum(md["por_categoria"].values())]]),
          " Cupos no rellenados artificialmente: TEMPORAL y PROYECCIÓN quedaron por debajo del objetivo.")
    s.src(man, ROOT / md["archivo"])
    return s


def c18():
    s = Screen(18, 6, "Evaluación adicional de 30 consultas: manifiesto y controles de separación")
    man = ROOT / "data/candidates/v2.1_eval_extra/manifest.json"
    md = j(man)
    s.add(kv([("Fecha de congelación", md["fecha_utc"]), ("Consultas", len(md["casos"])),
              ("Revisión humana", md["revision_humana"]), ("Autocomprobación (Gold como predicción)",
                                                            f"EX {md['autocomprobacion_evaluador']['EX_gold']}")]), "",
          table(["Familia", "Casos"], [[k, v] for k, v in md["familias"].items()]), "",
          " Separación verificada por firmas hash:",
          kv([("Coincidencias con DEV", md["separacion"]["coincidencias_DEV"]),
              ("Coincidencias SQL con TRAIN v2.0x", md["separacion"]["coincidencias_TRAIN_v20x_sql"]),
              ("Plantilla de solicitud compartida (informativo)",
               ", ".join(md["separacion"]["firma_plantilla_compartida_con_TRAIN_v20x"]))]), "",
          table(["Archivo congelado", "SHA-256 registrado", "Verificación"],
                [[k, h[:24] + "…", "✔" if sha(man.parent / k) == h else "✘"] for k, h in md["archivos"].items()]))
    s.src(man)
    return s


def c19():
    s = Screen(19, 7, "Entrenamiento v2.1: 196 pasos, loss y recursos")
    rows = []
    for lab, f in (("v2.0x", "xiyansql_v20x_struct_qv_constant_s42_exploratorio.json"),
                   ("v2.1", "xiyansql_v21_struct_qv_constant_s42_exploratorio.json")):
        d = j(P / "metrics" / f)
        sp = d.get("segundos_por_paso") or [0]
        rows.append([lab, d["exploratorio"]["registros"], d["optimizer_steps"], f"{d['train_loss_mean']:.4f}",
                     f"{d['peak_vram_gib']:.2f}", f"{sum(sp) / len(sp):.1f}", f"{d['segundos_total_pasos'] / 60:.0f}",
                     d.get("max_input_tokens"), d["adapter_model_sha256"][:12] + "…"])
        s.src(P / "metrics" / f)
    s.add(table(["Modelo", "Ejemplos", "Pasos", "Loss media", "VRAM GiB", "s/paso", "min", "Tok. máx.", "SHA adaptador"], rows),
          "", " Receta idéntica a v1.7 (r=8, alpha=16, q/v, LR 1e-4 constante, semilla 42): solo cambian los datos.",
          " Ejecución exploratoria (--mode exploratorio): NO certificada; el camino certificado G1–G7 no se usó.")
    return s


def _informe():
    return latest("outputs/exploratory_v20/informe_oe2/*/informe_oe2.json")


def c20():
    s = Screen(20, 7, "Comparación base / v1.7 / v2.0x / v2.1 en 20 y 30 consultas (sin post-proceso)")
    p = _informe()
    r = j(p)["resultados"]
    for key, tit in (("DEV20", "DEV exploratorio (20)"), ("EVAL30", "Evaluación adicional (30)")):
        ms = r[key]["modelos"]
        rows = []
        for lab in ("EX", "EX_contrato"):
            rows.append([lab] + [f"{ms[m]['bloques']['TOTAL'][lab]['aciertos']}/{r[key]['n']}" for m in ms])
        rows.append(["EM estructural"] + [f"{ms[m]['bloques']['TOTAL']['EM_estructural']['aciertos']}/{r[key]['n']}" for m in ms])
        rows.append(["F1 normalizado"] + [pct(ms[m]["bloques"]["TOTAL"]["F1_normalizado"]) for m in ms])
        s.add(f" {tit}:", table(["Métrica"] + [ms[m]["nombre"] for m in ms], rows))
    pv = r["EVAL30"]["pareadas"]["QLoRA v2.1 vs Base"]["TOTAL"]
    pd = r["DEV20"]["pareadas"]["QLoRA v2.1 vs Base"]["TOTAL"]
    s.add(f" v2.1 vs base: ΔEX {pct(pv['delta_EX'])} en 30 (McNemar p={pv['mcnemar_p_exacto']:.3f}) y "
          f"{pct(pd['delta_EX'])} en 20 (p={pd['mcnemar_p_exacto']:.3f}).")
    s.src(p)
    return s


def c21():
    s = Screen(21, 7, "Resultados por familia y planificador de dos rutas (modelo 20/30 vs sistema 25/30)")
    p = _informe()
    r = j(p)["resultados"]["EVAL30"]["modelos"]
    plan = latest("outputs/exploratory_v20/plan_granularidad_v1_eval30/metrics/*_plan_r3_*.json")
    pc = j(plan)["casos"]
    fams = sorted(g for g in r["v21"]["bloques"] if g.startswith("familia:"))
    rows = []
    for g in fams:
        f = g.split(":", 1)[1]
        sys_ok = sum(c["ejecucion"]["ex"] for i, c in pc.items() if f.startswith("CTE_DOS") and i.startswith("EV21-CTE2")
                     or (not f.startswith("CTE_DOS") and _fam(i) == f))
        rows.append([f] + [f"{r[m]['bloques'][g]['EX']['aciertos']}/5" for m in r] + [f"{sys_ok}/5"])
    tot_sys = sum(c["ejecucion"]["ex"] for c in pc.values())
    rows.append(["TOTAL"] + [f"{r[m]['bloques']['TOTAL']['EX']['aciertos']}/30" for m in r] + [f"{tot_sys}/30"])
    s.add(table(["Familia (EX)"] + [r[m]["nombre"] for m in r] + ["v2.1 + planificador"], rows), "",
          " IMPORTANTE: 20/30 es el MODELO v2.1 solo. 25/30 es el SISTEMA v2.1 + planificador r3 (post-proceso",
          " determinista aplicado a las mismas predicciones). El planificador solo cambió los 5 casos CTE_DOS_RUTAS;",
          " dos de sus correcciones salieron del diagnóstico de esos mismos casos (resultado optimista).")
    s.src(p, plan)
    return s


def _fam(cid):
    return {"JER": "JERARQUIA_PADRE", "CTE2": "CTE_DOS_RUTAS", "TMP": "TEMPORAL_DERIVADA", "EXI": "EXISTS_METRICA",
            "ESC": "CTE_ESCALAR_COALESCE", "PRO": "PROYECCION_ORDENADA"}.get(cid.split("-")[1], "?")


def c22():
    s = Screen(22, 8, "Métricas del OE2: EM, EX, TS local y VES local frente a sus metas")
    p = _informe()
    oe2 = j(p)["oe2"]
    rows = []
    for r in oe2:
        if r["modelo"] in ("Base", "QLoRA v2.0x", "QLoRA v2.1"):
            mark = "✔" if r["estado"].startswith("Cumple") else "✘" if r["estado"] == "No cumple" else \
                "no fiable" if r["estado"].startswith("No fiable") else "no medido"
            rows.append([r["conjunto"], r["modelo"].replace("QLoRA ", ""), r["metrica"],
                         "–" if r["valor"] is None else pct(r["valor"]), pct(r["meta"], 0), mark, r["consultas"]])
    s.add(table(["Conjunto", "Modelo", "Métrica", "Valor", "Meta", "Cumple", "Consultas"], rows),
          " TS local: suite destilada desde Gold y mutantes, adaptada a PostgreSQL (no es la TS oficial de Spider).",
          " VES local: base sintética de ~2 M filas, tiempo de servidor (no es BIRD oficial ni R-VES).",
          " EX 66,7 % de v2.1 cumple solo como estimación puntual (IC95 48,8–80,8 %). v1.7 en el informe completo.")
    s.src(p)
    return s


def c23():
    s = Screen(23, 8, "Precision, Recall/Sensibilidad, F1 y TP/FP/FN por componente SQL (evaluación de 30)")
    p = latest("outputs/exploratory_v20/informe_oe2/*/componentes_sql.csv")
    rows = []
    with open(p, encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["conjunto"] == "EVAL30" and r["modo"] == "normalizado" and r["modelo"] in ("Base", "QLoRA v2.1"):
                f = lambda x: "–" if x in ("", "None") else f"{100 * float(x):.1f}"  # noqa: E731
                rows.append([r["clausula"], r["modelo"].replace("QLoRA ", ""), r["TP"], r["FP"], r["FN"],
                             f(r["precision"]), f(r["recall"]), f(r["f1_micro"])])
    s.add(table(["Componente", "Modelo", "TP", "FP", "FN", "P %", "R %", "F1 %"], rows),
          " Unidad: componente SQL (cada SELECT, tabla, JOIN, condición WHERE/HAVING, GROUP BY, ORDER BY, CTE).",
          " Recall/Sensibilidad = TP/(TP+FN): parte de la consulta correcta que el modelo reproduce.")
    s.src(p)
    return s


def c24():
    s = Screen(24, 8, "Integridad de artefactos, pruebas registradas, limitaciones y resumen final")
    rec = recorded()
    absp = lambda x: Path(x).expanduser() if x.startswith("~") else ROOT / x  # noqa: E731
    ok = sum(1 for path, h in rec.items() if absp(path).is_file() and sha(absp(path)) == h)
    rows = [["Fuentes del visor con hash registrado", len(rec), f"{ok} coinciden", "✔" if ok == len(rec) else "✘"]]
    for lab, met, adp in (("Adaptador v2.0x", "xiyansql_v20x_struct_qv_constant_s42_exploratorio", "xiyansql_v20x_struct_qv_constant_s42_exploratorio"),
                          ("Adaptador v2.1", "xiyansql_v21_struct_qv_constant_s42_exploratorio", "xiyansql_v21_struct_qv_constant_s42_exploratorio")):
        h = j(P / f"metrics/{met}.json")["adapter_model_sha256"]
        a = P / f"adapters/{adp}/epoch_1/adapter_model.safetensors"
        rows.append([lab, h[:16] + "…", sha(a)[:16] + "…", "✔" if sha(a) == h else "✘"])
        s.src(a)
    ts = latest("outputs/exploratory_v20/oe2_ts_ves/ts/manifest.json")
    tm = j(ts)
    rows.append(["Suite TS congelada", len(tm["archivos"]), ", ".join(k for k in tm["archivos"]),
                 "✔" if all(sha(ts.parent / k) == h for k, h in tm["archivos"].items()) else "✘"])
    s.add(table(["Artefacto", "Registrado", "Actual", "Estado"], rows))
    reg = sorted(HERE.glob("registro_pruebas_*.txt"))
    if reg:
        last = [x for x in reg[-1].read_text(encoding="utf-8").splitlines() if x.strip()][-1]
        s.add("", f" Pruebas automáticas registradas ({reg[-1].name}): {last.strip()[:W - 50]}")
        s.src(reg[-1])
    bk = HERE / "RESPALDO.txt"
    if bk.exists():
        s.add("", " Respaldo final:", ["   " + x for x in bk.read_text(encoding="utf-8").splitlines()[:6]])
        s.src(bk)
    s.add("", " Limitaciones: 20 y 30 consultas redactadas por el autor (sin revisión humana independiente); una semilla;",
          " EM local más estricta que Spider; TS y VES locales adaptados a PostgreSQL. NADA está certificado.",
          " Resumen: v2.1 es el mejor modelo (EX 20/30 y 10/20); cumple EX y VES local solo en la evaluación de 30.")
    s.src(ts)
    return s


CAPTURES = [c01, c02, c03, c04, c05, c06, c07, c08, c09, c10, c11, c12, c13, c14, c15, c16, c17, c18, c19, c20, c21,
            c22, c23, c24]


def show(n: int):
    s = CAPTURES[n - 1]()
    print(s.render())
    try:
        STATE.write_text(str(n), encoding="utf-8")
    except OSError:
        pass


def sources_all() -> list[Path]:
    out = []
    for f in CAPTURES:
        try:
            out += [p for p, _ in f().sources if p.is_file()]
        except Exception as e:  # noqa: BLE001
            print(f"aviso: {f.__name__}: {e}", file=sys.stderr)
    return sorted(set(out))


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print("Uso: mostrar_evidencias.sh --lista | --captura N | --etapa N | --siguiente | --registrar-hashes | --todas")
        return 0
    a = argv[0]
    if a == "--lista":
        for i, f in enumerate(CAPTURES, 1):
            s = f()
            print(f" {i:02d}  Etapa {s.etapa}  {s.titulo}"[:W])
    elif a == "--captura":
        show(int(argv[1]))
    elif a == "--etapa":
        for i, f in enumerate(CAPTURES, 1):
            if (i - 1) // 3 + 1 == int(argv[1]):
                show(i)
                print()
    elif a == "--siguiente":
        n = int(STATE.read_text()) + 1 if STATE.exists() else 1
        show(1 if n > 24 else n)
    elif a == "--todas":
        for i in range(1, 25):
            show(i)
            print()
    elif a == "--registrar-hashes":
        if HASHES.exists():
            print("Ya existe hashes_fuentes.sha256; no se sobrescribe.")
            return 1
        lines = [f"{sha(p)}  {rel(p)}" for p in sources_all()]
        HASHES.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"{len(lines)} fuentes registradas en {rel(HASHES)} ({datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC)")
    else:
        print("Opción desconocida; use --help")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
