#!/usr/bin/env python3
"""Planificación SQL por granularidad para métricas de DOS rutas (EXPLORATORIO, NO_CERTIFICADO).

  ./venvQLoRA/bin/python src/evaluation/plan_two_routes_v21.py --subdir plan_granularidad_v1_eval30 \
      --predictions outputs/exploratory_v20/eval_v21_extra/predictions/dev_v2_exploratorio_eval30_v21.jsonl \
      --records data/candidates/v2.1_eval_extra/eval_30.jsonl \
      --fixtures data/candidates/v2.1_eval_extra/eval_30_fixtures.json --label eval30_v21_plan

Post-proceso determinista sobre la salida de v2.1. Entradas por caso: la solicitud JSON, el M-Schema, la evidence del
prompt y el SQL predicho. NUNCA el SQL Gold ni los fixtures (load_cases no los lee).

Se planifica solo si todo se determina sin ambigüedad; si no, se conserva el SQL de v2.1 byte a byte:
  1. intent=aggregate, sin comparison, filters ni conditions; una dimensión = group_by y es una tabla del M-Schema.
  2. Todas las métricas en el catálogo de métricas (tabla de hechos, expresión SUM/COUNT, concepto temporal) y
     exactamente DOS tablas de hechos distintas (dos rutas).
  3. Ruta de cada tabla de hechos a la dimensión: el ÚNICO camino más corto en el grafo de FK del M-Schema, solo en
     sentido hijo→padre (muchos-a-uno), así una fila de hechos aporta a una sola clave y no se multiplica.
  4. Periodo de la solicitud aplicado a la columna de fecha propia de cada métrica (catálogo), que debe estar en su ruta.
  5. Contrato de salida: la frase «Output columns, in this order: …» de la evidence; si no existe, la proyección del
     propio SQL de v2.1. Cada columna no métrica debe ser una columna de la dimensión (o <dimensión>_id → id).
  6. Riesgo real: solo se reescribe si el SQL de v2.1 es inválido o junta ambas tablas de hechos en un mismo SELECT.
Plan: una CTE agregada por ruta (misma clave de agrupación), la unión de claves de ambas, la dimensión por clave y
LEFT JOIN a cada CTE con COALESCE(…, 0) (SUM/COUNT sin filas = 0; entidades sin actividad en ninguna ruta no aparecen).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from sqlglot import exp  # noqa: E402

from data.struct_v20_exploratory import ALIAS, M, TIME  # noqa: E402  catálogo de métricas y conceptos temporales
from evaluation import evaluate_dev_v2 as ev  # noqa: E402
from evaluation.pg_equivalence.schema import parse_mschema  # noqa: E402

TAG = ev.EXPLORATORY_TAG
TABLE_OF_ALIAS = {a: t for t, a in ALIAS.items()}
OUT_RE = re.compile(r"Output columns, in this order: ([^.]+)\.")


def keep(motivo: str) -> dict:
    return {"estado": "SIN_CAMBIO", "motivo": motivo, "sql": None}


def shortest_fk_paths(fks, src: str, dst: str) -> list[list[tuple]]:
    """Todos los caminos más cortos src→dst siguiendo FK hijo→padre (tabla.col = padre.col)."""
    out, best, q = [], None, deque([(src, [])])
    while q:
        node, path = q.popleft()
        if best is not None and len(path) > best:
            break
        if node == dst and path:
            best = len(path)
            out.append(path)
            continue
        for fk in sorted(fks):
            if fk[0] == node and fk[2] not in {p[0] for p in path} | {src}:
                q.append((fk[2], path + [fk]))
    return out


def aggregated_tables_per_scope(sql: str, tables: dict) -> list[set] | None:
    """Por cada SELECT (CTE y subconsultas son ámbitos propios): tablas cuyas columnas se agregan en ese SELECT.
    None si el SQL no es válido."""
    ast, _, _ = ev.validate_sql(sql)
    if ast is None:
        return None
    out = []
    for sel in ast.find_all(exp.Select):
        names = {t.alias_or_name: t.name for t in sel.find_all(exp.Table) if t.find_ancestor(exp.Select) is sel}
        agg = set()
        for fn in sel.find_all(exp.AggFunc):
            if fn.find_ancestor(exp.Select) is not sel:
                continue
            for c in fn.find_all(exp.Column):
                if c.table:
                    agg.add(names.get(c.table))
                else:  # columna sin calificar: solo si una única tabla del ámbito la tiene
                    own = [t for t in names.values() if t in tables and c.name in tables[t].columns]
                    agg.add(own[0] if len(own) == 1 else None)
        out.append(agg)
    return out


def output_columns(evidence: str, pred_sql: str) -> tuple[list[str] | None, str]:
    m = OUT_RE.search(evidence or "")
    if m:
        return [c.strip() for c in m.group(1).split(",")], "evidence"
    ast, _, _ = ev.validate_sql(pred_sql)
    if ast is not None and isinstance(ast, exp.Select):
        return [e.alias_or_name for e in ast.expressions], "proyeccion_v21"
    return None, ""


def plan(request: dict, db_schema: str, evidence: str, pred_sql: str) -> dict:
    """→ {estado: PLANIFICADO|SIN_CAMBIO, motivo, sql}. Solo usa solicitud, M-Schema, evidence y SQL predicho."""
    r = request
    if r.get("intent") != "aggregate" or r.get("comparison") or r.get("filters") or r.get("conditions"):
        return keep("no aplica: intent/comparison/filters/conditions")
    dims = r.get("dimensions") or []
    if len(dims) != 1 or (r.get("group_by") or []) != dims:
        return keep("no aplica: se exige una única dimensión igual a group_by")
    dim = dims[0]
    tables, fks = parse_mschema(db_schema)
    if dim not in tables or "id" not in tables[dim].columns:
        return keep(f"ambiguo: la dimensión {dim} no es una tabla con id en el M-Schema")
    metrics = r.get("metrics") or []
    if len(metrics) < 2 or any(m not in M for m in metrics):
        return keep("no aplica: menos de dos métricas o métrica fuera del catálogo")
    facts = list(dict.fromkeys(M[m][0] for m in metrics))
    if len(facts) != 2:
        return keep(f"no aplica: {len(facts)} tabla(s) de hechos (se exigen dos rutas)")
    for m in metrics:
        mm = re.fullmatch(r"(SUM|COUNT)\((?:DISTINCT )?(\w+)\.\w+\)", M[m][1])
        if not mm or mm.group(2) != ALIAS[M[m][0]]:
            return keep(f"ambiguo: {m} no es SUM/COUNT sobre su tabla de hechos (regla de NULL no determinada)")
    t = r.get("time") or {}
    if t and (t.get("concept") != "date" or not t.get("start") or not t.get("end_exclusive") or t.get("grain")):
        return keep("ambiguo: periodo con concepto específico, grano o límites incompletos")
    routes = {}
    for f in facts:
        if f not in tables:
            return keep(f"ambiguo: tabla de hechos {f} ausente del M-Schema")
        paths = shortest_fk_paths(fks, f, dim)
        if len(paths) != 1:
            return keep(f"ambiguo: {len(paths)} rutas más cortas {f}→{dim}")
        routes[f] = paths[0]
    for m in metrics:
        fact, concept = M[m][0], M[m][2]
        if t:
            if concept is None:
                return keep(f"ambiguo: {m} sin columna de fecha propia en el catálogo")
            ttab = TABLE_OF_ALIAS[TIME[concept][0]]
            if ttab not in [fact] + [p[2] for p in routes[fact][:-1]]:
                return keep(f"ambiguo: la fecha de {m} ({ttab}) no está en su ruta")
    cols, src = output_columns(evidence, pred_sql)
    if not cols or sorted(c for c in cols if c in metrics) != sorted(metrics) or len(cols) != len(set(cols)):
        return keep("ambiguo: contrato de salida ausente o sin las métricas solicitadas")
    ident = []
    for c in cols:
        if c in metrics:
            continue
        col = "id" if c in ("id", f"{dim}_id") else c
        if col not in tables[dim].columns:
            return keep(f"ambiguo: columna de salida {c} no pertenece a {dim}")
        ident.append(f"d.{col}" + (f" AS {c}" if c != col else ""))
    order = []
    for o in r.get("order_by") or []:
        if o.get("field") not in cols:
            return keep("ambiguo: order_by fuera del contrato de salida")
        order.append(f"{o['field']} {'DESC' if str(o.get('direction', '')).lower() == 'desc' else 'ASC'}")
    scopes = aggregated_tables_per_scope(pred_sql, tables)
    # Se conserva v2.1 solo si es válido, cada columna agregada se resuelve a una tabla de su ámbito (un alias sin
    # definir, None, es un SQL roto) y ningún SELECT agrega a la vez ambas tablas de hechos.
    if scopes is not None and not any(None in s or set(facts) <= s for s in scopes):
        return keep("v2.1 ya agrega cada ruta por separado")

    ctes, where_lit = [], {}
    for i, f in enumerate(facts, 1):
        path = routes[f]
        alias = {f: "t0", **{p[2]: f"t{j}" for j, p in enumerate(path[:-1], 1)}}
        joins = " ".join(f"JOIN {p[2]} AS {alias[p[2]]} ON {alias[p[2]]}.{p[3]} = {alias[p[0]]}.{p[1]}"
                         for p in path[:-1])
        key = f"{alias[path[-1][0]]}.{path[-1][1]}"
        mexp = [re.sub(rf"\b{ALIAS[f]}\.", "t0.", M[m][1]) + f" AS {m}" for m in metrics if M[m][0] == f]
        where = [f"{key} IS NOT NULL"]
        if t:
            for m in metrics:
                if M[m][0] != f:
                    continue
                a_, c_, _ = TIME[M[m][2]]
                ta = alias[TABLE_OF_ALIAS[a_]]
                typ = tables[TABLE_OF_ALIAS[a_]].columns[c_].raw_type.upper()
                lit = (lambda d: f"DATE '{d}'") if typ.startswith("DATE") else (lambda d: f"TIMESTAMP '{d} 00:00:00'")
                pred = f"{ta}.{c_} >= {lit(t['start'])} AND {ta}.{c_} < {lit(t['end_exclusive'])}"
                if pred not in where:
                    where.append(pred)
        ctes.append(f"route_{i} AS (SELECT {key} AS route_key, {', '.join(mexp)} FROM {f} AS t0"
                    f"{' ' + joins if joins else ''} WHERE {' AND '.join(where)} GROUP BY {key})")
    fact_idx = {f: i for i, f in enumerate(facts, 1)}
    proj = []
    for c in cols:
        if c in metrics:
            proj.append(f"COALESCE(route_{fact_idx[M[c][0]]}.{c}, 0) AS {c}")
        else:
            proj.append(ident.pop(0))
    sql = (f"WITH {', '.join(ctes)}, route_keys AS (SELECT route_key FROM route_1 UNION SELECT route_key FROM route_2) "
           f"SELECT {', '.join(proj)} FROM route_keys JOIN {dim} AS d ON d.id = route_keys.route_key "
           f"LEFT JOIN route_1 ON route_1.route_key = route_keys.route_key "
           f"LEFT JOIN route_2 ON route_2.route_key = route_keys.route_key"
           + (f" ORDER BY {', '.join(order)}" if order else "")
           + (f" LIMIT {int(r['limit'])}" if r.get("limit") else "") + ";")
    if ev.validate_sql(sql)[0] is None:
        return keep("plan descartado: SQL generado no válido")
    return {"estado": "PLANIFICADO", "motivo": f"rutas {' | '.join(f + '→' + dim for f in facts)}; salida desde {src}",
            "sql": sql}


def load_cases(records: Path) -> list[dict]:
    """Solo id, request, db_schema y evidence: el SQL Gold y los fixtures no se leen."""
    out = []
    for line in records.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            out.append({"id": r["id"], "request": r["request"], "db_schema": r["db_schema"],
                        "evidence": r.get("evidence", "")})
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--predictions", type=Path, required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--subdir", required=True, help="outputs/exploratory_v20/<subdir>/predictions/")
    ap.add_argument("--records", type=Path, default=ev.DEFAULTS["records"])
    ap.add_argument("--fixtures", type=Path, default=ev.DEFAULTS["fixtures"])
    a = ap.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", a.label) or not re.fullmatch(r"[A-Za-z0-9_.-]+", a.subdir):
        raise SystemExit("label o subdir inválido")
    meta_in = json.loads(a.predictions.with_name(a.predictions.name.removesuffix(".jsonl") + ".meta.json")
                         .read_text(encoding="utf-8"))
    body_in = a.predictions.read_bytes()
    if meta_in.get("certificacion") != TAG or meta_in.get("predicciones_sha256") != hashlib.sha256(body_in).hexdigest():
        raise SystemExit("Solo predicciones exploratorias NO_CERTIFICADA con hash íntegro")
    preds = {json.loads(l)["id"]: json.loads(l)["sql"] for l in body_in.decode().splitlines() if l.strip()}
    out_dir = ev.EXPLORATORY_DIR / a.subdir / "predictions"
    out_dir.mkdir(parents=True, exist_ok=True)
    pred_p, meta_p = out_dir / f"dev_v2_exploratorio_{a.label}.jsonl", out_dir / f"dev_v2_exploratorio_{a.label}.meta.json"
    if pred_p.exists() or meta_p.exists():
        raise SystemExit(f"Ya existe {pred_p.name}; no se sobrescribe")
    logs = []
    for c in load_cases(a.records):
        p = plan(c["request"], c["db_schema"], c["evidence"], preds[c["id"]])
        logs.append({"id": c["id"], **p, "sql_final": p["sql"] or preds[c["id"]]})
    body = "".join(json.dumps({"id": l["id"], "sql": l["sql_final"]}, ensure_ascii=False) + "\n" for l in logs).encode()
    with pred_p.open("xb") as fh:
        fh.write(body)
    meta = {**{k: meta_in[k] for k in meta_in if k not in ("predicciones_sha256", "fecha_utc", "label")},
            "label": a.label, "predicciones_sha256": hashlib.sha256(body).hexdigest(),
            "origen_predicciones": str(a.predictions), "origen_predicciones_sha256": meta_in["predicciones_sha256"],
            "planificacion": {"componente": "src/evaluation/plan_two_routes_v21.py",
                              "componente_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                              "usa_gold": False, "usa_fixtures": False, "gpu": False,
                              "casos": [{k: l[k] for k in ("id", "estado", "motivo")} for l in logs]},
            "huella_piloto_sha256": ev.pilot_fingerprint(a.records, a.fixtures),
            "fecha_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    with meta_p.open("x", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)
    for l in logs:
        print(l["id"], l["estado"], "-", l["motivo"])
    print("->", pred_p)


if __name__ == "__main__":
    main()
