#!/usr/bin/env python3
"""RQ1 — efecto del ajuste QLoRA frente al modelo base (modelo aislado, sin intérprete ni planificador).

  ./venvQLoRA/bin/python src/evaluation/rq1_por_pregunta.py

Solo lectura: no genera SQL ni ejecuta consultas. Parte de las predicciones y de los informes de evaluate_dev_v2 ya
versionados (los mismos que usa report_oe2.py, con sus mismas comprobaciones de integridad) y escribe, en una ruta
fija para que el resultado sea comparable entre corridas:

  outputs/exploratory_v20/rq1/rq1_por_pregunta.csv  una fila por pregunta y modelo: entrada, SQL Gold, SQL del modelo, EX, EX_contrato y EM
  outputs/exploratory_v20/rq1/rq1_resumen.json      EX por modelo (IC95 Wilson) y comparación pareada con el base:
                                                    ΔEX, IC95 bootstrap (10 000 remuestreos, semilla 0) y McNemar exacto

Generación de las predicciones: decodificación voraz (do_sample=False, num_beams=1, max_new_tokens=384), semilla 0;
los parámetros exactos y los hashes de cada corrida están en los .meta.json de predictions/.
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from evaluation import compare_dev_v2 as cmp  # noqa: E402
from evaluation import report_oe2 as oe2  # noqa: E402

OUT = ROOT / "outputs/exploratory_v20/rq1"
BASE = "base"


def main() -> None:
    from benchmarks.dev_v2_pilot.run_pilot import union_schema
    tables, _ = union_schema()
    filas, resumen = [], {"pregunta": "RQ1: ¿mejora el ajuste QLoRA la exactitud de ejecución (EX) del modelo base?",
                          "certificacion": "NO_CERTIFICADA (conjuntos exploratorios escritos por el autor)",
                          "conjuntos": {}}
    for key, cfg in oe2.SETS.items():
        s = oe2.load_set(key, tables)
        recs = {r["id"]: r for r in oe2.rows(cfg["records"])}
        ids = sorted(s["casos"])
        bloque = {"casos": len(ids), "modelos": {}, "frente_al_base": {}}
        for m, d in s["modelos"].items():
            rep = d["rep"]
            for cid in ids:
                c = rep["casos"][cid]
                e = c.get("ejecucion", {})
                filas.append({"conjunto": key, "id": cid, "familia": s["casos"][cid]["familia"],
                              "dificultad": s["casos"][cid]["dificultad"], "pregunta": recs[cid].get("pregunta", ""),
                              "solicitud": json.dumps(recs[cid].get("request"), ensure_ascii=False, sort_keys=True),
                              "modelo": d["nombre"], "discriminante": int(bool(e.get("discriminante"))),
                              "EX": int(bool(e.get("ex"))), "EX_contrato": int(bool(e.get("ex_contrato"))),
                              "EM_estructural": int(bool(c.get("em_estructural"))), "sql_gold": recs[cid]["sql"], "sql_modelo": d["sql"].get(cid, "")})
            b = cmp._block(rep, ids)
            bloque["modelos"][d["nombre"]] = {"EX": b["EX"], "discriminantes": b["discriminantes"],
                                             "informe": str(d["informe"].relative_to(ROOT)),
                                             "predicciones_sha256": d["pred_sha"],
                                             "parametros_generacion": d["meta"].get("parametros_generacion"),
                                             "semilla": d["meta"].get("semilla")}
        base = s["modelos"][BASE]["rep"]
        for m, d in s["modelos"].items():
            if m != BASE:
                bloque["frente_al_base"][d["nombre"]] = cmp._paired(base, d["rep"], ids)
        resumen["conjuntos"][key] = bloque
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "rq1_por_pregunta.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]))
        w.writeheader()
        w.writerows(filas)
    (OUT / "rq1_resumen.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for key, b in resumen["conjuntos"].items():
        for nombre, p in b["frente_al_base"].items():
            lo, hi = p["ic95_bootstrap"]
            print(f"{key} {nombre} vs Base: ΔEX={100 * p['delta_EX']:+.1f} pp IC95 [{100 * lo:.1f}; {100 * hi:.1f}] "
                  f"McNemar p={p['mcnemar_p_exacto']:.3f} (n={p['casos']})")
    print("->", OUT, hashlib.sha256((OUT / "rq1_por_pregunta.csv").read_bytes()).hexdigest()[:12])


if __name__ == "__main__":
    main()
