"""Aserciones funcionales con fixtures explícitos y pruebas de determinismo (PostgreSQL LOCAL aislado).

- Los resultados esperados se calculan fuera de SQL (Python) por el autor del caso: son aserciones
  independientes del motor, no una comparación SQL contra SQL.
- Determinismo: el mismo conjunto de datos se carga en orden directo e inverso; una consulta con
  orden total debe devolver la misma secuencia en ambos casos.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from evaluation.pg_equivalence.compare import multiset, norm_value
from evaluation.pg_equivalence.schema import topo_order

DEFAULTS = {"int": 1, "num": Decimal("0"), "boolean": True, "date": date(2000, 1, 1),
            "timestamp": datetime(2000, 1, 1), "text": "x"}


def fill_rows(tables, fks, fixture: dict) -> dict:
    """Completa columnas no indicadas: NULL si es anulable, valor neutro si no. Exige FK explícitas."""
    fk_cols = {(t, c) for (t, c, _, _) in fks}
    out = {}
    for name in tables:
        rows = []
        for i, partial in enumerate(fixture.get(name, []), 1):
            unknown = set(partial) - set(tables[name].columns)
            if unknown:
                raise ValueError(f"{name}: columnas inexistentes {sorted(unknown)}")
            row = {}
            for col in tables[name].columns.values():
                if col.name in partial:
                    row[col.name] = partial[col.name]
                elif col.name == "id":
                    row[col.name] = i
                elif col.nullable:
                    row[col.name] = None
                elif (name, col.name) in fk_cols:
                    raise ValueError(f"{name}.{col.name}: FK obligatoria sin valor en el fixture")
                else:
                    v = DEFAULTS[col.kind]
                    row[col.name] = v[: col.max_len] if isinstance(v, str) and col.max_len else v
            rows.append(row)
        out[name] = rows
    return out


def load(conn, schema, tables, fks, data: dict, reverse: bool = False):
    conn.execute("TRUNCATE " + ", ".join(f'"{schema}"."{t}"' for t in tables) + " CASCADE")
    for t in topo_order(tables, fks):
        rows = list(reversed(data[t])) if reverse else data[t]
        if not rows:
            continue
        cols = list(rows[0])
        q = (f'INSERT INTO "{schema}"."{t}" (' + ", ".join(f'"{c}"' for c in cols) + ") VALUES ("
             + ", ".join(["%s"] * len(cols)) + ")")
        with conn.cursor() as cur:
            cur.executemany(q, [tuple(r[c] for c in cols) for r in rows])


def check_expected(cols, rows, expected_cols, expected_rows, ordered: bool) -> dict:
    res = {"columnas_ok": list(cols) == list(expected_cols), "n": len(rows), "n_esperado": len(expected_rows)}
    if ordered:
        res["filas_ok"] = ([tuple(norm_value(v) for v in r) for r in rows] ==
                           [tuple(norm_value(v) for v in r) for r in expected_rows])
    else:
        res["filas_ok"] = multiset(rows) == multiset(expected_rows)
    res["ok"] = res["columnas_ok"] and res["filas_ok"] and len(expected_rows) > 0
    return res


def same_sequence(a, b) -> bool:
    return [tuple(norm_value(v) for v in r) for r in a] == [tuple(norm_value(v) for v in r) for r in b]


def key_values(cols, rows, keys) -> list:
    idx = [cols.index(k) for k in keys if k in cols]
    return [tuple(norm_value(r[i]) for i in idx) for r in rows]
