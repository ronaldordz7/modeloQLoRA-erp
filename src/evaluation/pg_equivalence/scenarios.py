"""Generación determinista de datos sintéticos por escenario (sin datos reales).

Escenarios:
  base          valores variados en jul-oct 2026, ~10 % NULL en columnas anulables.
  nulls         50 % NULL en columnas anulables (incluidas FK anulables).
  ties          valores numéricos y de texto repetidos: empates en ORDER BY/LIMIT y en grupos.
  empty_period  todas las fechas en 2024: períodos de 2025-2026 vacíos.
  boundaries    fechas exactamente en los límites de período (00:00 inicial, fin exclusivo, último instante).
  skew          un padre concentra los hijos; varios padres sin hijos (LEFT JOIN, anti-join, COALESCE).
  empty_children tablas hoja vacías (agregados sin filas).
"""
from __future__ import annotations

import random
import re
from datetime import date, datetime, timedelta
from decimal import Decimal

from evaluation.pg_equivalence.schema import topo_order

SCENARIOS = ("base", "nulls", "ties", "empty_period", "boundaries", "skew", "empty_children", "dense")
# dense: 200 filas por tabla y literales cosechados siempre que existan (cobertura de filtros conjuntos).


def harvest_literals(sqls) -> tuple[dict, set]:
    """Literales de texto por nombre de columna y fechas límite usadas en los SQL (solo para la BD local)."""
    by_col, dates = {}, set()
    for sql in sqls:
        for col, lit in re.findall(r"\b(?:\w+\.)?(\w+)\s*(?:=|<>|!=)\s*'([^']*)'", sql):
            if not re.match(r"\d{4}-\d{2}-\d{2}", lit):
                by_col.setdefault(col, set()).add(lit)
        for col, lit in re.findall(r"\b(?:\w+\.)?(\w+)\s+I?LIKE\s+'%([^%']+)%'", sql, re.I):
            by_col.setdefault(col, set()).add(lit)
        for d in re.findall(r"'(\d{4}-\d{2}-\d{2})", sql):
            dates.add(d)
    return {k: sorted(v) for k, v in by_col.items()}, dates


def _boundary_values(dates, kind):
    out = []
    for d in sorted(dates):
        day = date.fromisoformat(d)
        if kind == "date":
            out += [day, day - timedelta(days=1)]
        else:
            start = datetime(day.year, day.month, day.day)
            out += [start, start - timedelta(microseconds=1), start + timedelta(hours=12)]
    return out


def generate(tables, fks, scenario: str, literals: dict, dates: set, seed: int = 7) -> dict:
    if scenario not in SCENARIOS:
        raise ValueError(scenario)
    rnd = random.Random(f"{seed}-{scenario}")
    parents_of = {}
    for (t, c, rt, rc) in fks:
        parents_of.setdefault(t, {})[c] = (rt, rc)
    referenced = {fk[2] for fk in fks}
    leaves = {t for t in tables if t not in referenced}
    data = {}
    null_rate = {"base": 0.1, "nulls": 0.5}.get(scenario, 0.1)
    for name in topo_order(tables, fks):
        t = tables[name]
        n = 0 if (scenario == "empty_children" and name in leaves and name in parents_of) else (
            200 if scenario == "dense" else 30 if scenario == "skew" else 24)
        rows = []
        for i in range(1, n + 1):
            row = {}
            for col in t.columns.values():
                if col.pk and col.name == "id":
                    row[col.name] = i
                    continue
                if col.name in parents_of.get(name, {}):
                    rt, rc = parents_of[name][col.name]
                    pool = [r[rc] for r in data.get(rt, [])] if rt != name else list(range(1, i))
                    if col.nullable and (not pool or rnd.random() < null_rate):
                        row[col.name] = None
                    elif not pool:
                        row[col.name] = None if col.nullable else 1
                    elif scenario == "skew":
                        row[col.name] = pool[0] if rnd.random() < 0.7 else rnd.choice(pool[: max(1, len(pool) // 2)])
                    else:
                        row[col.name] = rnd.choice(pool)
                    continue
                if col.nullable and rnd.random() < null_rate:
                    row[col.name] = None
                    continue
                row[col.name] = _value(col, i, rnd, scenario, literals.get(col.name, []), dates)
            rows.append(row)
        data[name] = rows
    return data


def _value(col, i, rnd, scenario, lits, dates):
    k = col.kind
    if k == "int":
        return rnd.choice([1, 2, 2, 3]) if scenario == "ties" else rnd.randint(-3, 50)
    if k == "num":
        if scenario == "ties":
            return Decimal(rnd.choice(["10.00", "10.00", "5.50", "0.00"]))
        return Decimal(rnd.choice([0, rnd.randint(1, 20000)])) / 100
    if k == "boolean":
        return rnd.random() < 0.6
    if k in ("date", "timestamp"):
        if scenario == "empty_period":
            base = datetime(2024, 3, 1) + timedelta(days=rnd.randint(0, 60), hours=rnd.randint(0, 23))
        elif scenario == "boundaries" and dates:
            base = rnd.choice(_boundary_values(dates, k))
        elif dates:  # repartir las filas por los períodos que usan los SQL (incluidas variantes de otros años)
            d0 = date.fromisoformat(rnd.choice(sorted(dates)))
            base = datetime(d0.year, d0.month, d0.day) + timedelta(days=rnd.randint(0, 27),
                                                                   hours=rnd.randint(0, 23), minutes=rnd.randint(0, 59))
        else:
            base = datetime(2026, 7, 15) + timedelta(days=rnd.randint(0, 92), hours=rnd.randint(0, 23),
                                                     minutes=rnd.randint(0, 59))
        if k == "date":
            return base.date() if isinstance(base, datetime) else base
        return base if isinstance(base, datetime) else datetime(base.year, base.month, base.day)
    # texto (truncado a varchar(n))
    if lits and (scenario == "dense" or rnd.random() < 0.6):
        v = rnd.choice(lits)
    elif scenario == "ties":
        v = rnd.choice(["A", "A", "B"])
    else:
        v = f"{col.name[:4]}{i:03d}"
    return v[: col.max_len] if col.max_len else v
