#!/usr/bin/env python3
"""Valid Efficiency Score CLÁSICO adaptado a PostgreSQL local (EXPLORATORIO, NO_CERTIFICADO). No es BIRD oficial
ni R-VES.

  XIYAN_LOCAL_PG_DSN=... ./venvQLoRA/bin/python src/evaluation/ves_local_v21.py

Fórmula (BIRD, Li et al. 2023; evaluation_ves.py): VES = 100 · (1/N) Σₙ 1(Vₙ = V̂ₙ) · √(mean_clean(t_gold/t_pred)),
N = todas las consultas del conjunto (las incorrectas aportan 0).

Protocolo (fijado antes de medir):
  - Base sintética de volumen realista (≈2,2 M filas) en un esquema aislado del PostgreSQL local, generada con
    semilla fija (setseed) y distribuciones uniformes/sesgadas razonables; FK creadas DESPUÉS de cargar (PostgreSQL
    valida la integridad referencial); ANALYZE. Dominios de texto = valores por defecto + literales de los Gold.
  - Equivalencia: Gold y predicción se ejecutan completos sobre la MISMA base y se comparan con compare_results del
    evaluador (misma regla que EX). Solo los pares equivalentes se cronometran.
  - Tiempo = Planning Time + Execution Time del servidor (EXPLAIN (ANALYZE, TIMING OFF, SUMMARY ON)), sin latencia
    de red/cliente ni tiempos de GPU.
  - 3 rondas de calentamiento; hasta 100 iteraciones (BIRD) con presupuesto de PAIR_BUDGET_S por par
    (mínimo MIN_ITERS); orden Gold/predicha alternado en cada iteración; atípicos: media ± 3σ sobre los cocientes
    (clean_abnormal de BIRD).
  - Fiabilidad: par medible si la mediana de ambos tiempos ≥ MIN_MEDIAN_MS; VES fiable si ≥ 90 % de los pares
    correctos son medibles y la diferencia entre mitades (iteraciones pares/impares) es ≤ 2 puntos.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import secrets
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import sqlglot  # noqa: E402
from sqlglot import exp  # noqa: E402

from evaluation import evaluate_dev_v2 as ev  # noqa: E402
from evaluation.ts_local_v21 import MODELS, SETS, load_cases, load_predictions  # noqa: E402

TAG = "NO_CERTIFICADA"
OUT = ROOT / "outputs/exploratory_v20/oe2_ts_ves/ves"
SCHEMA = "xiyan_eq_ves_v21"
SEED = 0.21
WARMUP, MAX_ITERS, MIN_ITERS, PAIR_BUDGET_S = 3, 100, 20, 25.0
MIN_MEDIAN_MS, MAX_SPLIT_DIFF, MIN_MEASURABLE = 1.0, 2.0, 0.90
TIMEOUT_MS = 120_000
SIZES = {"payment_type": 6, "supplier": 2_000, "customer": 20_000, "dish": 200, "supply": 800,
         "accounting_account": 400, "sales_order": 150_000, "order_item": 450_000, "sales_invoice": 120_000,
         "sales_payment": 150_000, "purchase_invoice": 60_000, "purchase_payment": 80_000,
         "purchase_order_item": 60_000, "inventory_movement": 200_000, "journal_entry": 180_000,
         "journal_entry_detail": 540_000}
DEFAULTS = {"voucher_type": ["FAC", "BOL"], "status": ["PAGADO", "PENDIENTE", "ANULADO", "Completed", "Pending"],
            "book": ["Ventas", "Compras", "Caja", "Diario"], "order_type": ["Mesa", "Delivery", "Llevar"],
            "dish_status": ["Servido", "Pendiente", "Cancelado"],
            "movement_type": ["Entry", "Exit", "Adjustment"], "type": ["Activo", "Pasivo", "Gasto", "Ingreso"],
            "person_type": ["NATURAL", "JURIDICA"], "unit_of_measure": ["KG", "LT", "UND"],
            "affectation_igv": ["GRAVADO", "EXONERADO"], "series": ["F001", "F002", "B001"]}


FIRST = "ARRAY['Ana','Luis','Rosa','Jorge','Carmen','Pedro','Lucia','Diego']"
LAST = "ARRAY['Rios','Quispe','Flores','Torres','Rojas','Diaz','Vega','Salas']"


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def column_literals() -> dict:
    """Literales de texto comparados con cada columna en los Gold (dominios realistas para que los filtros encuentren
    filas). No usa predicciones."""
    out = {}
    for key in SETS:
        for c in load_cases(key):
            for node in sqlglot.parse_one(c["sql"], read="postgres").find_all(exp.EQ, exp.NEQ, exp.In):
                col = node.find(exp.Column)
                for lit in node.find_all(exp.Literal):
                    if col is not None and lit.is_string and not re.match(r"^\d{4}-\d{2}-\d{2}", str(lit.this)):
                        out.setdefault(col.name, set()).add(str(lit.this))
    return {k: sorted(v) for k, v in out.items()}


def arr(col: str, lits: dict, extra=()) -> str:
    vals = sorted(set(DEFAULTS.get(col, [])) | set(lits.get(col, [])) | set(extra))
    return "ARRAY[" + ", ".join("'" + v.replace("'", "''") + "'" for v in vals) + "]"


def pick(a: str) -> str:
    return f"({a})[1 + floor(random() * cardinality({a}))::int]"


def generation_sql(lits: dict) -> list[str]:
    s, n = SCHEMA, SIZES
    d = "DATE '2024-01-01' + floor(random() * 2191)::int"
    ts = "TIMESTAMP '2024-01-01' + random() * INTERVAL '2191 days'"
    codes2 = sorted({c for c in lits.get("code", []) if re.fullmatch(r"\d{2}", c)} |
                    {"10", "12", "14", "20", "40", "42", "60", "61", "62", "63", "65", "70", "75", "77"})
    codes_arr = "ARRAY[" + ", ".join(f"'{c}'" for c in codes2) + "]"
    return [
        f"SELECT setseed({SEED})",
        f"INSERT INTO {s}.payment_type SELECT i, (ARRAY['Efectivo','Tarjeta','Yape','Plin','Transferencia','Credito'])[i], "
        f"true FROM generate_series(1, {n['payment_type']}) i",
        f"INSERT INTO {s}.supplier SELECT i, lpad((20100000000 + i)::text, 11, '0'), 'Proveedor ' || i, random() < 0.9 "
        f"FROM generate_series(1, {n['supplier']}) i",
        f"INSERT INTO {s}.customer SELECT i, lpad((40000000 + i)::text, 8, '0'), {pick(FIRST)}, {pick(LAST)}, "
        f"{pick(arr('person_type', lits))}, random() < 0.95 FROM generate_series(1, {n['customer']}) i",
        f"INSERT INTO {s}.dish SELECT i, 'Plato ' || i, round((5 + random() * 75)::numeric, 2), random() < 0.9 "
        f"FROM generate_series(1, {n['dish']}) i",
        f"INSERT INTO {s}.supply SELECT i, 'Insumo ' || i, {pick(arr('type', lits, ['INSUMO', 'BEBIDA']))}, "
        f"{pick(arr('affectation_igv', lits))}, {pick(arr('unit_of_measure', lits))}, round((random() * 500)::numeric, 2), "
        f"round((random() * 50)::numeric, 2), round((1 + random() * 99)::numeric, 2), round((1 + random() * 99)::numeric, 2), "
        f"random() < 0.9 FROM generate_series(1, {n['supply']}) i",
        # 40 cuentas padre (códigos de 2 dígitos) y 360 subcuentas con código padre || dígitos
        f"INSERT INTO {s}.accounting_account SELECT i, NULL, ({codes_arr})[1 + (i - 1) % cardinality({codes_arr})] || "
        f"CASE WHEN i > cardinality({codes_arr}) THEN (i / cardinality({codes_arr}))::text ELSE '' END, 'Cuenta ' || i, "
        f"{pick(arr('type', lits))}, true FROM generate_series(1, 40) i",
        f"INSERT INTO {s}.accounting_account SELECT i, p, (SELECT code FROM {s}.accounting_account WHERE id = p) || "
        f"lpad((i % 100)::text, 1 + (i % 2), '0'), 'Subcuenta ' || i, {pick(arr('type', lits))}, random() < 0.95 "
        f"FROM (SELECT i, 1 + floor(random() * 40)::int AS p FROM generate_series(41, {n['accounting_account']}) i) x",
        f"INSERT INTO {s}.sales_order SELECT i, {ts}, {pick(arr('status', lits))}, 'P' || i, "
        f"{pick(arr('order_type', lits))} FROM generate_series(1, {n['sales_order']}) i",
        f"INSERT INTO {s}.order_item SELECT i, 1 + floor(random() * {n['sales_order']})::int, "
        f"1 + floor(power(random(), 2) * {n['dish']})::int, q, p, q * p, {pick(arr('dish_status', lits))} "
        f"FROM (SELECT i, (1 + floor(random() * 5))::smallint AS q, round((5 + random() * 75)::numeric, 2) AS p "
        f"FROM generate_series(1, {n['order_item']}) i) x",
        f"INSERT INTO {s}.sales_invoice SELECT i, 1 + floor(random() * {n['sales_order']})::int, "
        f"1 + floor(power(random(), 2) * {n['customer']})::int, {pick(arr('voucher_type', lits))}, "
        f"{pick(arr('series', lits))}, i, {d}, st, round(st * 0.18, 2), round(st * 1.18, 2), {pick(arr('status', lits))} "
        f"FROM (SELECT i, round((10 + random() * 990)::numeric, 2) AS st FROM generate_series(1, {n['sales_invoice']}) i) x",
        f"INSERT INTO {s}.sales_payment SELECT i, 1 + floor(random() * {n['sales_invoice']})::int, "
        f"1 + floor(random() * {n['payment_type']})::int, round((5 + random() * 900)::numeric, 2), {ts} "
        f"FROM generate_series(1, {n['sales_payment']}) i",
        f"INSERT INTO {s}.purchase_invoice SELECT i, 1 + floor(power(random(), 2) * {n['supplier']})::int, "
        f"1 + floor(random() * 20000)::int, {pick(arr('voucher_type', lits))}, {pick(arr('series', lits))}, i, {d}, st, "
        f"round(st * 0.18, 2), round(st * 1.18, 2), {ts}, random() < 0.95 "
        f"FROM (SELECT i, round((10 + random() * 5000)::numeric, 2) AS st FROM generate_series(1, {n['purchase_invoice']}) i) x",
        f"INSERT INTO {s}.purchase_payment SELECT i, 1 + floor(random() * {n['purchase_invoice']})::int, "
        f"1 + floor(random() * {n['payment_type']})::int, round((5 + random() * 5000)::numeric, 2), {ts} "
        f"FROM generate_series(1, {n['purchase_payment']}) i",
        f"INSERT INTO {s}.purchase_order_item SELECT i, 1 + floor(random() * 20000)::int, "
        f"1 + floor(random() * {n['supply']})::int, qo, CASE WHEN random() < 0.2 THEN NULL ELSE round(qo * random()::numeric, 2) END, "
        f"round((1 + random() * 99)::numeric, 2) FROM (SELECT i, round((1 + random() * 99)::numeric, 2) AS qo "
        f"FROM generate_series(1, {n['purchase_order_item']}) i) x",
        f"INSERT INTO {s}.inventory_movement SELECT i, 1 + floor(random() * {n['supply']})::int, "
        f"{pick(arr('movement_type', lits))}, round((random() * 100)::numeric, 2), "
        f"CASE WHEN random() < 0.15 THEN NULL ELSE round((1 + random() * 99)::numeric, 2) END, "
        f"CASE WHEN random() < 0.5 THEN NULL ELSE 'Motivo ' || (i % 7) END, {ts} "
        f"FROM generate_series(1, {n['inventory_movement']}) i",
        f"INSERT INTO {s}.journal_entry SELECT i, {d}, 'Asiento ' || i, {pick(arr('book', lits))}, random() < 0.95, "
        f"'AS-' || i, CASE WHEN r < 0.40 THEN 1 + floor(random() * {n['sales_invoice']})::int END, "
        f"CASE WHEN r >= 0.40 AND r < 0.65 THEN 1 + floor(random() * {n['purchase_invoice']})::int END, "
        f"CASE WHEN random() < 0.3 THEN NULL ELSE 'Contador ' || (i % 5) END, NULL "
        f"FROM (SELECT i, random() AS r FROM generate_series(1, {n['journal_entry']}) i) x",
        f"INSERT INTO {s}.journal_entry_detail SELECT i, 1 + floor(random() * {n['journal_entry']})::int, "
        f"CASE WHEN random() < 0.9 THEN 41 + floor(random() * 360)::int ELSE 1 + floor(random() * 40)::int END, NULL, "
        f"CASE WHEN dc THEN a ELSE 0 END, CASE WHEN dc THEN 0 ELSE a END "
        f"FROM (SELECT i, random() < 0.5 AS dc, round((1 + random() * 2000)::numeric, 2) AS a "
        f"FROM generate_series(1, {n['journal_entry_detail']}) i) x",
    ]


# =========================================================================== base aislada

class VesDB:
    def __init__(self, dsn: str):
        from evaluation.pg_equivalence.runner import assert_local_dsn
        assert_local_dsn(dsn)
        self.dsn = dsn

    def __enter__(self):
        import psycopg
        self.conn = psycopg.connect(self.dsn, autocommit=True)
        self.role = f"xiyan_ves_ro_{secrets.token_hex(4)}"
        return self

    def build(self, lits: dict) -> dict:
        from benchmarks.dev_v2_pilot.run_pilot import union_schema
        from evaluation.pg_equivalence.schema import to_ddl
        tables, fks = union_schema()
        self.conn.execute(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE')
        ddl = to_ddl(tables, fks, SCHEMA)
        creates, alters = [x for x in ddl if not x.startswith("ALTER")], [x for x in ddl if x.startswith("ALTER")]
        t0 = time.time()
        with self.conn.transaction():
            for q in creates:
                self.conn.execute(q)
            for q in generation_sql(lits):
                self.conn.execute(q)
            for q in alters:  # PostgreSQL valida aquí la integridad referencial de todas las filas
                self.conn.execute(q)
        self.conn.execute(f'ANALYZE')
        self.conn.execute(f'CREATE ROLE "{self.role}" NOLOGIN')
        self.conn.execute(f'GRANT USAGE ON SCHEMA "{SCHEMA}" TO "{self.role}"')
        self.conn.execute(f'GRANT SELECT ON ALL TABLES IN SCHEMA "{SCHEMA}" TO "{self.role}"')
        info = {"segundos_generacion": round(time.time() - t0, 1), "tablas": {},
                "version_postgresql": self.conn.execute("SHOW server_version").fetchone()[0]}
        for t in tables:
            cnt, h = self.conn.execute(f'SELECT count(*), coalesce(sum(hashtextextended(x::text, 0)), 0) '
                                       f'FROM "{SCHEMA}"."{t}" x').fetchone()
            info["tablas"][t] = {"filas": cnt, "huella": str(h)}
        info["filas_totales"] = sum(v["filas"] for v in info["tablas"].values())
        info["fk_validadas"] = len(alters)
        return info

    def _tx(self, cur):
        cur.execute("SET TRANSACTION READ ONLY")
        cur.execute(f"SET LOCAL statement_timeout = {TIMEOUT_MS}")
        cur.execute(f'SET LOCAL search_path = "{SCHEMA}"')
        cur.execute(f'SET LOCAL ROLE "{self.role}"')

    def result(self, sql: str):
        with self.conn.transaction(), self.conn.cursor() as cur:
            self._tx(cur)
            cur.execute(sql.strip().rstrip(";"))
            rows = cur.fetchall()
            cols = [d.name for d in cur.description]
            types = []
            for d in cur.description:
                info = self.conn.adapters.types.get(d.type_code)
                types.append(ev.TYPE_CLASS.get(info.name if info else "", "otro"))
            return cols, rows, types

    def server_ms(self, sql: str) -> float:
        with self.conn.transaction(), self.conn.cursor() as cur:
            self._tx(cur)
            cur.execute("EXPLAIN (ANALYZE, TIMING OFF, SUMMARY ON, FORMAT JSON) " + sql.strip().rstrip(";"))
            plan = cur.fetchone()[0][0]
            return plan["Planning Time"] + plan["Execution Time"]

    def __exit__(self, *exc):
        try:
            self.conn.execute(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE')
            self.conn.execute(f'DROP OWNED BY "{self.role}"')
            self.conn.execute(f'DROP ROLE IF EXISTS "{self.role}"')
        finally:
            self.conn.close()


# =========================================================================== medición

def clean_abnormal(xs: list[float]) -> list[float]:
    """BIRD: descarta valores fuera de media ± 3σ (una pasada)."""
    if len(xs) < 3:
        return xs
    m, sd = statistics.mean(xs), statistics.pstdev(xs)
    return [x for x in xs if m - 3 * sd <= x <= m + 3 * sd]


def measure_pair(db: VesDB, gold: str, pred: str) -> dict:
    for _ in range(WARMUP):
        db.server_ms(gold)
        db.server_ms(pred)
    t0 = time.time()
    g0, p0 = db.server_ms(gold), db.server_ms(pred)
    pair_s = max(time.time() - t0, 1e-3)
    iters = max(MIN_ITERS, min(MAX_ITERS, int(PAIR_BUDGET_S / pair_s)))
    tg, tp = [g0], [p0]
    for i in range(1, iters):
        if i % 2:
            b, a = db.server_ms(pred), db.server_ms(gold)
        else:
            a, b = db.server_ms(gold), db.server_ms(pred)
        tg.append(a)
        tp.append(b)
    ratios = [a / b for a, b in zip(tg, tp) if b > 0]
    clean = clean_abnormal(ratios)
    half = lambda k: math.sqrt(statistics.mean(clean_abnormal(ratios[k::2])))  # noqa: E731
    return {"iteraciones": iters, "mediana_gold_ms": statistics.median(tg), "mediana_pred_ms": statistics.median(tp),
            "cv_gold": statistics.pstdev(tg) / statistics.mean(tg), "cv_pred": statistics.pstdev(tp) / statistics.mean(tp),
            "atipicos_descartados": len(ratios) - len(clean), "R": math.sqrt(statistics.mean(clean)),
            "R_mitad_par": half(0), "R_mitad_impar": half(1),
            "medible": min(statistics.median(tg), statistics.median(tp)) >= MIN_MEDIAN_MS}


def main():
    import psycopg
    dsn = os.environ.get("XIYAN_LOCAL_PG_DSN", "")
    OUT.mkdir(parents=True, exist_ok=True)
    ts_ = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    lits = column_literals()
    preds = {k: {m: load_predictions(k, m) for m in MODELS} for k in SETS}
    res = {"metrica": "VES clásico adaptado a PostgreSQL local (no es BIRD oficial ni R-VES)", "certificacion": TAG,
           "protocolo": {"calentamiento": WARMUP, "iteraciones_max": MAX_ITERS, "iteraciones_min": MIN_ITERS,
                         "presupuesto_por_par_s": PAIR_BUDGET_S, "tiempo": "Planning + Execution Time del servidor "
                         "(EXPLAIN ANALYZE, TIMING OFF)", "atipicos": "media ± 3σ sobre t_gold/t_pred",
                         "orden": "alternado Gold/predicha por iteración", "mediana_minima_ms": MIN_MEDIAN_MS,
                         "max_diferencia_mitades": MAX_SPLIT_DIFF, "min_pares_medibles": MIN_MEASURABLE},
           "generador_sha256": sha(Path(__file__)), "literales_por_columna": lits, "conjuntos": {}}
    with VesDB(dsn) as db:
        res["base"] = db.build(lits)
        print("base:", res["base"]["filas_totales"], "filas en", res["base"]["segundos_generacion"], "s")
        cache = {}
        for key in SETS:
            cases = load_cases(key)
            gold_res = {}
            for c in cases:
                try:
                    gold_res[c["id"]] = db.result(c["sql"])
                except psycopg.Error as e:
                    gold_res[c["id"]] = e.sqlstate
            out = {}
            for m in MODELS:
                per = {}
                for c in cases:
                    pred = preds[key][m][0].get(c["id"], "")
                    g = gold_res[c["id"]]
                    rec = {"filas_gold": None if isinstance(g, str) else len(g[1])}
                    if isinstance(g, str):
                        rec.update(correcta=False, motivo=f"Gold falla en la base VES ({g})")
                    elif ev.validate_sql(pred)[1]:
                        rec.update(correcta=False, motivo="SQL inválido o bloqueado")
                    else:
                        try:
                            cmpres = ev.compare_results(g, db.result(pred), c["ordered"])
                            rec.update(correcta=cmpres["ex"], motivo=cmpres["motivo"])
                        except psycopg.Error as e:
                            rec.update(correcta=False, motivo=f"error {e.sqlstate}")
                    if rec["correcta"]:
                        k = (c["id"], pred)
                        if k not in cache:
                            cache[k] = measure_pair(db, c["sql"], pred)
                        rec.update(cache[k])
                    per[c["id"]] = rec
                n = len(cases)
                ok = [r for r in per.values() if r["correcta"]]
                ves = 100 * sum(r["R"] for r in ok) / n
                va = 100 * sum(r["R_mitad_par"] for r in ok) / n
                vb = 100 * sum(r["R_mitad_impar"] for r in ok) / n
                meas = sum(r["medible"] for r in ok) / len(ok) if ok else 0.0
                fiable = bool(ok) and meas >= MIN_MEASURABLE and abs(va - vb) <= MAX_SPLIT_DIFF
                out[m] = {"VES": ves, "n": n, "correctas_en_base_VES": len(ok), "VES_mitad_par": va,
                          "VES_mitad_impar": vb, "pares_medibles": meas, "fiable": fiable,
                          "mediana_gold_ms": statistics.median([r["mediana_gold_ms"] for r in ok]) if ok else None,
                          "mediana_pred_ms": statistics.median([r["mediana_pred_ms"] for r in ok]) if ok else None,
                          "por_caso": per}
                print(key, m, f"VES={ves:.1f}", f"correctas={len(ok)}/{n}", f"mitades={va:.1f}/{vb:.1f}",
                      f"medibles={meas:.0%}", "FIABLE" if fiable else "NO FIABLE", flush=True)
            res["conjuntos"][key] = out
    res["fecha_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    p = OUT / f"resultados_{ts_}.json"
    with p.open("x", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=1, default=str)
    print("->", p)


if __name__ == "__main__":
    main()
