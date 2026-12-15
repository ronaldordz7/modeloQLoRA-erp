#!/usr/bin/env python3
"""Validación y corrección controlada de SQL generado (EXPLORATORIO, NO_CERTIFICADO).

  XIYAN_LOCAL_PG_DSN=... ./venvQLoRA/bin/python src/evaluation/sql_repair_v21.py \
      --predictions outputs/exploratory_v20/predictions/dev_v2_exploratorio_struct.jsonl --label struct_corregido_v1

Entradas por caso: SOLO el SQL predicho, el M-Schema y la solicitud JSON del prompt. Nunca el SQL Gold ni los fixtures.

1. Validación: validate_sql del evaluador (solo SELECT, una sentencia, sin nodos ni funciones prohibidos) y ejecución
   en PostgreSQL local aislado (IsolatedExecutor: esquema y rol temporales, READ ONLY, statement_timeout) sobre las
   tablas VACÍAS del M-Schema. Detecta 42601 (sintaxis), 42703 (columna inexistente), 42P01 (tabla/alias fuera de
   ámbito), 42702 (ambigüedad), etc.
2. Correcciones deterministas (solo si preservan la semántica y la ejecución posterior no da error):
   R1 alias de tabla que es palabra reservada de PostgreSQL → renombrado (solo el alias y sus referencias).
   R2 orden de las columnas de métrica según request.metrics (projection_principle, approved_by_user: «order
      preserved»). Solo permuta las columnas cuyo alias es una métrica solicitada; no toca dimensiones (su catálogo y
      la extensión P-DIM están pendientes) ni añade/quita columnas; se omite si hay referencias ordinales.
3. Errores verificables sin corrección determinista → candidatos a UNA regeneración correctiva (corrective_prompt):
   el modelo recibe su SQL y el error de PostgreSQL, nunca el Gold. Esta etapa no usa GPU.
No cambia JOIN, filtros, agregaciones ni columnas por suposición.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import sqlglot  # noqa: E402
from sqlglot import exp  # noqa: E402

from evaluation import evaluate_dev_v2 as ev  # noqa: E402

TAG = ev.EXPLORATORY_TAG
# Palabras reservadas de PostgreSQL (tabla C-1, "reserved") que un modelo puede usar como alias de tabla.
PG_RESERVED = {"all", "analyse", "analyze", "and", "any", "array", "as", "asc", "asymmetric", "both", "case", "cast",
               "check", "collate", "column", "constraint", "create", "current_date", "current_role", "current_time",
               "current_timestamp", "current_user", "default", "deferrable", "desc", "distinct", "do", "else", "end",
               "except", "false", "fetch", "for", "foreign", "from", "grant", "group", "having", "in", "initially",
               "intersect", "into", "lateral", "leading", "limit", "localtime", "localtimestamp", "not", "null",
               "offset", "on", "only", "or", "order", "placing", "primary", "references", "returning", "select",
               "session_user", "some", "symmetric", "table", "then", "to", "trailing", "true", "union", "unique",
               "user", "using", "variadic", "when", "where", "window", "with",
               # reservadas "requires AS" / no reservadas como alias de tabla sin comillas en PG ≥ 9
               "is", "isnull", "notnull", "join", "left", "right", "inner", "outer", "full", "cross", "natural"}
ALIAS_DEF = re.compile(r"\b(FROM|JOIN)(\s+[A-Za-z_]\w*\s+)(AS\s+)?([A-Za-z_]\w*)\b", re.I)


# --------------------------------------------------------------------------- validación

def pg_check(executor, db_schema: str, sql: str) -> dict | None:
    """Ejecuta sobre tablas vacías del M-Schema. → None si ejecuta; si no, {sqlstate, categoria, mensaje}."""
    import psycopg
    from evaluation.pg_equivalence.schema import parse_mschema
    tables, fks = parse_mschema(db_schema)
    executor.setup(tables, fks)
    try:
        executor.query(sql)
        return None
    except psycopg.Error as e:
        msg = (e.diag.message_primary or str(e)).splitlines()[0][:200] if getattr(e, "diag", None) else str(e)[:200]
        return {"sqlstate": e.sqlstate, "categoria": ev.classify_pg_error(e.sqlstate), "mensaje": msg}
    except RuntimeError as e:
        return {"sqlstate": None, "categoria": "EJECUCION", "mensaje": str(e)[:200]}


def static_check(sql: str) -> dict | None:
    _, cat, why = ev.validate_sql(sql)
    return {"sqlstate": None, "categoria": cat, "mensaje": why} if cat else None


# --------------------------------------------------------------------------- R1 alias reservado

def reserved_aliases(sql: str) -> list[str]:
    """Alias de tabla reservados que además se usan como calificador (`alias.col`): así una palabra clave que sigue
    a una tabla sin alias (p. ej. `FROM t WHERE`) nunca se toma por alias."""
    found = []
    ev._outside_literals(sql, lambda s: found.extend(m.group(4) for m in ALIAS_DEF.finditer(s)
                                                     if m.group(4).lower() in PG_RESERVED) or s)
    return sorted({a.lower() for a in found
                   if re.search(rf"(?<![\w.]){re.escape(a)}\.[A-Za-z_\"]", ev._outside_literals(sql, lambda s: s),
                                re.I)})


def rename_reserved_aliases(sql: str) -> tuple[str, list[str]]:
    names = reserved_aliases(sql)
    if not names:
        return sql, []
    used = {w.lower() for w in re.findall(r"[A-Za-z_]\w*", sql)}
    mapping = {}
    for n in names:
        new = f"{n}_t"
        while new in used:
            new += "_"
        mapping[n] = new

    def fix(seg: str) -> str:
        for old, new in mapping.items():
            seg = re.sub(rf"\b(FROM|JOIN)(\s+[A-Za-z_]\w*\s+)(AS\s+)?{old}\b", rf"\g<1>\g<2>\g<3>{new}", seg, flags=re.I)
            seg = re.sub(rf"(?<![\w.]){old}\.(?=[A-Za-z_\"])", f"{new}.", seg, flags=re.I)
        return seg
    return ev._outside_literals(sql, fix), [f"{o}→{n}" for o, n in mapping.items()]


# --------------------------------------------------------------------------- R2 orden de métricas

def _top_select(root):
    return root if isinstance(root, exp.Select) else None


def reorder_metrics(sql: str, metrics: list[str]) -> tuple[str, str | None]:
    """→ (sql, motivo). Permuta solo las columnas-métrica para seguir el orden de request.metrics."""
    root, cat, _ = ev.validate_sql(sql)
    sel = _top_select(root) if not cat else None
    if sel is None or not metrics:
        return sql, None
    for key in ("order", "group"):
        node = sel.args.get(key)
        for e in (node.expressions if node else []):
            t = e.this if isinstance(e, exp.Ordered) else e
            if isinstance(t, exp.Literal) and t.is_int:
                return sql, "omitido: referencias ordinales (ORDER/GROUP BY n)"
    cols = sel.expressions
    names = [e.alias_or_name for e in cols]
    if len(set(names)) != len(names):
        return sql, "omitido: nombres de salida repetidos"
    slots = [i for i, n in enumerate(names) if n in metrics]
    if {names[i] for i in slots} != set(metrics):
        return sql, "omitido: no aparecen todas las métricas solicitadas"
    current = [names[i] for i in slots]
    if current == list(metrics):
        return sql, None
    by_name = {names[i]: cols[i] for i in slots}
    new_cols = list(cols)
    for slot, m in zip(slots, metrics):
        new_cols[slot] = by_name[m]
    fixed = sel.copy()
    fixed.set("expressions", [c.copy() for c in new_cols])
    out = fixed.sql(dialect="postgres") + ";"
    # Garantía: mismo AST salvo el orden del SELECT.
    a, b = sqlglot.parse_one(sql.rstrip(";"), read="postgres"), sqlglot.parse_one(out.rstrip(";"), read="postgres")
    if sorted(e.sql() for e in a.expressions) != sorted(e.sql() for e in b.expressions):
        return sql, "omitido: la permutación alteró expresiones"
    a.set("expressions", []), b.set("expressions", [])
    if a != b:
        return sql, "omitido: la permutación alteró otras cláusulas"
    return out, f"métricas {current} → {list(metrics)}"


# --------------------------------------------------------------------------- regeneración (sin GPU aquí)

def corrective_prompt(prompt: str, sql: str, error: dict) -> str:
    """Prompt de UNA regeneración: el original + el SQL previo + el error de PostgreSQL. Nunca el Gold."""
    tail = "```sql"
    if not prompt.endswith(tail):
        raise ValueError("prompt sin el cierre esperado")
    note = (f"〖Previous attempt〗\n{sql}\n〖PostgreSQL error〗\n{error.get('sqlstate')}: {error.get('mensaje')}\n"
            "Fix only what causes this error and keep the rest of the query.\n\n")
    return prompt[: -len(tail)] + note + tail


# --------------------------------------------------------------------------- orquestación

def repair_case(executor, case: dict, sql: str) -> dict:
    """case: {id, request, db_schema} (sin Gold). → registro con sql_final, errores y acciones."""
    log = {"id": case["id"], "sql_original": sql, "acciones": [], "observaciones": []}
    err = static_check(sql) or pg_check(executor, case["db_schema"], sql)
    log["error_original"] = err
    cur = sql
    if err and err["sqlstate"] == "42601":
        cand, ren = rename_reserved_aliases(cur)
        if ren and not (static_check(cand) or pg_check(executor, case["db_schema"], cand)):
            cur, err = cand, None
            log["acciones"].append({"regla": "R1_alias_reservado", "detalle": ren})
    if err is None:
        cand, why = reorder_metrics(cur, case["request"].get("metrics") or [])
        if cand != cur and not pg_check(executor, case["db_schema"], cand):
            cur = cand
            log["acciones"].append({"regla": "R2_orden_metricas", "detalle": why})
        elif why:
            log["observaciones"].append(why)
    log["error_final"] = err
    log["regeneracion"] = "CANDIDATO" if err and err["categoria"] in ("SINTACTICO", "SEMANTICO") else None
    log["sql_final"] = cur
    return log


def load_cases(records: Path) -> list[dict]:
    """Solo id, request, db_schema y prompt: el SQL Gold y los fixtures no se leen en este componente."""
    out = []
    for line in records.read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            out.append({"id": r["id"], "request": r["request"], "db_schema": r["db_schema"], "prompt": r.get("prompt")})
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--predictions", type=Path, required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--records", type=Path, default=ev.DEFAULTS["records"])
    ap.add_argument("--fixtures", type=Path, default=ev.DEFAULTS["fixtures"])
    a = ap.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", a.label):
        raise SystemExit("label inválido")
    dsn = os.environ.get("XIYAN_LOCAL_PG_DSN")
    if not dsn:
        raise SystemExit("Falta XIYAN_LOCAL_PG_DSN (PostgreSQL local aislado)")
    meta_in = json.loads(a.predictions.with_name(a.predictions.name.removesuffix(".jsonl") + ".meta.json")
                         .read_text(encoding="utf-8"))
    body_in = a.predictions.read_bytes()
    if meta_in.get("certificacion") != TAG or meta_in.get("predicciones_sha256") != hashlib.sha256(body_in).hexdigest():
        raise SystemExit("Solo predicciones exploratorias NO_CERTIFICADA con hash íntegro")
    preds = {json.loads(l)["id"]: json.loads(l)["sql"] for l in body_in.decode().splitlines() if l.strip()}
    cases = load_cases(a.records)
    out_dir = ev.EXPLORATORY_DIR / "correccion_v1" / "predictions"
    out_dir.mkdir(parents=True, exist_ok=True)
    pred_p = out_dir / f"dev_v2_exploratorio_{a.label}.jsonl"
    meta_p = out_dir / f"dev_v2_exploratorio_{a.label}.meta.json"
    if pred_p.exists() or meta_p.exists():
        raise SystemExit(f"Ya existe {pred_p.name}; no se sobrescribe")
    logs = []
    with ev.IsolatedExecutor(dsn) as ex:
        for c in cases:
            logs.append(repair_case(ex, c, preds[c["id"]]))
    body = "".join(json.dumps({"id": l["id"], "sql": l["sql_final"]}, ensure_ascii=False) + "\n" for l in logs).encode()
    with pred_p.open("xb") as fh:
        fh.write(body)
    meta = {**{k: meta_in[k] for k in meta_in if k not in ("predicciones_sha256", "fecha_utc", "label")},
            "label": a.label, "predicciones_sha256": hashlib.sha256(body).hexdigest(),
            "origen_predicciones": str(a.predictions), "origen_predicciones_sha256": meta_in["predicciones_sha256"],
            "correccion": {"componente": "src/evaluation/sql_repair_v21.py",
                           "componente_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                           "usa_gold": False, "gpu": False, "casos": logs},
            "huella_piloto_sha256": ev.pilot_fingerprint(a.records, a.fixtures),
            "fecha_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    with meta_p.open("x", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)
    for l in logs:
        e0, e1 = l["error_original"], l["error_final"]
        print(l["id"], (e0 or {}).get("sqlstate"), "->", (e1 or {}).get("sqlstate"),
              [x["regla"] for x in l["acciones"]], l["regeneracion"] or "", l["observaciones"])
    print("->", pred_p)


if __name__ == "__main__":
    main()
