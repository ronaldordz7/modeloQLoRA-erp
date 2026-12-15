#!/usr/bin/env python3
"""Ejecuta el plan de equivalencia en un PostgreSQL LOCAL aislado.

Uso (por defecto solo muestra el plan, sin conectarse):
  ./venvQLoRA/bin/python src/evaluation/pg_equivalence/runner.py \
      --plan data/candidates/v2.0_reviewed_proposal/equivalence_plan.jsonl
  XIYAN_LOCAL_PG_DSN='postgresql://usuario@localhost/xiyan_eq_local' \
  ./venvQLoRA/bin/python src/evaluation/pg_equivalence/runner.py --plan ... --execute

Guardas: el DSN debe venir de XIYAN_LOCAL_PG_DSN, apuntar a localhost/socket y a una base cuyo
nombre empiece por 'xiyan_eq'. Nunca lee .env. Crea un esquema temporal xiyan_eq_<hex>, lo
puebla con datos sintéticos, ejecuta cada SQL en transacción READ ONLY con timeout y borra el esquema.
Sin pruebas de carga ni mediciones de rendimiento.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from evaluation.pg_equivalence.compare import aggregate_case, compare  # noqa: E402
from evaluation.pg_equivalence.scenarios import SCENARIOS, generate, harvest_literals  # noqa: E402
from evaluation.pg_equivalence.schema import merge_schemas, to_ddl, topo_order  # noqa: E402

LOCAL_HOSTS = {"", "localhost", "127.0.0.1", "::1"}


def assert_local_dsn(dsn: str) -> dict:
    from psycopg.conninfo import conninfo_to_dict
    info = conninfo_to_dict(dsn)
    host = info.get("host") or ""
    hostaddr = info.get("hostaddr") or ""
    if not (host in LOCAL_HOSTS or host.startswith("/")) or (hostaddr and hostaddr not in LOCAL_HOSTS):
        raise SystemExit(f"Rechazado: host no local ({host or hostaddr})")
    if not str(info.get("dbname", "")).startswith("xiyan_eq"):
        raise SystemExit("Rechazado: la base debe llamarse xiyan_eq* (dedicada a estas pruebas)")
    for k, v in os.environ.items():
        if k.startswith("DATABASE_URL") and v and v.strip() == dsn.strip():
            raise SystemExit(f"Rechazado: el DSN coincide con {k}")
    return info


def load_plan(path: Path) -> list[dict]:
    rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    for r in rows:
        for k in ("id", "sql_original", "sql_propuesto", "tipo_cambio", "schema_text"):
            if k not in r:
                raise ValueError(f"Plan inválido: falta {k}")
    return rows


def run_detailed(plan: list[dict], dsn: str) -> dict:
    """Por caso y escenario: esquema, tipos, filas (NULL vs 0), orden y orden solicitado."""
    import psycopg
    from evaluation.pg_equivalence.compare import aggregate_detailed, compare_detailed
    tables, fks = merge_schemas(r["schema_text"] for r in plan)
    literals, dates = harvest_literals([r["sql_original"] for r in plan] + [r["sql_propuesto"] for r in plan])
    schema = f"xiyan_eq_{secrets.token_hex(4)}"
    per = {r["id"]: {} for r in plan}
    with psycopg.connect(dsn, autocommit=True) as conn:
        try:
            for stmt in to_ddl(tables, fks, schema):
                conn.execute(stmt)
            for sc in SCENARIOS:
                _load(conn, schema, tables, fks, generate(tables, fks, sc, literals, dates))
                for r in plan:
                    try:
                        oc, orows, ot = _query(conn, schema, r["sql_original"], types=True)
                        if r["sql_propuesto"].strip() == r["sql_original"].strip():
                            nc, nrows, nt = oc, orows, ot
                        else:
                            nc, nrows, nt = _query(conn, schema, r["sql_propuesto"], types=True)
                        per[r["id"]][sc] = compare_detailed(r["tipo_cambio"], oc, orows, ot, nc, nrows, nt,
                                                            [tuple(k) for k in r.get("order_keys", [])])
                    except psycopg.Error as e:
                        per[r["id"]][sc] = {"error": e.sqlstate or type(e).__name__}
        finally:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
    by_id = {r["id"]: r for r in plan}
    return {i: {"tipo_cambio": by_id[i]["tipo_cambio"], **aggregate_detailed(by_id[i]["tipo_cambio"], v),
                "detalle": v} for i, v in per.items()}


def _load(conn, schema, tables, fks, data):
    conn.execute("TRUNCATE " + ", ".join(f'"{schema}"."{t}"' for t in tables) + " CASCADE")
    for t in topo_order(tables, fks):
        rows = data[t]
        if not rows:
            continue
        cols = list(rows[0])
        q = (f'INSERT INTO "{schema}"."{t}" (' + ", ".join(f'"{c}"' for c in cols) + ") VALUES ("
             + ", ".join(["%s"] * len(cols)) + ")")
        with conn.cursor() as cur:
            cur.executemany(q, [tuple(r[c] for c in cols) for r in rows])


def run(plan: list[dict], dsn: str) -> dict:
    import psycopg
    tables, fks = merge_schemas(r["schema_text"] for r in plan)
    literals, dates = harvest_literals([r["sql_original"] for r in plan] + [r["sql_propuesto"] for r in plan])
    schema = f"xiyan_eq_{secrets.token_hex(4)}"
    results = {r["id"]: [] for r in plan}
    with psycopg.connect(dsn, autocommit=True) as conn:
        try:
            for stmt in to_ddl(tables, fks, schema):
                conn.execute(stmt)
            for sc in SCENARIOS:
                data = generate(tables, fks, sc, literals, dates)
                conn.execute("TRUNCATE " + ", ".join(f'"{schema}"."{t}"' for t in tables) + " CASCADE")
                for t in topo_order(tables, fks):
                    rows = data[t]
                    if not rows:
                        continue
                    cols = list(rows[0])
                    q = (f'INSERT INTO "{schema}"."{t}" (' + ", ".join(f'"{c}"' for c in cols) + ") VALUES ("
                         + ", ".join(["%s"] * len(cols)) + ")")
                    with conn.cursor() as cur:
                        cur.executemany(q, [tuple(r[c] for c in cols) for r in rows])
                for r in plan:
                    try:
                        o_cols, o_rows = _query(conn, schema, r["sql_original"])
                        n_cols, n_rows = _query(conn, schema, r["sql_propuesto"])
                        st, _ = compare(r["tipo_cambio"], o_cols, o_rows, n_cols, n_rows,
                                        [tuple(k) for k in r.get("order_keys", [])])
                        results[r["id"]].append((st, len(o_rows)))
                    except psycopg.Error as e:
                        results[r["id"]].append(("ERROR", 0))
                        print(f"{r['id']} [{sc}] error {e.sqlstate}", flush=True)
        finally:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
    return {i: {"estado": aggregate_case(v), "escenarios": dict(zip(SCENARIOS, [s for s, _ in v]))}
            for i, v in results.items()}


def _query(conn, schema, sql, types=False):
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY")
        conn.execute("SET LOCAL statement_timeout = '5s'")
        conn.execute(f'SET LOCAL search_path = "{schema}"')
        with conn.cursor() as cur:
            cur.execute(sql.strip().rstrip(";"))
            cols = [d.name for d in cur.description]
            rows = cur.fetchall()
            if types:
                return cols, rows, [d.type_code for d in cur.description]
            return cols, rows


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--plan", type=Path, required=True)
    p.add_argument("--execute", action="store_true", help="Conectar al PostgreSQL local y ejecutar")
    p.add_argument("--detailed", action="store_true", help="Comparación por dimensiones (Fase 3)")
    p.add_argument("--out-dir", type=Path, default=ROOT / "audits/v2.0_reviewed")
    a = p.parse_args()
    plan = load_plan(a.plan)
    tables, fks = merge_schemas(r["schema_text"] for r in plan)
    print(f"Plan: {len(plan)} casos | {len(tables)} tablas | {len(fks)} FK | escenarios: {', '.join(SCENARIOS)}")
    if not a.execute:
        print("Modo plan: sin conexión. Use --execute con XIYAN_LOCAL_PG_DSN para ejecutar.")
        return
    dsn = os.environ.get("XIYAN_LOCAL_PG_DSN", "")
    if not dsn:
        raise SystemExit("Falta XIYAN_LOCAL_PG_DSN")
    assert_local_dsn(dsn)
    out_dir = a.out_dir.resolve()
    if not out_dir.is_relative_to(ROOT / "audits"):
        raise SystemExit("--out-dir debe estar dentro de audits/")
    out_dir.mkdir(parents=True, exist_ok=True)
    res = run_detailed(plan, dsn) if a.detailed else run(plan, dsn)
    out = out_dir / f"equivalence_results_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    with out.open("x", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=2)
    print("Resultados:", out.relative_to(ROOT))


if __name__ == "__main__":
    main()
