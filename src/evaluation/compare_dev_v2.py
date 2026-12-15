#!/usr/bin/env python3
"""Compara informes de evaluate_dev_v2.py (mismo manifiesto congelado) entre modelos y semillas.

  ./venvQLoRA/bin/python src/evaluation/compare_dev_v2.py --reports outputs/metrics/dev_v2_eval_*.json --referencia A0

Por modelo: media, mínimo y máximo entre semillas de EX, EX_contrato, EM (texto/estructural) y F1 micro/macro
(estricto/normalizado). Frente a la referencia: diferencia pareada de EX por caso (media de semillas por caso) con
intervalo bootstrap 95 % (10 000 remuestreos de casos, semilla fija). Solo casos discriminantes. TS/VES: no
implementados; no se estiman.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))


def _stats(xs):
    xs = [x for x in xs if x is not None]
    return {"media": sum(xs) / len(xs), "min": min(xs), "max": max(xs), "n": len(xs)} if xs else None


def summarize_report(r: dict) -> dict:
    s = r["resumen"]
    prf = s["PRF"]
    ex = s["EX"] if isinstance(s["EX"], dict) else {}
    return {"EX": ex.get("EX"), "EX_contrato": ex.get("EX_contrato"),
            "EM_texto": s["EM_local_no_spider"]["em_texto"], "EM_estructural": s["EM_local_no_spider"]["em_estructural"],
            "F1_micro_estricto": prf["estricto"]["TOTAL"]["micro"]["f1"],
            "F1_micro_normalizado": prf["normalizado"]["TOTAL"]["micro"]["f1"],
            "F1_macro_normalizado": prf["normalizado"]["TOTAL"]["macro_f1"]}


def per_case_ex(r: dict) -> dict:
    return {cid: float(c["ejecucion"]["ex"]) for cid, c in r["casos"].items()
            if "ejecucion" in c and c["ejecucion"].get("discriminante")}


def bootstrap_ci(diffs: list[float], n: int = 10_000, seed: int = 0) -> tuple[float, float]:
    rng = random.Random(seed)
    k = len(diffs)
    means = sorted(sum(rng.choice(diffs) for _ in range(k)) / k for _ in range(n))
    return means[int(0.025 * n)], means[int(0.975 * n) - 1]


def compare(reports: list[dict], referencia: str | None) -> dict:
    if any(r.get("certificacion") == "NO_CERTIFICADA" or not r["procedencia"].get("manifest_sha256") for r in reports):
        raise SystemExit("Hay informes exploratorios NO_CERTIFICADA: no se usan para comparar ni seleccionar modelos")
    manifests = {r["procedencia"]["manifest_sha256"] for r in reports}
    if len(manifests) != 1:
        raise SystemExit("Los informes proceden de manifiestos distintos; no son comparables")
    by_model = {}
    for r in reports:
        m = r["procedencia"]["modelo"]
        by_model.setdefault(m["modelo"], []).append(r)
    out = {"manifest_sha256": manifests.pop(), "modelos": {}, "TS": "NO IMPLEMENTADO", "VES": "NO IMPLEMENTADO"}
    for name, rs in sorted(by_model.items()):
        seeds = [x["procedencia"]["modelo"]["semilla"] for x in rs]
        if len(seeds) != len(set(seeds)):
            raise SystemExit(f"{name}: semillas repetidas {seeds}")
        sums = [summarize_report(x) for x in rs]
        out["modelos"][name] = {"semillas": sorted(seeds),
                                **{k: _stats([s[k] for s in sums]) for k in sums[0]}}
    if referencia:
        if referencia not in by_model:
            raise SystemExit(f"La referencia {referencia} no está entre los informes")

        def mean_case(rs):
            per = [per_case_ex(x) for x in rs]
            ids = set.intersection(*(set(p) for p in per))
            return {i: sum(p[i] for p in per) / len(per) for i in ids}

        ref = mean_case(by_model[referencia])
        out["diferencias_vs_referencia"] = {}
        for name, rs in sorted(by_model.items()):
            if name == referencia:
                continue
            cur = mean_case(rs)
            ids = sorted(set(ref) & set(cur))
            diffs = [cur[i] - ref[i] for i in ids]
            lo, hi = bootstrap_ci(diffs) if diffs else (None, None)
            out["diferencias_vs_referencia"][name] = {
                "casos": len(ids), "delta_EX_media": sum(diffs) / len(diffs) if diffs else None,
                "ic95_bootstrap": [lo, hi], "gana": sum(d > 0 for d in diffs), "pierde": sum(d < 0 for d in diffs)}
    return out


# =========================================================================== pista exploratoria (NO_CERTIFICADA)

POSTPROCESS_KEYS = ("planificacion", "correccion", "variante_prompt")


def wilson(k: int, n: int, z: float = 1.959964) -> list[float] | None:
    if not n:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * (p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5 / d
    return [max(0.0, c - h), min(1.0, c + h)]


def mcnemar_exact(b: int, c: int) -> float:
    """p bilateral exacto (binomial sobre los pares discordantes)."""
    from math import comb
    n = b + c
    if n == 0:
        return 1.0
    return min(1.0, 2 * sum(comb(n, i) for i in range(min(b, c) + 1)) / 2 ** n)


def _block(r: dict, ids: list[str]) -> dict:
    from evaluation.evaluate_dev_v2 import aggregate_prf
    cs = r["casos"]
    disc = [i for i in ids if cs[i].get("ejecucion", {}).get("discriminante")]
    ex = sum(cs[i]["ejecucion"]["ex"] for i in disc)
    exc = sum(cs[i]["ejecucion"]["ex_contrato"] for i in disc)
    em = sum(cs[i]["em_estructural"] for i in ids)
    norm = aggregate_prf([cs[i]["prf_normalizado"] for i in ids])["TOTAL"]["micro"]
    strict = aggregate_prf([cs[i]["prf_estricto"] for i in ids])["TOTAL"]["micro"]
    return {"casos": len(ids), "discriminantes": len(disc),
            "EX": {"aciertos": ex, "tasa": ex / len(disc) if disc else None, "ic95_wilson": wilson(ex, len(disc))},
            "EX_contrato": {"aciertos": exc, "tasa": exc / len(disc) if disc else None,
                            "ic95_wilson": wilson(exc, len(disc))},
            "EM_estructural": {"aciertos": em, "tasa": em / len(ids) if ids else None},
            "precision_normalizado": norm["precision"], "recall_normalizado": norm["recall"],
            "F1_normalizado": norm["f1"], "precision_estricto": strict["precision"], "recall_estricto": strict["recall"],
            "F1_estricto": strict["f1"]}


def _paired(ra: dict, rb: dict, ids: list[str]) -> dict:
    a, b = per_case_ex(ra), per_case_ex(rb)
    ids = [i for i in ids if i in a and i in b]
    diffs = [b[i] - a[i] for i in ids]
    gana, pierde = sum(d > 0 for d in diffs), sum(d < 0 for d in diffs)
    lo, hi = bootstrap_ci(diffs) if diffs else (None, None)
    return {"casos": len(ids), "delta_EX": sum(diffs) / len(diffs) if diffs else None, "ic95_bootstrap": [lo, hi],
            "solo_B_acierta": gana, "solo_A_acierta": pierde, "mcnemar_p_exacto": mcnemar_exact(gana, pierde)}


def compare_exploratory(items: list[tuple[dict, dict, str]], records: list[dict], orden: list[str],
                        prereg: dict | None = None, permitir_postproceso: bool = False) -> dict:
    """items: (informe de evaluate_dev_v2, .meta.json de sus predicciones, sha256 del JSONL de predicciones).
    Exige: NO_CERTIFICADA, misma huella de casos, mismos parámetros de generación/extracción, predicciones íntegras y
    (salvo permitir_postproceso) predicciones crudas del modelo. Clave de cada sistema: el label del informe."""
    reps = {}
    for rep, meta, pred_sha in items:
        pro, mod = rep.get("procedencia", {}), rep.get("procedencia", {}).get("modelo", {})
        lab = pro.get("label")
        if rep.get("certificacion") != "NO_CERTIFICADA" or meta.get("certificacion") != "NO_CERTIFICADA":
            raise SystemExit(f"{lab}: la comparación exploratoria solo admite informes y predicciones NO_CERTIFICADA")
        if pro.get("predicciones_sha256") != pred_sha or meta.get("predicciones_sha256") != pred_sha:
            raise SystemExit(f"{lab}: el informe no corresponde a esas predicciones")
        if not permitir_postproceso and any(k in meta for k in POSTPROCESS_KEYS):
            raise SystemExit(f"{lab}: predicciones con post-proceso; la evaluación principal exige salida cruda")
        if lab in reps:
            raise SystemExit(f"label repetido: {lab}")
        if prereg:
            exp_ = prereg["esperado_en_predicciones"]
            for k in exp_:
                if mod.get(k) != exp_[k]:
                    raise SystemExit(f"{lab}: {k}={mod.get(k)} ≠ pre-registro {exp_[k]}")
            if mod.get("generation_config_sha256") != prereg.get("generation_config_sha256", mod.get("generation_config_sha256")):
                raise SystemExit(f"{lab}: configuración de generación distinta del pre-registro")
            ad = mod.get("adaptador") or {}
            want = {"base": None, "struct": prereg["sha256"].get("adaptador_v20x_pesos"),
                    "v21": prereg.get("adaptador_v21_pesos")}.get(mod.get("modelo"), "?")
            if want != "?" and ad.get("adapter_model_sha256") != want:
                raise SystemExit(f"{lab}: adaptador distinto del pre-registrado")
        reps[lab] = (rep, mod)
    huellas = {r["procedencia"].get("huella_piloto_sha256") for r, _ in reps.values()}
    params = {json.dumps([m.get("parametros_generacion"), m.get("generation_config_sha256"), m.get("extraccion")],
                         sort_keys=True) for _, m in reps.values()}
    if len(huellas) != 1 or len(params) != 1:
        raise SystemExit("Los informes no comparten casos o parámetros de generación; no son comparables")
    if sorted(orden) != sorted(reps):
        raise SystemExit(f"--orden debe listar exactamente los labels {sorted(reps)}")
    ids = sorted(next(iter(reps.values()))[0]["casos"])
    if any(sorted(r["casos"]) != ids for r, _ in reps.values()) or sorted(x["id"] for x in records) != ids:
        raise SystemExit("Los informes y los registros no cubren los mismos casos")
    dif = {x["id"]: x.get("dificultad") or x.get("familia") for x in records}
    groups = {"TOTAL": ids, **{g: [i for i in ids if dif[i] == g] for g in sorted(set(dif.values()))}}
    skel = {x["id"] for x in records if x.get("comparte_esqueleto_previo")}
    if skel:
        groups["SIN_ESQUELETO_PREVIO"] = [i for i in ids if i not in skel]
    out = {"certificacion": "NO_CERTIFICADA", "huella_casos": huellas.pop(), "orden": orden,
           "postproceso_permitido": permitir_postproceso,
           "por_sistema": {lab: {g: _block(reps[lab][0], gi) for g, gi in groups.items()} for lab in orden},
           "pareadas": {}}
    for i, a in enumerate(orden):
        for b in orden[i + 1:]:
            out["pareadas"][f"{b} vs {a}"] = {g: _paired(reps[a][0], reps[b][0], gi) for g, gi in groups.items()}
    return out


def markdown(res: dict) -> str:
    pct = lambda x: "–" if x is None else f"{100 * x:.1f} %"  # noqa: E731
    ci = lambda c: "–" if not c or c[0] is None else f"[{100 * c[0]:.1f}, {100 * c[1]:.1f}]"  # noqa: E731
    L = ["# Comparación exploratoria (NO_CERTIFICADA)", ""]
    for g in res["por_sistema"][res["orden"][0]]:
        L += [f"## {g}", "", "| Sistema | EX | IC95 EX | EX_contrato | EM estr. | P | R | F1 norm. | F1 estr. |",
              "|---|---|---|---|---|---|---|---|---|"]
        for lab in res["orden"]:
            b = res["por_sistema"][lab][g]
            L.append(f"| {lab} | {b['EX']['aciertos']}/{b['discriminantes']} ({pct(b['EX']['tasa'])}) | "
                     f"{ci(b['EX']['ic95_wilson'])} | {b['EX_contrato']['aciertos']}/{b['discriminantes']} | "
                     f"{b['EM_estructural']['aciertos']}/{b['casos']} | {pct(b['precision_normalizado'])} | "
                     f"{pct(b['recall_normalizado'])} | {pct(b['F1_normalizado'])} | {pct(b['F1_estricto'])} |")
        L += ["", "| Pareada | ΔEX | IC95 bootstrap | solo B | solo A | McNemar p |", "|---|---|---|---|---|---|"]
        for k, v in res["pareadas"].items():
            p = v[g]
            L.append(f"| {k} | {pct(p['delta_EX'])} | {ci(p['ic95_bootstrap'])} | {p['solo_B_acierta']} | "
                     f"{p['solo_A_acierta']} | {p['mcnemar_p_exacto']:.4f} |")
        L.append("")
    return "\n".join(L)


def main_exploratory(a):
    if not a.records or not a.predictions or len(a.predictions) != len(a.reports) or not a.subdir \
            or not re.fullmatch(r"[A-Za-z0-9_.-]+", a.subdir):
        raise SystemExit("--exploratorio exige --records, --subdir y un --predictions por cada --reports (mismo orden)")
    items = []
    for rp, pp in zip(a.reports, a.predictions):
        meta = json.loads(pp.with_name(pp.name.removesuffix(".jsonl") + ".meta.json").read_text(encoding="utf-8"))
        items.append((json.loads(rp.read_text(encoding="utf-8")), meta, hashlib.sha256(pp.read_bytes()).hexdigest()))
    prereg = None
    if a.preregistro:
        prereg = json.loads(a.preregistro.read_text(encoding="utf-8"))
        lock = json.loads((a.preregistro.parent / "sistema_congelado.json").read_text(encoding="utf-8"))
        prereg = {**prereg, "adaptador_v21_pesos": lock["sha256"]["adaptador_v21_pesos"],
                  "generation_config_sha256": lock["sha256"]["configuracion_generacion"]}
    records = [json.loads(l) for l in a.records.read_text(encoding="utf-8").splitlines() if l.strip()]
    res = compare_exploratory(items, records, a.orden or [json.loads(r.read_text(encoding="utf-8"))["procedencia"]
                                                          ["label"] for r in a.reports],
                              prereg, a.permitir_postproceso)
    res["informes"] = [str(p) for p in a.reports]
    res["predicciones"] = [str(p) for p in a.predictions]
    res["preregistro"] = str(a.preregistro) if a.preregistro else None
    out_dir = ROOT / "outputs/exploratory_v20" / a.subdir
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    with (out_dir / f"comparacion_{ts}.json").open("x", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=2)
    with (out_dir / f"comparacion_{ts}.md").open("x", encoding="utf-8") as fh:
        fh.write(markdown(res))
    print(markdown(res))
    print("->", out_dir / f"comparacion_{ts}.json")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reports", type=Path, nargs="+", required=True)
    ap.add_argument("--referencia", default="A0")
    ap.add_argument("--exploratorio", action="store_true",
                    help="pista NO_CERTIFICADA: comparación pareada por dificultad (exige --records/--predictions)")
    ap.add_argument("--records", type=Path)
    ap.add_argument("--predictions", type=Path, nargs="+")
    ap.add_argument("--orden", nargs="+", help="labels en orden (el primero es la referencia)")
    ap.add_argument("--preregistro", type=Path)
    ap.add_argument("--permitir-postproceso", action="store_true", help="solo evaluación secundaria del sistema")
    ap.add_argument("--subdir")
    a = ap.parse_args()
    if a.exploratorio:
        return main_exploratory(a)
    res = compare([json.loads(p.read_text(encoding="utf-8")) for p in a.reports], a.referencia)
    res["informes"] = [str(p) for p in a.reports]
    out = ROOT / "outputs/metrics" / f"dev_v2_comparacion_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    with out.open("x", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=2)
    print(json.dumps(res, ensure_ascii=False, indent=1)[:5000])
    print("->", out.relative_to(ROOT))


if __name__ == "__main__":
    main()
