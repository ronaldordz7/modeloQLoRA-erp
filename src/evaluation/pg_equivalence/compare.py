"""Comparación de resultados según el tipo de cambio declarado."""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime
from decimal import Decimal


def norm_value(v):
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, Decimal, float)):
        d = Decimal(str(v))
        return d.normalize() if d != 0 else Decimal(0)
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return str(v)


def multiset(rows) -> Counter:
    return Counter(tuple(norm_value(v) for v in r) for r in rows)


def _sort_key(v):
    return (v is None, v)


def is_sorted(cols, rows, keys) -> bool:
    """keys: [(columna, 'asc'|'desc')]. NULL al final en ASC y al inicio en DESC (predeterminado PostgreSQL)."""
    idx = [(cols.index(c), d) for c, d in keys if c in cols]
    if not idx:
        return True
    norm_rows = [tuple(norm_value(v) for v in r) for r in rows]
    for a, b in zip(norm_rows, norm_rows[1:]):
        for i, d in idx:
            x, y = a[i], b[i]
            if x == y:
                continue
            if d == "desc":
                ok = x is None or (y is not None and x > y)
            else:
                ok = y is None or (x is not None and x < y)
            if not ok:
                return False
            break
    return True


def compare(change_type, orig_cols, orig_rows, new_cols, new_rows, order_keys=()):
    """Devuelve (estado, detalle). estado: IGUAL | DIFERENTE."""
    if change_type == "ESQUEMA_SALIDA":
        missing = [c for c in new_cols if c not in orig_cols]
        if missing:
            return "DIFERENTE", f"columnas nuevas no presentes en el original: {missing}"
        idx = [orig_cols.index(c) for c in new_cols]
        orig_rows = [tuple(r[i] for i in idx) for r in orig_rows]
    elif list(orig_cols) != list(new_cols):
        return "DIFERENTE", "columnas distintas"
    if len(orig_rows) != len(new_rows):
        return "DIFERENTE", f"filas {len(orig_rows)} vs {len(new_rows)}"
    if multiset(orig_rows) != multiset(new_rows):
        return "DIFERENTE", "multiconjunto distinto"
    if order_keys and not is_sorted(list(new_cols), new_rows, order_keys):
        return "DIFERENTE", "el resultado propuesto no respeta el orden solicitado"
    return "IGUAL", ""


def _null_zero_only(a: Counter, b: Counter) -> bool:
    """True si las diferencias desaparecen al tratar NULL y 0 como iguales."""
    def z(c):
        return Counter(tuple(Decimal(0) if v is None else v for v in k) for k in c.elements())
    return a != b and z(a) == z(b)


def compare_detailed(change_type, oc, orows, otypes, nc, nrows, ntypes, order_keys=()) -> dict:
    """Comparación por dimensiones: esquema, tipos, filas (incl. NULL vs 0), orden."""
    oc, nc = list(oc), list(nc)
    if change_type == "ESQUEMA_AMPLIACION" and oc != nc and all(c in nc for c in oc):
        # el propuesto añade columnas: se compara el propuesto proyectado sobre las columnas originales
        idx_new = [nc.index(c) for c in oc]
        out = {"esquema": "AMPLIACION_DEL_ORIGINAL", "n_original": len(orows), "n_propuesto": len(nrows)}
        nproj = [tuple(r[i] for i in idx_new) for r in nrows]
        out["tipos"] = "IGUALES" if [ntypes[i] for i in idx_new] == list(otypes) else "DIFERENTES"
        a, b = multiset(orows), multiset(nproj)
        out["filas"] = "IGUALES" if a == b else ("DIFIEREN_SOLO_NULL_VS_CERO" if _null_zero_only(a, b) else
                                                 "DIFERENTES")
        out["orden"] = "N/A"
        out["orden_solicitado"] = "NO_APLICA"
        return out
    if oc == nc:
        esquema, idx = "IDENTICO", list(range(len(oc)))
    elif change_type == "RENOMBRADO" and len(oc) == len(nc):
        esquema, idx = "RENOMBRADO_POSICIONAL", list(range(len(oc)))
    elif all(c in oc for c in nc):
        esquema, idx = "PROYECCION_DEL_ORIGINAL", [oc.index(c) for c in nc]
    else:
        esquema, idx = "DIFERENTE", None
    out = {"esquema": esquema, "n_original": len(orows), "n_propuesto": len(nrows)}
    if idx is None:
        out.update(tipos="N/A", filas="N/A", orden="N/A", orden_solicitado="N/A")
        return out
    out["tipos"] = "IGUALES" if [otypes[i] for i in idx] == list(ntypes) else "DIFERENTES"
    proj = [tuple(r[i] for i in idx) for r in orows]
    a, b = multiset(proj), multiset(nrows)
    out["filas"] = "IGUALES" if a == b else ("DIFIEREN_SOLO_NULL_VS_CERO" if _null_zero_only(a, b) else "DIFERENTES")
    if out["filas"] == "IGUALES":
        same_seq = [tuple(norm_value(v) for v in r) for r in proj] == [tuple(norm_value(v) for v in r) for r in nrows]
        out["orden"] = "SECUENCIA_IDENTICA" if same_seq else "MISMAS_FILAS_ORDEN_DISTINTO"
    else:
        out["orden"] = "N/A"
    if order_keys and any(k in nc for k, _ in order_keys):
        out["orden_solicitado"] = "RESPETADO" if is_sorted(nc, nrows, order_keys) else "NO_RESPETADO"
    else:
        out["orden_solicitado"] = "NO_APLICA"
    return out


def scenario_ok(change_type, d: dict) -> bool:
    allowed_schema = {"ESQUEMA_SALIDA": {"IDENTICO", "PROYECCION_DEL_ORIGINAL"},
                      "ESQUEMA_AMPLIACION": {"IDENTICO", "AMPLIACION_DEL_ORIGINAL"},
                      "RENOMBRADO": {"IDENTICO", "RENOMBRADO_POSICIONAL"}}.get(change_type, {"IDENTICO"})
    return (d["esquema"] in allowed_schema and d["tipos"] == "IGUALES" and d["filas"] == "IGUALES"
            and d["orden_solicitado"] != "NO_RESPETADO")


def aggregate_detailed(change_type, per_scenario: dict) -> dict:
    """per_scenario: {escenario: dict de compare_detailed | {'error': sqlstate}}."""
    errors = {s: d["error"] for s, d in per_scenario.items() if "error" in d}
    ok = {s: scenario_ok(change_type, d) for s, d in per_scenario.items() if "error" not in d}
    non_empty = [s for s, d in per_scenario.items() if "error" not in d and (d["n_original"] or d["n_propuesto"])]
    if errors:
        estado = "ERROR_EJECUCION"
    elif not all(ok.values()):
        estado = "NO_EQUIVALENTE"
    elif not non_empty:
        estado = "INCONCLUSO_SIN_FILAS"
    else:
        estado = "EQUIVALENTE_EN_ESCENARIOS"
    return {"estado": estado, "escenarios_con_filas": non_empty, "escenarios_con_diferencias":
            sorted(s for s, v in ok.items() if not v), "errores": errors}


def aggregate_case(results) -> str:
    """results: lista de (estado, n_filas). EQUIVALENTE solo si todo es IGUAL y algún escenario tuvo filas."""
    if any(s == "ERROR" for s, _ in results):
        return "ERROR_EJECUCION"
    if any(s == "DIFERENTE" for s, _ in results):
        return "NO_EQUIVALENTE"
    if all(n == 0 for _, n in results):
        return "INCONCLUSO_SIN_FILAS"
    return "EQUIVALENTE_EN_ESCENARIOS"
