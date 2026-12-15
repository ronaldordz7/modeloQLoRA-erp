#!/usr/bin/env python3
"""Test Suite Accuracy LOCAL adaptada a PostgreSQL (EXPLORATORIA, NO_CERTIFICADA). No es la TS oficial de Spider.

  XIYAN_LOCAL_PG_DSN=... ./venvQLoRA/bin/python src/evaluation/ts_local_v21.py --step build      # sin predicciones
  XIYAN_LOCAL_PG_DSN=... ./venvQLoRA/bin/python src/evaluation/ts_local_v21.py --step evaluate

Principios de Zhong, Yu y Klein (EMNLP 2020), adaptados:
  1. Bases aleatorias (fuzzing) por consulta Gold, generadas solo desde el esquema del caso y las constantes del Gold
     (fechas ±1 día, números, cadenas), con integridad referencial, NULL en columnas anulables, filas repetidas por
     clave padre (duplicación) y tablas vacías (ausencia de registros).
  2. Consultas vecinas = mutantes del Gold de typed_mutants (BORDE de fechas/filtros, PREDICADO, JOIN, NULL, EXISTS,
     AGREGADO, ORDEN, LIMIT), el generador del propio evaluador; no dependen de ninguna predicción.
  3. Destilación voraz: escenarios originales + las bases que distinguen más mutantes aún no distinguidos, hasta
     cubrirlos (máx. MAX_SELECTED), + EXTRA_NONEMPTY bases con resultado Gold no vacío.
  4. Se descartan bases donde el Gold falla (se informan) o cuyo resultado depende del orden físico de las filas
     (ORDER BY con empates o LIMIT ambiguo: se recarga en orden inverso y se compara).
  5. build congela la suite (SHA-256) SIN leer predicciones; evaluate verifica el hash y después ejecuta las
     predicciones guardadas. TS=1 solo si la predicción coincide con el Gold en TODOS los escenarios (misma comparación
     que EX: compare_results del evaluador).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import sqlglot  # noqa: E402
from sqlglot import exp  # noqa: E402

from evaluation import evaluate_dev_v2 as ev  # noqa: E402

TAG = "NO_CERTIFICADA"
OUT = ROOT / "outputs/exploratory_v20/oe2_ts_ves/ts"
N_RANDOM, MAX_SELECTED, EXTRA_NONEMPTY, SEED = 60, 10, 2, "ts_local_v21"
SETS = {"DEV20": (ROOT / "data/candidates/dev_v2_pilot/pilot_20.jsonl",
                  ROOT / "data/candidates/dev_v2_pilot/pilot_20_fixtures.json"),
        "EVAL30": (ROOT / "data/candidates/v2.1_eval_extra/eval_30.jsonl",
                   ROOT / "data/candidates/v2.1_eval_extra/eval_30_fixtures.json")}
PRED = {"DEV20": "outputs/exploratory_v20/predictions/dev_v2_exploratorio_{m}.jsonl",
        "EVAL30": "outputs/exploratory_v20/eval_v21_extra/predictions/dev_v2_exploratorio_eval30_{m}.jsonl"}
MODELS = ("base", "v17", "struct", "v21")
DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2}:\d{2}))?$")


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


# =========================================================================== generación de bases aleatorias

def gold_pools(sql: str) -> dict:
    ast = sqlglot.parse_one(sql, read="postgres")
    dates, nums, strs = set(), set(), set()
    for lit in ast.find_all(exp.Literal):
        v = str(lit.this)
        m = DATE_RE.match(v) if lit.is_string else None
        if m:
            d = date.fromisoformat(m.group(1))
            dates |= {d, d - timedelta(days=1), d + timedelta(days=1)}
        elif lit.is_string:
            strs.add(v)
        else:
            try:
                n = Decimal(v)
                nums |= {n, n + 1, n - 1, n + Decimal("0.01")} if n == n.to_integral() else {n, n + Decimal("0.01")}
            except Exception:  # noqa: BLE001
                pass
    if not dates:
        dates = {date(2028, 1, 1) + timedelta(days=30 * i) for i in range(12)}
    return {"dates": sorted(dates), "nums": sorted(nums), "strs": sorted(strs)}


def _value(col, rng, pools, max_abs):
    k = col.kind
    if k == "boolean":
        return rng.random() < 0.7
    if k in ("date", "timestamp"):
        if rng.random() < 0.7:
            d = rng.choice(pools["dates"])
        else:
            lo, hi = pools["dates"][0] - timedelta(days=40), pools["dates"][-1] + timedelta(days=40)
            d = lo + timedelta(days=rng.randrange((hi - lo).days + 1))
        if k == "date":
            return d.isoformat()
        return f"{d.isoformat()} {rng.choice(['00:00:00', '09:15:00', '12:30:00', '23:59:59'])}"
    if k == "int":
        cands = [int(n) for n in pools["nums"] if n == n.to_integral() and abs(n) < 10_000] + [0, 1, 2, 3, 5, 10]
        return rng.choice(cands)
    if k == "num":
        cands = [n for n in pools["nums"] if abs(n) < max_abs] + [Decimal(x) for x in ("0", "10.00", "25.50", "40.00",
                                                                                      "100.00", "150.75")]
        return str(rng.choice(cands))
    m = col.max_len or 20
    cands = [s for s in pools["strs"] if len(s) <= m] + ["A", "B", "x1"]
    return rng.choice(cands)[:m]


def gen_db(tables, fks, needed: set, pools: dict, rng: random.Random) -> dict:
    from evaluation.pg_equivalence.schema import topo_order
    fk_of = {(t, c): (rt, rc) for (t, c, rt, rc) in fks}
    data = {t: [] for t in tables}
    for t in topo_order(tables, fks):
        if t not in needed:
            continue
        n = rng.choice([0, 1, 2, 3, 3, 4, 5, 6, 8])
        cols = tables[t].columns
        for i in range(1, n + 1):
            row = {}
            for c in cols.values():
                if c.pk:
                    row[c.name] = i
                    continue
                if (t, c.name) in fk_of:
                    rt, rc = fk_of[(t, c.name)]
                    parents = [r[rc] for r in data[rt]] if rt != t else [r["id"] for r in data[t]]
                    if c.nullable and (not parents or rng.random() < 0.2):
                        row[c.name] = None
                    elif not parents:
                        row = None
                        break
                    else:  # sesgo hacia el primer padre: varias filas hijas por padre (duplicación)
                        row[c.name] = parents[0] if rng.random() < 0.4 else rng.choice(parents)
                    continue
                if c.nullable and rng.random() < 0.15:
                    row[c.name] = None
                    continue
                m = re.match(r"numeric\((\d+),(\d+)\)", c.pg_type)
                max_abs = Decimal(10) ** (int(m.group(1)) - int(m.group(2))) if m else Decimal(10 ** 6)
                row[c.name] = _value(c, rng, pools, max_abs)
            if row is not None:
                data[t].append(row)
    return data


def needed_tables(gold: str, tables, fks) -> set:
    from data.struct_v20_exploratory import tables_of
    need = {t for t in tables_of(gold) if t in tables}
    changed = True
    while changed:
        changed = False
        for (t, c, rt, _) in fks:
            if t in need and rt not in need and not tables[t].columns[c].nullable:
                need.add(rt)
                changed = True
    return need


# =========================================================================== build (sin predicciones)

def _case_schema(case: dict, full):
    from evaluation.pg_equivalence.schema import parse_mschema
    tables, fks = parse_mschema(case["db_schema"])
    used = {t for fx in case["fixtures"] for t in fx["fixture"]}
    return (tables, fks) if used <= set(tables) else full


def _q(ex, sql):
    import psycopg
    try:
        return ex.query(sql), None
    except (psycopg.Error, RuntimeError) as e:
        return None, getattr(e, "sqlstate", None) or str(e)[:80]


def _order_sensitive(sql: str) -> bool:
    ast = sqlglot.parse_one(sql, read="postgres")
    return any(s.args.get("order") or s.args.get("limit") for s in ast.find_all(exp.Select))


def build_case(ex, case: dict, full) -> tuple[dict, list[dict]]:
    from data.validate_benchmark_dev_v2_s56 import typed_mutants
    tables, fks = _case_schema(case, full)
    gold, ordered = case["sql"], case["ordered"]
    mutants = [m for m in typed_mutants(gold, case["db_schema"]) if not m.get("equivalente_probado")]
    ex.setup(tables, fks)
    sens = _order_sensitive(gold)

    def probe(data):
        ex.load(ev._fixture_data(tables, fks, data))
        g, err = _q(ex, gold)
        if err:
            return {"invalida": err}
        kills = set()
        for i, m in enumerate(mutants):
            r, e = _q(ex, m["sql"])
            if e or not ev.compare_results(g, r, ordered)["ex"]:
                kills.add(i)
        amb = False
        if sens:
            from evaluation.pg_equivalence.assertions import load
            load(ex.conn, ex.schema, ex.tables, ex.fks, ev._fixture_data(tables, fks, data), reverse=True)
            g2, e2 = _q(ex, gold)
            amb = bool(e2) or not ev.compare_results(g, g2, ordered)["ex"]
        return {"kills": kills, "filas_gold": len(g[1]), "ambigua": amb}

    suite, killed = [], set()
    for k, fx in enumerate(case["fixtures"]):
        pr = probe(fx["fixture"])
        suite.append({"origen": "original", "indice": k, "datos": fx["fixture"],
                      "filas_gold": pr.get("filas_gold"), "invalida": pr.get("invalida")})
        killed |= pr.get("kills", set())
    by_original = len(killed)
    pools = gold_pools(gold)
    need = needed_tables(gold, tables, fks)
    cands, invalid, ambiguous = [], 0, 0
    for k in range(N_RANDOM):
        data = gen_db(tables, fks, need, pools, random.Random(f"{SEED}:{case['id']}:{k}"))
        pr = probe(data)
        if "invalida" in pr:
            invalid += 1
            continue
        if pr["ambigua"]:
            ambiguous += 1
            continue
        cands.append((k, data, pr))
    chosen = []
    while len(chosen) < MAX_SELECTED:
        best = max(cands, key=lambda c: (len(c[2]["kills"] - killed), c[2]["filas_gold"] > 0, -c[0]), default=None)
        if best is None or not best[2]["kills"] - killed:
            break
        chosen.append(best)
        killed |= best[2]["kills"]
        cands.remove(best)
    extra = [c for c in cands if c[2]["filas_gold"] > 0][:EXTRA_NONEMPTY]
    for k, data, pr in chosen + extra:
        suite.append({"origen": "sintetico", "semilla": f"{SEED}:{case['id']}:{k}", "datos": data,
                      "filas_gold": pr["filas_gold"], "invalida": None,
                      "motivo": "distingue mutantes" if (k, data, pr) in chosen else "Gold no vacío"})
    not_killed = [mutants[i]["categoria"] for i in range(len(mutants)) if i not in killed]
    valid = [s for s in suite if not s["invalida"]]
    info = {"mutantes": len(mutants), "mutantes_por_categoria": _count(m["categoria"] for m in mutants),
            "distinguidos_originales": by_original, "distinguidos_suite": len(killed), "no_distinguidos": not_killed,
            "bases_aleatorias": N_RANDOM, "bases_invalidas_gold_falla": invalid, "bases_orden_ambiguo": ambiguous,
            "escenarios_originales": len(case["fixtures"]),
            "escenarios_originales_invalidos": sum(1 for s in suite if s["origen"] == "original" and s["invalida"]),
            "escenarios_sinteticos": len(suite) - len(case["fixtures"]), "escenarios_validos": len(valid),
            "escenarios_gold_no_vacio": sum(1 for s in valid if s["filas_gold"]),
            "discriminacion_insuficiente": bool(not_killed) or not any(s["filas_gold"] for s in valid)}
    return info, suite


def _count(xs):
    out = {}
    for x in xs:
        out[x] = out.get(x, 0) + 1
    return out


def load_cases(key):
    recs, fx = SETS[key]
    return ev.load_exploratory_benchmark(recs, fx)


def step_build(dsn: str):
    from benchmarks.dev_v2_pilot.run_pilot import union_schema
    from evaluation.pg_equivalence.runner import assert_local_dsn
    assert_local_dsn(dsn)
    if (OUT / "manifest.json").exists():
        raise SystemExit("La suite ya está congelada; no se sobrescribe")
    OUT.mkdir(parents=True, exist_ok=True)
    full = union_schema()
    files = {}
    for key in SETS:
        suites, info = {}, {}
        with ev.IsolatedExecutor(dsn) as ex:
            for c in load_cases(key):
                info[c["id"]], suites[c["id"]] = build_case(ex, c, full)
                print(key, c["id"], {k: info[c["id"]][k] for k in ("mutantes", "distinguidos_suite",
                                                                     "escenarios_validos", "escenarios_gold_no_vacio")})
        p = OUT / f"suite_{key}.json"
        with p.open("x", encoding="utf-8") as fh:
            json.dump({"certificacion": TAG, "conjunto": key, "suites": suites, "cobertura": info}, fh,
                      ensure_ascii=False, default=str)
        files[p.name] = sha(p)
    man = {"metrica": "TS local adaptada a PostgreSQL (no es la TS oficial de Spider)", "certificacion": TAG,
           "fecha_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "parametros": {"bases_aleatorias_por_caso": N_RANDOM, "max_sinteticas_seleccionadas": MAX_SELECTED,
                          "extra_gold_no_vacio": EXTRA_NONEMPTY, "semilla": SEED},
           "predicciones_leidas_al_construir": False, "archivos": files, "generador_sha256": sha(Path(__file__)),
           "registros": {k: sha(v[0]) for k, v in SETS.items()}, "fixtures": {k: sha(v[1]) for k, v in SETS.items()}}
    with (OUT / "manifest.json").open("x", encoding="utf-8") as fh:
        json.dump(man, fh, ensure_ascii=False, indent=2)
    print(json.dumps(man, ensure_ascii=False, indent=1))


# =========================================================================== evaluate (predicciones guardadas)

def load_predictions(key: str, m: str) -> tuple[dict, str]:
    p = ROOT / PRED[key].format(m=m)
    meta = json.loads(p.with_name(p.name.removesuffix(".jsonl") + ".meta.json").read_text(encoding="utf-8"))
    if meta.get("predicciones_sha256") != sha(p) or meta.get("certificacion") != TAG:
        raise SystemExit(f"{p.name}: predicciones no íntegras o no exploratorias")
    if any(k in meta for k in ("planificacion", "correccion", "variante_prompt")):
        raise SystemExit(f"{p.name}: predicciones con post-proceso")
    return {json.loads(l)["id"]: json.loads(l)["sql"] for l in p.read_text(encoding="utf-8").splitlines() if l.strip()}, sha(p)


def step_evaluate(dsn: str):
    from benchmarks.dev_v2_pilot.run_pilot import union_schema
    from evaluation.pg_equivalence.runner import assert_local_dsn
    assert_local_dsn(dsn)
    man = json.loads((OUT / "manifest.json").read_text(encoding="utf-8"))
    for name, h in man["archivos"].items():
        if sha(OUT / name) != h:
            raise SystemExit(f"{name} no coincide con la suite congelada")
    full = union_schema()
    res = {"metrica": man["metrica"], "certificacion": TAG, "manifest_sha256": sha(OUT / "manifest.json"),
           "conjuntos": {}}
    for key in SETS:
        suite = json.loads((OUT / f"suite_{key}.json").read_text(encoding="utf-8"))
        preds = {m: load_predictions(key, m) for m in MODELS}
        per = {m: {} for m in MODELS}
        with ev.IsolatedExecutor(dsn) as ex:
            for c in load_cases(key):
                tables, fks = _case_schema(c, full)
                ex.setup(tables, fks)
                valid = [s for s in suite["suites"][c["id"]] if not s["invalida"]]
                ok = {m: ev.validate_sql(preds[m][0].get(c["id"], ""))[1] is None for m in MODELS}
                fail = {m: None if ok[m] else "SQL inválido o bloqueado" for m in MODELS}
                for i, s in enumerate(valid):
                    ex.load(ev._fixture_data(tables, fks, s["datos"]))
                    g, err = _q(ex, c["sql"])
                    if err:  # no debería ocurrir (validado al construir): se informa y el caso no puntúa
                        for m in MODELS:
                            fail[m] = fail[m] or f"escenario {i} inválido al evaluar"
                        continue
                    for m in MODELS:
                        if fail[m]:
                            continue
                        r, e = _q(ex, preds[m][0].get(c["id"], ""))
                        if e:
                            fail[m] = f"error {e} en escenario {i} ({s['origen']})"
                        elif not ev.compare_results(g, r, c["ordered"])["ex"]:
                            fail[m] = f"resultado distinto en escenario {i} ({s['origen']})"
                for m in MODELS:
                    per[m][c["id"]] = {"ts": fail[m] is None and bool(valid), "fallo": fail[m],
                                       "escenarios": len(valid)}
        cov = suite["cobertura"]
        res["conjuntos"][key] = {
            "casos": len(cov),
            "modelos": {m: {"TS": sum(v["ts"] for v in per[m].values()), "n": len(per[m]),
                            "predicciones_sha256": preds[m][1], "por_caso": per[m]} for m in MODELS},
            "cobertura": {"escenarios_totales": sum(v["escenarios_validos"] for v in cov.values()),
                          "escenarios_originales": sum(v["escenarios_originales"] for v in cov.values()),
                          "escenarios_sinteticos": sum(v["escenarios_sinteticos"] for v in cov.values()),
                          "mutantes": sum(v["mutantes"] for v in cov.values()),
                          "mutantes_distinguidos": sum(v["distinguidos_suite"] for v in cov.values()),
                          "bases_invalidas_gold_falla": sum(v["bases_invalidas_gold_falla"] for v in cov.values()),
                          "bases_orden_ambiguo": sum(v["bases_orden_ambiguo"] for v in cov.values()),
                          "escenarios_originales_invalidos": sum(v["escenarios_originales_invalidos"]
                                                                 for v in cov.values()),
                          "casos_discriminacion_insuficiente": sorted(i for i, v in cov.items()
                                                                      if v["discriminacion_insuficiente"]),
                          "no_distinguidos_por_categoria": _count(x for v in cov.values() for x in v["no_distinguidos"])}}
    out = OUT / f"resultados_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    with out.open("x", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=1)
    for key, r in res["conjuntos"].items():
        print(key, {m: f"{v['TS']}/{v['n']}" for m, v in r["modelos"].items()}, r["cobertura"])
    print("->", out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--step", choices=("build", "evaluate"), required=True)
    a = ap.parse_args()
    dsn = os.environ.get("XIYAN_LOCAL_PG_DSN", "")
    {"build": step_build, "evaluate": step_evaluate}[a.step](dsn)


if __name__ == "__main__":
    main()
