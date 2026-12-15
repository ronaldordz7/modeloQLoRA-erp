#!/usr/bin/env python3
"""Ampliación semántica EXPLORATORIA v2.1 (NO_CERTIFICADA): TRAIN v2.0x (635) + hasta 180 ejemplos nuevos.

  ./venvQLoRA/bin/python src/data/struct_v21_exploratory.py --step generate
  XIYAN_LOCAL_PG_DSN=... ./venvQLoRA/bin/python src/data/struct_v21_exploratory.py --step validate
  ./venvQLoRA/bin/python src/data/struct_v21_exploratory.py --step build

Reutiliza struct_v20_exploratory: catálogos de métricas/rutas/evidencias, step_validate (validate_sql, plantilla de
entrenamiento + M-Schema, audit_case = CORRECTO, sin pistas SQL, firmas leakage_audit_v20, equivalencia en PostgreSQL
local: objetivo ≡ alternativa y objetivo ≢ incorrecta, duplicados y tope de 2 por esqueleto). Solo añade las seis
familias y amplía las exclusiones: además del DEV y la validación histórica, se rechaza cualquier coincidencia con el
conjunto de evaluación v2.1 (solo sus FIRMAS HASH; sus Gold y escenarios no se leen) y con los 235 de v2.0x.
No se completan cantidades: lo que no pasa se rechaza. Fuentes: catálogos y esquema unido del TRAIN; nada del DEV.
"""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import random
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from data import struct_v20_exploratory as sv  # noqa: E402

OUT = ROOT / "data/candidates/v2.1_struct_exploratory"
TARGETS = {"JERARQUIA_PADRE": 40, "CTE_DOS_RUTAS": 40, "TEMPORAL_DERIVADA": 30, "EXISTS_METRICA": 30,
           "CTE_ESCALAR_COALESCE": 20, "PROYECCION_ORDENADA": 20}
TAG = "NO_CERTIFICADA"
V17 = ROOT / "data/processed/v1.7_json_v1.0_balanced/train_xiyansql.jsonl"
V20X_DIR = ROOT / "data/candidates/v2.0_struct_exploratory"
V20X = V20X_DIR / "train_v17_400_mas_235.jsonl"
EVAL_DIR = ROOT / "data/candidates/v2.1_eval_extra"

M, ALIAS, PERIODS = sv.M, sv.ALIAS, sv.PERIODS
PATH = {**sv.PATH,
        ("supplier", "journal_entry"): ["JOIN purchase_invoice AS pi ON pi.id = je.purchase_invoice_id",
                                        "JOIN supplier AS sup ON sup.id = pi.supplier_id"],
        ("customer", "journal_entry"): ["JOIN sales_invoice AS si ON si.id = je.sales_invoice_id",
                                        "JOIN customer AS c ON c.id = si.customer_id"]}
LINK_EV = {**sv.LINK_EV,
           ("supplier", "journal_entry"): "An accounting entry belongs to the supplier of the invoice it records "
                                          "through journal_entry.purchase_invoice_id and purchase_invoice.supplier_id.",
           ("customer", "journal_entry"): "An accounting entry belongs to the customer of the invoice it records "
                                          "through journal_entry.sales_invoice_id and sales_invoice.customer_id."}
WEEKS = [("2025-01-06", "2025-01-13"), ("2025-03-03", "2025-03-10"), ("2025-05-12", "2025-05-19"),
         ("2025-07-07", "2025-07-14"), ("2025-09-15", "2025-09-22"), ("2025-11-03", "2025-11-10"),
         ("2026-01-12", "2026-01-19"), ("2026-02-02", "2026-02-09"), ("2026-04-06", "2026-04-13"),
         ("2026-06-01", "2026-06-08"), ("2026-08-10", "2026-08-17"), ("2026-10-05", "2026-10-12")]


def out_sentence(sql: str) -> str:
    import sqlglot
    cols = [e.alias_or_name for e in sqlglot.parse_one(sql, read="postgres").expressions]
    return "Output columns, in this order: " + ", ".join(cols) + "."


# =========================================================================== 1. jerarquías padre-hija
def gen_parent(rng):
    out = []
    PJ = "JOIN accounting_account AS parent ON parent.id = child.parent_id"
    cid = ["child.id AS child_account_id", "child.code AS child_code", "child.name AS child_name"]
    pid = ["parent.id AS parent_account_id", "parent.code AS parent_code", "parent.name AS parent_name"]
    cg, pg = ["child.id", "child.code", "child.name"], ["parent.id", "parent.code", "parent.name"]
    mets = [["total_debit"], ["total_credit"], ["journal_entry_count"], ["total_debit", "total_credit"],
            ["total_credit", "total_debit"], ["total_debit", "journal_entry_count"],
            ["journal_entry_count", "total_debit"], ["total_credit", "journal_entry_count"],
            ["journal_entry_count", "total_credit"], ["total_debit", "total_credit", "journal_entry_count"],
            ["journal_entry_count", "total_credit", "total_debit"]]
    for dims in (["parent_account"], ["child_account", "parent_account"]):
        for metrics in mets:
            for flt in (None, "debit", "credit", "account_code"):
                p = PERIODS[rng.randrange(len(PERIODS))]
                proj = (cid if "child_account" in dims else []) + pid
                grp = (cg if "child_account" in dims else []) + pg
                ev = ["Each account may point to a parent account through accounting_account.parent_id."]
                filters, preds = [], []
                if flt == "account_code":
                    v = str(rng.choice([10, 12, 40, 42, 60, 62, 70, 75]))
                    filters = [{"field": "account_code", "operator": "eq", "value": v}]
                    preds.append(f"parent.code = '{v}'")
                    ev.append("The requested account code identifies the parent account through accounting_account.code.")
                elif flt in ("debit", "credit"):
                    v = rng.choice([25, 50, 80, 120, 150])
                    filters = [{"field": flt, "operator": "gt", "value": v}]
                    preds.append(f"jed.{flt} > {v}")
                    ev.append(f"Only accounting lines whose journal_entry_detail.{flt} exceeds the requested value count.")
                mexp = [f"{M[m][1]} AS {m}" for m in metrics]
                where = [sv.period_pred("journal_entry_date", p)] + preds
                frm = ("FROM journal_entry_detail AS jed JOIN journal_entry AS je ON je.id = jed.entry_id JOIN "
                       f"accounting_account AS child ON child.id = jed.account_id {PJ}")
                sql = f"SELECT {', '.join(proj + mexp)} {frm} WHERE {' AND '.join(where)} GROUP BY {', '.join(grp)};"
                line_where = ' AND '.join(w for w in where if not w.startswith('parent.'))
                lines = (f"SELECT jed.account_id, jed.entry_id, jed.debit, jed.credit FROM journal_entry_detail AS jed "
                         f"JOIN journal_entry AS je ON je.id = jed.entry_id WHERE {line_where}")
                malt = [M[m][1].replace("jed.", "l.").replace("je.id", "l.entry_id") + f" AS {m}" for m in metrics]
                ppred = [w for w in where if w.startswith("parent.")]
                alt = (f"SELECT {', '.join(proj + malt)} FROM ({lines}) AS l JOIN accounting_account AS child ON "
                       f"child.id = l.account_id {PJ}" + (f" WHERE {' AND '.join(ppred)}" if ppred else "")
                       + f" GROUP BY {', '.join(grp)};")
                if "child_account" in dims:
                    wrong = sql.replace(f" {PJ}", " LEFT JOIN accounting_account AS parent ON parent.id = child.parent_id")
                else:
                    wproj = [x.replace("parent.", "child.") for x in pid]
                    wgrp = [x.replace("parent.", "child.") for x in pg]
                    wrong = (f"SELECT {', '.join(wproj + mexp)} FROM journal_entry_detail AS jed JOIN journal_entry AS "
                             f"je ON je.id = jed.entry_id JOIN accounting_account AS child ON child.id = jed.account_id "
                             f"WHERE {' AND '.join(w.replace('parent.', 'child.') for w in where)} GROUP BY "
                             f"{', '.join(wgrp)};")
                ev += [M[m][3] for m in metrics]
                ev.append("Activity of an account is reported under its parent account; accounts without a parent "
                          "are left out.")
                out.append({"categoria": "JERARQUIA_PADRE",
                            "request": sv.req("aggregate", "accounting_account_hierarchy", metrics, dims, dims, [],
                                              filters, sv.tobj("journal_entry_date", p), domain="accounting"),
                            "evidence": " ".join(ev), "sql": sql, "alt": alt, "wrong": wrong})
    return out


# =========================================================================== 2. CTE con dos rutas de JOIN
SOURCES = {"supplier": {"purchase_invoice": ["purchase_invoice_count", "purchase_invoiced_total"],
                        "purchase_payment": ["purchase_payment_count", "purchase_payments_total"],
                        "journal_entry": ["journal_entry_count"]},
           "customer": {"sales_invoice": ["sales_invoice_count", "invoiced_sales_total"],
                        "sales_payment": ["sales_payment_count", "sales_payments_total"],
                        "journal_entry": ["journal_entry_count"]},
           "payment_type": {"sales_payment": ["sales_payment_count", "sales_payments_total"],
                            "purchase_payment": ["purchase_payment_count", "purchase_payments_total"]}}


def two_route_case(ent, metrics, p):
    a, key = ALIAS[ent], f"{ent}_key"
    ctes = []
    for i, m in enumerate(metrics):
        fact, e, concept, _ = M[m]
        fact = "journal_entry" if m == "journal_entry_count" else fact
        concept = concept or "journal_entry_date"
        path = PATH[(ent, fact)]
        keycol = path[-1].split(" = ")[1]
        body = (f"SELECT {keycol} AS {key}, {e} AS {m} FROM {fact} AS {ALIAS[fact]} {' '.join(path[:-1])} WHERE "
                f"{sv.period_pred(concept, p)} GROUP BY {keycol}").replace("  ", " ")
        ctes.append((f"src_{i + 1}", body))
    idp, _ = sv.ident(ent)
    coal = [f"COALESCE(src_{i + 1}.{m}, 0) AS {m}" for i, m in enumerate(metrics)]
    sql = (f"WITH {', '.join(f'{n} AS ({b})' for n, b in ctes)}, both_src AS (SELECT COALESCE(src_1.{key}, "
           f"src_2.{key}) AS {key}, {', '.join(coal)} FROM src_1 FULL JOIN src_2 ON src_2.{key} = src_1.{key}) "
           f"SELECT {', '.join(idp)}, {', '.join('both_src.' + m for m in metrics)} FROM both_src JOIN {ent} AS {a} "
           f"ON {a}.id = both_src.{key};")
    alt = (f"WITH {', '.join(f'{n} AS ({b})' for n, b in ctes)} SELECT {', '.join(idp)}, {', '.join(coal)} FROM "
           f"{ent} AS {a} LEFT JOIN src_1 ON src_1.{key} = {a}.id LEFT JOIN src_2 ON src_2.{key} = {a}.id WHERE "
           f"src_1.{key} IS NOT NULL OR src_2.{key} IS NOT NULL;")
    wrong = alt.split(" WHERE src_1.")[0] + ";"
    facts = ["journal_entry" if m == "journal_entry_count" else M[m][0] for m in metrics]
    ev = [M[m][3] for m in metrics] + [e for e in dict.fromkeys(LINK_EV.get((ent, f), "") for f in facts) if e]
    ev.append(f"Each amount is filtered by its own date column within the period, and a {ent.replace('_', ' ')} "
              f"with activity in only one source returns 0 for the other.")
    return sql, alt, wrong, " ".join(ev)


def gen_two_routes(rng):
    out = []
    for ent, srcs in SOURCES.items():
        for f1, f2 in itertools.combinations(srcs, 2):
            for m1, m2 in itertools.product(srcs[f1], srcs[f2]):
                for metrics in ([m1, m2], [m2, m1]):
                    for _ in range(2):
                        p = PERIODS[rng.randrange(len(PERIODS))]
                        sql, alt, wrong, ev = two_route_case(ent, metrics, p)
                        out.append({"categoria": "CTE_DOS_RUTAS",
                                    "request": sv.req("aggregate", f"{ent}_activity_two_sources", metrics, [ent], [ent],
                                                      [], [], sv.tobj("date", p), domain="cross_domain"),
                                    "evidence": ev, "sql": sql, "alt": alt, "wrong": wrong})
    return out


# =========================================================================== 3. dimensiones temporales derivadas
def gen_temporal(rng):
    out = []
    lit = sv.lit
    for metrics in (["sales_payment_count"], ["sales_payments_total"], ["sales_payment_count", "sales_payments_total"],
                    ["sales_payments_total", "sales_payment_count"]):
        for with_pt in (False, True):
            for p in rng.sample(WEEKS, 3):
                day = "CAST(sp.paid_at AS DATE)"
                mexp = [f"{M[m][1]} AS {m}" for m in metrics]
                proj = [f"{day} AS payment_day"] + (["pt.id AS payment_type_id", "pt.name"] if with_pt else [])
                grp = [day] + (["pt.id", "pt.name"] if with_pt else [])
                join = " JOIN payment_type AS pt ON pt.id = sp.payment_type_id" if with_pt else ""
                where = sv.period_pred("sales_payment_date", p)
                order = "" if with_pt else " ORDER BY payment_day ASC"
                sql = (f"SELECT {', '.join(proj + mexp)} FROM sales_payment AS sp{join} WHERE {where} GROUP BY "
                       f"{', '.join(grp)}{order};")
                alt = sql.replace(day, "sp.paid_at::date")
                wrong = sql.replace(f"sp.paid_at < {lit('sales_payment_date', p[1])}",
                                    f"sp.paid_at <= {lit('sales_payment_date', p[1])}")
                ev = [M[m][3] for m in metrics]
                ev.append("The calendar day of a payment is the date part of sales_payment.paid_at; days without "
                          "payments are not listed.")
                if with_pt:
                    ev.append(LINK_EV[("payment_type", "sales_payment")])
                dims = ["payment_day"] + (["payment_type"] if with_pt else [])
                t = sv.tobj("sales_payment_date", p)
                t["grain"] = "day"
                out.append({"categoria": "TEMPORAL_DERIVADA",
                            "request": sv.req("aggregate" if with_pt else "timeseries", "sales_payment", metrics, dims,
                                              dims, [], [], t,
                                              order_by=[] if with_pt else [{"direction": "asc",
                                                                            "field": "payment_day"}],
                                              domain="sales"),
                            "evidence": " ".join(ev), "sql": sql, "alt": alt, "wrong": wrong})
    for metrics in (["journal_entry_count"], ["total_debit"], ["total_credit"], ["total_debit", "total_credit"],
                    ["total_credit", "total_debit"], ["journal_entry_count", "total_debit"],
                    ["total_debit", "journal_entry_count"], ["journal_entry_count", "total_credit"],
                    ["total_credit", "journal_entry_count"]):
        for p in rng.sample(WEEKS, 3):
            where = sv.period_pred("journal_entry_date", p)
            lines_only = metrics == ["journal_entry_count"]
            frm = ("FROM journal_entry AS je" if lines_only else
                   "FROM journal_entry_detail AS jed JOIN journal_entry AS je ON je.id = jed.entry_id")
            mexp = [f"{M[m][1]} AS {m}" for m in metrics]
            sql = (f"SELECT je.entry_date AS journal_entry_date, {', '.join(mexp)} {frm} WHERE {where} GROUP BY "
                   f"je.entry_date ORDER BY journal_entry_date ASC;")
            if lines_only:
                alt = (f"SELECT x.entry_date AS journal_entry_date, COUNT(DISTINCT x.id) AS journal_entry_count FROM "
                       f"(SELECT je.id, je.entry_date FROM journal_entry AS je WHERE {where}) AS x GROUP BY x.entry_date "
                       f"ORDER BY journal_entry_date ASC;")
            else:
                malt = [M[m][1].replace("jed.", "x.").replace("je.id", "x.entry_id") + f" AS {m}" for m in metrics]
                alt = (f"SELECT x.entry_date AS journal_entry_date, {', '.join(malt)} FROM (SELECT jed.entry_id, "
                       f"jed.debit, jed.credit, je.entry_date FROM journal_entry_detail AS jed JOIN journal_entry AS je "
                       f"ON je.id = jed.entry_id WHERE {where}) AS x GROUP BY x.entry_date ORDER BY journal_entry_date "
                       f"ASC;")
            wrong = sql.replace(f"je.entry_date < {lit('journal_entry_date', p[1])}",
                                f"je.entry_date <= {lit('journal_entry_date', p[1])}")
            ev = [M[m][3] for m in metrics] + ["The accounting date of an entry is journal_entry.entry_date; dates "
                                               "without entries are not listed."]
            t = sv.tobj("journal_entry_date", p)
            t["grain"] = "day"
            out.append({"categoria": "TEMPORAL_DERIVADA",
                        "request": sv.req("timeseries", "journal_entry", metrics, ["journal_entry_date"],
                                          ["journal_entry_date"], [], [], t,
                                          order_by=[{"direction": "asc", "field": "journal_entry_date"}],
                                          domain="accounting"),
                        "evidence": " ".join(ev), "sql": sql, "alt": alt, "wrong": wrong})
    return out


# =========================================================================== 4. EXISTS / NOT EXISTS con métricas
# (alias, fk de journal_entry, contraparte, métricas, concepto, dominio, factura pagada).
# La condición se define en el catálogo sobre la FACTURA (contextos purchase_invoice / purchase_invoice_accounting…):
# el sujeto es la factura y el EXISTS se aplica a su id; la métrica se mide sobre los pagos de esas facturas.
PAY = {"purchase_payment": ("pp", "purchase_invoice_id", "supplier", "purchase_payment_count",
                            "purchase_payments_total", "purchase_payment_date", "purchases", "purchase_invoice"),
       "sales_payment": ("sp", "sales_invoice_id", "customer", "sales_payment_count", "sales_payments_total",
                         "sales_payment_date", "sales", "sales_invoice")}


def gen_exists_metric(rng):
    out = []
    for fact, (fa, fk, party, cnt, tot, concept, dom, inv_t) in PAY.items():
        ia = ALIAS[inv_t]
        for cond in ("has_accounting_entry", "no_accounting_entry"):
            neg = cond.startswith("no_")
            subject = f"{inv_t}_accounting" if neg else inv_t
            for dims in ([party], ["payment_type"], []):
                for metrics in ([tot], [cnt], [cnt, tot], [tot, cnt]):
                    p = PERIODS[rng.randrange(len(PERIODS))]
                    scalar = not dims
                    proj, grp = [], []
                    joins = [PATH[(inv_t, fact)][0]]  # JOIN de la factura pagada
                    for d in dims:
                        for j in PATH[(d, fact)]:
                            if j not in joins:
                                joins.append(j)
                        pc, gc = sv.ident(d)
                        proj += pc
                        grp += gc
                    mexp = [(f"COALESCE({M[m][1]}, 0)" if scalar and M[m][1].startswith("SUM") else M[m][1]) + f" AS {m}"
                            for m in metrics]
                    sub = f"SELECT 1 FROM journal_entry AS je WHERE je.{fk} = {ia}.id"
                    good = f"{'NOT ' if neg else ''}EXISTS ({sub})"
                    alt_in = (f"{ia}.id {'NOT ' if neg else ''}IN (SELECT je.{fk} FROM journal_entry AS je WHERE "
                              f"je.{fk} IS NOT NULL)")
                    bad = f"{'' if neg else 'NOT '}EXISTS ({sub})"
                    tail = f" GROUP BY {', '.join(grp)}" if grp else ""
                    base = (f"SELECT {', '.join(proj + mexp)} FROM {fact} AS {fa} {' '.join(joins)} WHERE "
                            f"{sv.period_pred(concept, p)}").replace("  ", " ")
                    sql, alt, wrong = (f"{base} AND {x}{tail};" for x in (good, alt_in, bad))
                    inv = "purchase invoice" if fact == "purchase_payment" else "sales invoice"
                    ev = [M[m][3] for m in metrics]
                    if dims:
                        ev.append(LINK_EV[(dims[0], fact)])
                    ev.append(f"The {inv} paid is {fact}.{fk}. A payment counts only when that {inv} has "
                              f"{'no' if neg else 'at least one'} row of journal_entry carrying its id in "
                              f"journal_entry.{fk}.")
                    if scalar and any(M[m][1].startswith("SUM") for m in metrics):
                        ev.append(sv.ZERO)
                    out.append({"categoria": "EXISTS_METRICA",
                                "request": sv.req("aggregate", subject, metrics, dims, dims, [cond], [],
                                                  sv.tobj(concept, p), domain=dom),
                                "evidence": " ".join(ev), "sql": sql, "alt": alt, "wrong": wrong})
    return out


# =========================================================================== 5. CTE escalares con COALESCE
SCALAR_POOL = ["sales_payments_total", "purchase_payments_total", "invoiced_sales_total", "purchase_invoiced_total",
               "dish_sales_amount", "dish_units_sold", "total_debit", "total_credit", "sales_payment_count",
               "purchase_payment_count", "sales_invoice_count", "purchase_invoice_count", "inventory_movement_count"]


def gen_scalar_coalesce(rng):
    v20_sets = {frozenset(c["request"]["metrics"]) for c in sv.gen_cte_multi(random.Random(0))
                if not c["request"]["dimensions"]}
    out = []
    pairs = [(a, b) for a, b in itertools.combinations(SCALAR_POOL, 2)
             if M[a][0] != M[b][0] and (M[a][1].startswith("SUM") or M[b][1].startswith("SUM"))
             and frozenset((a, b)) not in v20_sets]
    for k, (a, b) in enumerate(pairs):
        metrics = [a, b] if rng.random() < 0.5 else [b, a]
        p = PERIODS[(k * 5 + 3) % len(PERIODS)]
        ctes, alts, cols, ev, wb = [], [], [], [], []
        for i, m in enumerate(metrics):
            fact, e, concept, phrase = M[m]
            ce = f"COALESCE({e}, 0)" if e.startswith("SUM") else e
            body = f"SELECT {ce} AS {m} {' '.join(sv.fact_from(fact))} WHERE {sv.period_pred(concept, p)}"
            ctes.append(f"src_{i + 1} AS ({body})")
            alts.append(f"({body}) AS {m}")
            cols.append(f"src_{i + 1}.{m}")
            ev.append(phrase)
            wb.append(f"(SELECT {ce} {' '.join(sv.fact_from(fact))}" + (f" WHERE {sv.period_pred(concept, p)}"
                                                                        if i != 1 else "") + f") AS {m}")
        sql = (f"WITH {', '.join(ctes)} SELECT {', '.join(cols)} FROM "
               + " CROSS JOIN ".join(f"src_{i + 1}" for i in range(len(metrics))) + ";")
        ev += [sv.ZERO, "Each amount is filtered by its own date column within the period."]
        out.append({"categoria": "CTE_ESCALAR_COALESCE",
                    "request": sv.req("aggregate", "period_overview", metrics, [], [], [], [], sv.tobj("date", p),
                                      domain="cross_domain"),
                    "evidence": " ".join(ev), "sql": sql, "alt": f"SELECT {', '.join(alts)};",
                    "wrong": f"SELECT {', '.join(wb)};"})
    return out


# =========================================================================== 6. proyecciones con métricas ordenadas
PROJ = [("supplier", "purchase_invoice", ["purchase_invoiced_total", "purchase_invoice_count"]),
        ("customer", "sales_invoice", ["invoiced_sales_total", "sales_invoice_count"]),
        ("supplier", "purchase_payment", ["purchase_payments_total", "purchase_payment_count"]),
        ("customer", "sales_payment", ["sales_payments_total", "sales_payment_count"]),
        ("payment_type", "sales_payment", ["sales_payments_total", "sales_payment_count"]),
        ("dish", "order_item", ["dish_sales_amount", "dish_units_sold", "item_line_count"]),
        ("accounting_account", "journal_entry_detail", ["total_debit", "total_credit", "journal_entry_count"]),
        ("dish", "order_item", ["dish_units_sold", "average_historical_unit_price"])]


def gen_projection(rng):
    out = []
    for ent, fact, base in PROJ:
        for metrics in itertools.permutations(base):
            metrics = list(metrics)
            p = PERIODS[rng.randrange(len(PERIODS))]
            sql, evid, r, proj, grp, joins, mexp, where = sv.grouped([ent], fact, metrics, M[metrics[0]][2], p,
                                                                     intent="aggregate")
            rot = mexp[1:] + mexp[:1]
            wexp = [e.rsplit(" AS ", 1)[0] + " AS " + m.rsplit(" AS ", 1)[1] for e, m in zip(rot, mexp)]
            wrong = sql.replace(", ".join(proj + mexp), ", ".join(proj + wexp), 1)
            alt = f"SELECT q.* FROM ({sql.rstrip(';')}) AS q;"
            out.append({"categoria": "PROYECCION_ORDENADA", "request": r,
                        "evidence": evid + " " + out_sentence(sql), "sql": sql, "alt": alt, "wrong": wrong})
    return out


GENERATORS = (gen_parent, gen_two_routes, gen_temporal, gen_exists_metric, gen_scalar_coalesce, gen_projection)


# =========================================================================== pasos
def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def step_generate():
    from collections import Counter
    rng = random.Random(20261109)
    cands = []
    for g in GENERATORS:
        cands += g(rng)
    counts = Counter()
    for c in cands:
        counts[c["categoria"]] += 1
        c["id"] = f"LB-XS21-{c['categoria'].replace('_', '')[:6]}-{counts[c['categoria']]:03d}"
        c["tables"] = sv.tables_of(c["sql"])
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / "candidatos.jsonl"
    with p.open("x", encoding="utf-8") as fh:
        fh.write("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cands))
    print("candidatos por categoría:", dict(counts), "->", p)


def _eval_keys():
    """Firmas hash del conjunto de evaluación v2.1 congelado (verifica su manifiesto). No expone Gold ni escenarios."""
    from data.eval_v21_extra import load_frozen
    from data.leakage_audit_v20 import keys
    return [(r["id"], keys(r["request"], r["sql"])) for r in load_frozen()]


def _v20x_keys():
    from data.audit_contract_sql_consistency import parse_prompt
    from data.leakage_audit_v20 import keys
    rows = [json.loads(l) for l in (V20X_DIR / "aprobados.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    return [(r["id"], keys(parse_prompt(r["messages"][0]["content"])[0], r["messages"][1]["content"])) for r in rows]


def step_validate():
    """sv.step_validate con: salida en OUT, objetivos v2.1 y exclusiones ampliadas (P += evaluación v2.1, H += v2.0x)."""
    import data.leakage_audit_v20 as la
    orig_collect = la.collect
    ek, vk = _eval_keys(), _v20x_keys()

    def collect_v21():
        sets, files = orig_collect()
        sets["P"] = list(sets["P"]) + ek  # P = DEV piloto + evaluación v2.1 (todas las firmas)
        sets["H"] = list(sets["H"]) + vk  # H = TRAIN histórico + 235 de v2.0x
        return sets, files
    sv.OUT, sv.TARGETS = OUT, TARGETS
    la.collect = collect_v21
    try:
        sv.step_validate()
    finally:
        la.collect = orig_collect


def step_build():
    from data.prepare_training_data import load_split, prepare_example
    val = json.loads((OUT / "validacion.json").read_text(encoding="utf-8"))
    if val["entradas_sha256"]["train_v17"] != sha(V17):
        raise SystemExit("El TRAIN v1.7 cambió desde la validación")
    man20 = json.loads((V20X_DIR / "manifest_train.json").read_text(encoding="utf-8"))
    if sha(V20X) != man20["sha256"]:
        raise SystemExit("El TRAIN v2.0x no coincide con su manifiesto")
    approved = [json.loads(l) for l in (OUT / "aprobados.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    new, too_long = [], {}
    for r in approved:  # mismas reglas de tokenización que el entrenamiento: lo que no cabe se rechaza
        try:
            prepare_example({"id": r["id"], "messages": r["messages"]})
            new.append(r)
        except ValueError as e:
            too_long[r["id"]] = str(e)
    base = V20X.read_text(encoding="utf-8")
    base_rows = [json.loads(l) for l in base.splitlines() if l.strip()]
    v17_lines = V17.read_text(encoding="utf-8").splitlines()
    lines = [json.dumps({"id": r["id"], "dialect": base_rows[0]["dialect"],
                         "contract_version": base_rows[0]["contract_version"], "messages": r["messages"]},
                        ensure_ascii=False) for r in new]
    out = OUT / f"train_v20x_635_mas_{len(new)}.jsonl"
    with out.open("x", encoding="utf-8") as fh:
        fh.write(base if base.endswith("\n") else base + "\n")
        fh.write("\n".join(lines) + "\n")
    written = out.read_text(encoding="utf-8").splitlines()
    data = load_split("train", out, "1.0")  # tokenización en CPU con las reglas del entrenamiento
    lens = [len(x["input_ids"]) for x in data]
    lab = [sum(1 for t in x["labels"] if t != -100) for x in data]
    ids = [json.loads(l)["id"] for l in written]
    man = {"fecha_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "certificacion": TAG,
           "archivo": str(out.relative_to(ROOT)), "sha256": sha(out), "registros": len(written),
           "originales": len(v17_lines), "base_v20x": len(base_rows), "nuevos": len(new),
           "originales_intactos_sha256": sha(V17),
           "primeras_400_lineas_identicas": written[:len(v17_lines)] == v17_lines,
           "base_v20x_sha256": sha(V20X), "primeras_635_lineas_identicas": written[:len(base_rows)] == base.splitlines(),
           "ids_unicos": len(ids) == len(set(ids)),
           "aprobados_validacion": len(approved), "rechazados_por_longitud": too_long,
           "por_categoria": {k: sum(1 for r in new if r["categoria"] == k) for k in TARGETS},
           "tokens": {"max": max(lens), "media": round(sum(lens) / len(lens), 1), "max_nuevos": max(lens[len(base_rows):]),
                      "etiquetados_max": max(lab)},
           "evaluacion_v21_manifest_sha256": sha(EVAL_DIR / "manifest.json"),
           "aprobados_sha256": sha(OUT / "aprobados.jsonl"), "validacion_sha256": sha(OUT / "validacion.json")}
    with (OUT / "manifest_train.json").open("x", encoding="utf-8") as fh:
        json.dump(man, fh, ensure_ascii=False, indent=2)
    print(json.dumps(man, ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--step", choices=("generate", "validate", "build"), required=True)
    {"generate": step_generate, "validate": step_validate, "build": step_build}[ap.parse_args().step]()


if __name__ == "__main__":
    main()
