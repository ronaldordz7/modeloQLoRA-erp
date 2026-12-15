"""Piloto dev_v2 — fixtures dirigidos adicionales de Fase 5 (extiende cases.py sin modificarlo).

Motivo: BDEV2-0001 y BDEV2-0009 fallaron R3 (filas en un único escenario) con los criterios S5/S6 v1. Se añaden
fixtures derivados de la semántica de la solicitud (umbral de HAVING exacto, períodos límite) con resultados
esperados calculados por las mismas funciones Python independientes del SQL. Criterios y SQL Gold sin cambios.
"""
from __future__ import annotations

from benchmarks.dev_v2_pilot import cases as _base
from benchmarks.dev_v2_pilot.cases import AUTHOR, CUST, PT, REVIEWER, D, dt, sinv, supply  # noqa: F401


def _pay(i, inv, amount, ts):
    return {"id": i, "sales_invoice_id": inv, "payment_type_id": 1, "amount": D(amount), "paid_at": ts}


def _adj(i, s, ts, t="Adjustment"):
    return {"id": i, "supply_id": s, "movement_type": t, "quantity": D("-1"), "unit_cost": None, "reason": "ajuste",
            "moved_at": ts}


_INV = [sinv(1, 1), sinv(2, 2), sinv(3, 3)]
EXTRA = {
    "BDEV2-0001": [
        {"payment_type": PT[:1], "customer": CUST, "sales_invoice": _INV, "sales_payment": [
            _pay(1, 1, "300.00", dt(2027, 1, 15)), _pay(2, 1, "300.00", dt(2027, 2, 15)),
            _pay(3, 2, "501.00", dt(2027, 3, 31, 23, 59, 59)), _pay(4, 3, "499.99", dt(2027, 3, 1))]},
        {"payment_type": PT[:1], "customer": CUST, "sales_invoice": _INV, "sales_payment": [
            _pay(1, 1, "500.01", dt(2027, 1, 1)), _pay(2, 2, "500.00", dt(2027, 2, 1)),
            _pay(3, 3, "600.00", dt(2027, 4, 1))]},
    ],
    "BDEV2-0009": [
        {"supply": [supply(1), supply(2)], "inventory_movement": [
            _adj(1, 1, dt(2027, 4, 1)), _adj(2, 1, dt(2027, 5, 1)), _adj(3, 1, dt(2027, 6, 30, 23, 59)),
            _adj(4, 2, dt(2027, 4, 5)), _adj(5, 2, dt(2027, 4, 6)), _adj(6, 2, dt(2027, 4, 7)),
            _adj(7, 2, dt(2027, 7, 1))]},
        {"supply": [supply(1), supply(2), supply(3)], "inventory_movement": [
            *[_adj(i, 1, dt(2027, 5, i)) for i in range(1, 6)], _adj(6, 2, dt(2027, 5, 10)),
            _adj(7, 2, dt(2027, 5, 11)), *[_adj(8 + i, 3, dt(2027, 5, 12 + i), "Purchase") for i in range(3)]]},
    ],
}

CASES = []
for _c in _base.CASES:
    _n = dict(_c)
    _n["fixtures"] = list(_c["fixtures"]) + EXTRA.get(_c["id"], [])
    _n["fixtures_fase5_añadidos"] = len(EXTRA.get(_c["id"], []))
    CASES.append(_n)
