"""Pruebas del evaluador dev_v2 con un benchmark SINTÉTICO nuevo (no usa el piloto como benchmark ni la validación
histórica). Las pruebas de ejecución requieren XIYAN_LOCAL_PG_DSN (pgserver local); sin él se omiten."""
import json
import os
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from evaluation import evaluate_dev_v2 as ev  # noqa: E402

SCHEMA = """〖DB_ID〗 sintetico
〖Schema〗
# Table: cliente
[
(id:INTEGER, Primary Key),
(nombre:VARCHAR(40)),
(ciudad:VARCHAR(40), Nullable)
]
# Table: factura
[
(id:INTEGER, Primary Key),
(cliente_id:INTEGER),
(emitida_el:DATE),
(importe:DECIMAL(10,2), Nullable),
(anulada:BOOLEAN)
]
〖Foreign keys〗
factura.cliente_id=cliente.id"""

DATA = {"cliente": [{"id": 1, "nombre": "Ana", "ciudad": "Lima"}, {"id": 2, "nombre": "Luis", "ciudad": None},
                    {"id": 3, "nombre": "Eva", "ciudad": "Cusco"}],
        "factura": [
            {"id": 1, "cliente_id": 1, "emitida_el": "2030-01-01", "importe": "100.50", "anulada": False},  # inicio
            {"id": 2, "cliente_id": 1, "emitida_el": "2030-01-31", "importe": "20.25", "anulada": False},
            {"id": 3, "cliente_id": 2, "emitida_el": "2030-02-01", "importe": "999.00", "anulada": False},  # fin excl.
            {"id": 4, "cliente_id": 2, "emitida_el": "2030-01-15", "importe": None, "anulada": False},  # NULL
            {"id": 5, "cliente_id": 3, "emitida_el": "2030-01-10", "importe": "50.00", "anulada": True},
            {"id": 6, "cliente_id": 3, "emitida_el": "2029-12-31", "importe": "70.00", "anulada": False}]}

PERIODO = "f.emitida_el >= '2030-01-01' AND f.emitida_el < '2030-02-01' AND f.anulada = FALSE"
GOLD_TOTAL = ("SELECT c.id AS cliente_id, c.nombre, SUM(f.importe) AS total FROM cliente c "
              f"JOIN factura f ON f.cliente_id = c.id WHERE {PERIODO} GROUP BY c.id, c.nombre")
GOLD_RANK = ("SELECT c.id AS cliente_id, SUM(f.importe) AS total FROM cliente c JOIN factura f ON f.cliente_id = c.id "
             "WHERE f.anulada = FALSE AND f.importe IS NOT NULL GROUP BY c.id ORDER BY total DESC, c.id")
GOLD_DUP = "SELECT c.nombre FROM factura f JOIN cliente c ON c.id = f.cliente_id WHERE f.anulada = FALSE"
GOLD_VACIO = "SELECT f.id FROM factura f WHERE f.importe > 100000"

REQ = {"comparison": None, "conditions": [], "dimensions": ["cliente"], "domain": "sintetico", "filters": [],
       "group_by": [], "intent": "aggregate", "limit": None, "metrics": ["total"], "order_by": [], "subject": "factura",
       "time": None}
CASES = {"SYN-0001": (GOLD_TOTAL, REQ), "SYN-0002": (GOLD_RANK, {**REQ, "order_by": [{"field": "total", "dir": "desc"}]}),
         "SYN-0003": (GOLD_DUP, REQ), "SYN-0004": (GOLD_VACIO, REQ)}


def build_benchmark(tmp: Path, freeze=True, tamper=None):
    from benchmarks.certification import append
    ledger = tmp / "ledger.jsonl"
    recs, fx, man = [], {}, {"lote": "sintetico", "casos": {}}
    for cid, (sql, req) in CASES.items():
        recs.append({"id": cid, "request": req, "sql": sql, "db_schema": SCHEMA,
                     "evidence": "Synthetic evidence: invoice amounts are factura.importe."})
        fx[cid] = [{"fixture": DATA, "ordered": bool(req["order_by"])}]
        man["casos"][cid] = ev.case_hash(sql, req)
        for de, a in (("CANDIDATO", "GOLD_APROBADO"), ("GOLD_APROBADO", "CONGELADO")):
            if a == "CONGELADO" and not freeze:
                continue
            append({"evento": "TRANSICION", "caso": cid, "de": de, "a": a, "nota": "fixture de prueba sintético"}, ledger)
    if tamper == "sql":
        recs[0]["sql"] += " "
    (tmp / "records.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
    (tmp / "fixtures.json").write_text(json.dumps(fx), encoding="utf-8")
    man["ledger_head"] = json.loads(ledger.read_text().splitlines()[-1])["hash"]
    (tmp / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
    return dict(records=tmp / "records.jsonl", fixtures=tmp / "fixtures.json", manifest=tmp / "manifest.json",
                ledger=ledger)


# =========================================================================== certificación (sin PostgreSQL)

def test_real_pilot_is_rejected_because_not_certified():
    with pytest.raises(ev.BenchmarkRejected):
        ev.load_certified_benchmark()


def test_uncertified_tampered_and_forbidden_benchmarks_are_rejected(tmp_path):
    for sub, kw in (("a", {"freeze": False}), ("b", {"tamper": "sql"})):
        (tmp_path / sub).mkdir()
        with pytest.raises(ev.BenchmarkRejected):
            ev.load_certified_benchmark(**build_benchmark(tmp_path / sub, **kw))
    paths = build_benchmark(tmp_path)
    assert len(ev.load_certified_benchmark(**paths)) == 4
    with pytest.raises(ev.BenchmarkRejected):
        ev.load_certified_benchmark(**{**paths, "records": tmp_path / "validation_xiyansql.jsonl"})


# =========================================================================== validación previa

@pytest.mark.parametrize("sql", [
    "DELETE FROM factura", "UPDATE factura SET importe = 0", "DROP TABLE factura", "SELECT pg_sleep(10)",
    "WITH d AS (DELETE FROM factura RETURNING *) SELECT * FROM d", "SELECT * INTO nueva FROM factura",
    "SELECT 1; DROP TABLE factura", "SELECT * FROM pg_catalog.pg_user", "SELECT * FROM factura FOR UPDATE",
    "SELECT set_config('search_path', 'public', false)", "SELECT pg_read_file('/etc/hostname')",
    "COPY factura TO '/tmp/x'", "SELECT nextval('s')", "SELECT lo_import('/etc/hostname')"])
def test_writes_and_dangerous_functions_are_blocked(sql):
    ast, cat, _ = ev.validate_sql(sql)
    assert ast is None and cat in ("BLOQUEADO", "SINTACTICO")


def test_syntax_error_and_valid_select():
    assert ev.validate_sql("SELEC id FROM factura")[1] == "SINTACTICO"
    assert ev.validate_sql("")[1] == "SINTACTICO"
    assert ev.validate_sql(GOLD_TOTAL)[1] is None and ev.validate_sql(GOLD_TOTAL + ";")[1] is None


# =========================================================================== EM y P/R/F1

def test_em_text_and_structural():
    assert ev.em_text_norm("SELECT  a\nFROM t ;") == ev.em_text_norm("select a from t")
    assert ev.em_text_norm("SELECT 'Ana'") != ev.em_text_norm("SELECT 'ana'")  # literales intactos
    a, b = ev.validate_sql("SELECT a FROM t WHERE x=1")[0], ev.validate_sql("select a  from t where x = 1")[0]
    assert ev.structural(a) == ev.structural(b)


def test_prf_strict_vs_normalized():
    from evaluation.pg_equivalence.schema import parse_mschema
    tables, _ = parse_mschema(SCHEMA)
    gold = ev.validate_sql("SELECT c.nombre FROM cliente c WHERE c.id = 1 ORDER BY c.nombre")[0]
    pred = ev.validate_sql("SELECT nombre AS n FROM cliente WHERE 1 = cliente.id ORDER BY nombre ASC")[0]
    strict = ev.aggregate_prf([ev.prf_case(ev.components(gold), ev.components(pred))])
    norm = ev.aggregate_prf([ev.prf_case(ev.components(gold, "normalizado", tables),
                                         ev.components(pred, "normalizado", tables))])
    assert strict["TOTAL"]["micro"]["f1"] < 1 and norm["TOTAL"]["micro"]["f1"] == 1


def test_prf_clause_breakdown_and_macro():
    g = ev.components(ev.validate_sql(GOLD_TOTAL)[0])
    p = ev.components(ev.validate_sql(GOLD_TOTAL.replace("GROUP BY c.id, c.nombre", "GROUP BY c.id"))[0])
    case = ev.prf_case(g, p)
    assert case["GROUP BY"] == {"tp": 1, "gold": 2, "pred": 1} and case["WHERE"]["tp"] == 3
    agg = ev.aggregate_prf([case, ev.prf_case(g, g)])
    assert agg["GROUP BY"]["micro"]["recall"] == 3 / 4 and agg["HAVING"]["casos_activos"] == 0
    assert agg["GROUP BY"]["macro_f1"] == pytest.approx((2 / 3 + 1) / 2)
    cte = ev.components(ev.validate_sql("WITH x AS (SELECT id FROM t) SELECT id FROM x")[0], "normalizado", {})
    assert sum(cte["CTE"].values()) == 1 and "cte_1" in next(iter(cte["FROM"]))


# =========================================================================== comparación de resultados (pura)

def R(cols, rows, types):
    return cols, rows, types


def test_compare_results_values_types_nulls_dates_duplicates_order():
    g = R(["t"], [(Decimal("10.50"),)], ["num"])
    assert ev.compare_results(g, R(["x"], [(Decimal("10.5"),)], ["num"]), False)["ex"]  # escala decimal
    assert not ev.compare_results(g, R(["x"], [(Decimal("10.5"),)], ["num"]), False)["ex_contrato"]  # nombre
    assert not ev.compare_results(R(["t"], [(None,)], ["num"]), R(["t"], [(Decimal(0),)], ["num"]), False)["ex"]
    d = ev.compare_results(R(["d"], [(date(2030, 1, 1),)], ["date"]),
                           R(["d"], [(datetime(2030, 1, 1),)], ["timestamp"]), False)
    assert not d["ex"] and d["motivo"] == "tipos"
    dup = R(["n"], [("Ana",), ("Ana",), ("Luis",)], ["text"])
    assert not ev.compare_results(dup, R(["n"], [("Ana",), ("Luis",)], ["text"]), False)["ex"]
    assert ev.compare_results(dup, R(["n"], [("Luis",), ("Ana",), ("Ana",)], ["text"]), False)["ex"]
    o = ev.compare_results(dup, R(["n"], [("Luis",), ("Ana",), ("Ana",)], ["text"]), True)
    assert not o["ex"] and o["motivo"] == "orden"


# =========================================================================== ejecución en PostgreSQL local

DSN = os.environ.get("XIYAN_LOCAL_PG_DSN")
pg = pytest.mark.skipif(not DSN, reason="requiere XIYAN_LOCAL_PG_DSN (pgserver local)")


@pg
def test_end_to_end_ex_and_error_categories(tmp_path):
    cases = ev.load_certified_benchmark(**build_benchmark(tmp_path))
    preds = {"SYN-0001": GOLD_TOTAL.replace("c.nombre", "c.nombre  ").replace("total", "total"),
             "SYN-0002": GOLD_RANK, "SYN-0003": GOLD_DUP, "SYN-0004": GOLD_VACIO}
    res = ev.evaluate(cases, preds, DSN, with_mutants=False)
    s = res["resumen"]["EX"]
    assert s["EX"] == 1.0 and s["denominador_discriminantes"] == 3 and s["no_discriminantes"] == ["SYN-0004"]
    assert res["resumen"]["TS"] == res["resumen"]["VES"] == "NO IMPLEMENTADO"


WRONG = {
    "columnas": GOLD_TOTAL.replace("c.id AS cliente_id, c.nombre,", "c.id AS cliente_id,"),
    "filtro_temporal": GOLD_TOTAL.replace("f.emitida_el < '2030-02-01'", "f.emitida_el <= '2030-02-01'"),
    "filtro_anulada": GOLD_TOTAL.replace(" AND f.anulada = FALSE", ""),
    "join": ("SELECT c.id AS cliente_id, c.nombre, SUM(f.importe) AS total FROM cliente c LEFT JOIN factura f "
             f"ON f.cliente_id = c.id AND {PERIODO} GROUP BY c.id, c.nombre"),
    "agrupacion": GOLD_TOTAL.replace("GROUP BY c.id, c.nombre", "GROUP BY c.id, c.nombre, f.emitida_el"),
    "null_como_cero": GOLD_TOTAL.replace("SUM(f.importe)", "COALESCE(SUM(f.importe), 0)"),
    "tipo": GOLD_TOTAL.replace("SUM(f.importe) AS total", "SUM(f.importe)::text AS total"),
}


@pg
@pytest.mark.parametrize("kind", sorted(WRONG))
def test_wrong_predictions_fail_ex(tmp_path, kind):
    cases = [c for c in ev.load_certified_benchmark(**build_benchmark(tmp_path)) if c["id"] == "SYN-0001"]
    r = ev.evaluate(cases, {"SYN-0001": WRONG[kind]}, DSN, with_mutants=False)["casos"]["SYN-0001"]["ejecucion"]
    assert r["estado"] == "RESULTADO_DISTINTO" and not r["ex"], (kind, r)


@pg
def test_order_and_duplicates_on_db(tmp_path):
    cases = {c["id"]: c for c in ev.load_certified_benchmark(**build_benchmark(tmp_path))}
    preds = {"SYN-0002": GOLD_RANK.replace("total DESC", "total ASC"),
             "SYN-0003": GOLD_DUP.replace("SELECT c.nombre", "SELECT DISTINCT c.nombre")}
    res = ev.evaluate([cases["SYN-0002"], cases["SYN-0003"]], preds, DSN, with_mutants=False)["casos"]
    assert res["SYN-0002"]["ejecucion"]["escenarios"][0]["motivo"] == "orden"
    assert not res["SYN-0003"]["ejecucion"]["ex"]


@pg
@pytest.mark.parametrize("sql,cat", [("SELEC 1", "SINTACTICO"), ("SELECT f.no_existe FROM factura f", "SEMANTICO"),
                                     ("SELECT c.id, COUNT(*) FROM cliente c JOIN factura f ON f.cliente_id = c.id",
                                      "SEMANTICO"),
                                     ("SELECT 1 / (COUNT(*) - COUNT(*)) AS x FROM factura", "EJECUCION"),
                                     ("DELETE FROM factura", "BLOQUEADO")])
def test_error_categories(tmp_path, sql, cat):
    cases = [c for c in ev.load_certified_benchmark(**build_benchmark(tmp_path)) if c["id"] == "SYN-0001"]
    r = ev.evaluate(cases, {"SYN-0001": sql}, DSN, with_mutants=False)
    assert r["casos"]["SYN-0001"]["ejecucion"]["error"]["categoria"] == cat
    assert r["resumen"]["EX"]["errores"] == {cat: 1}


@pg
def test_timeout_interrupts_long_query(tmp_path):
    cases = [c for c in ev.load_certified_benchmark(**build_benchmark(tmp_path)) if c["id"] == "SYN-0001"]
    slow = "SELECT count(*) AS n FROM generate_series(1, 200000000) a"
    r = ev.evaluate(cases, {"SYN-0001": slow}, DSN, timeout_ms=300, with_mutants=False)
    assert r["casos"]["SYN-0001"]["ejecucion"]["error"]["categoria"] == "TIEMPO_EXCEDIDO"


@pg
def test_database_layer_blocks_even_if_validator_is_bypassed():
    import psycopg
    from evaluation.pg_equivalence.schema import parse_mschema
    tables, fks = parse_mschema(SCHEMA)
    with ev.IsolatedExecutor(DSN, 2000) as ex:
        ex.setup(tables, fks)
        for sql, state in (("CREATE TABLE x (a int)", "25006"), ("SELECT pg_read_file('/etc/hostname')", "42501")):
            with pytest.raises(psycopg.Error) as e:
                ex.query(sql)
            assert ev.classify_pg_error(e.value.sqlstate) == "BLOQUEADO"


@pg
def test_mutants_report_discriminating_power(tmp_path):
    cases = [c for c in ev.load_certified_benchmark(**build_benchmark(tmp_path)) if c["id"] == "SYN-0001"]
    r = ev.evaluate(cases, {"SYN-0001": GOLD_TOTAL}, DSN, with_mutants=True)["casos"]["SYN-0001"]["ejecucion"]
    assert r["ex"] and r["mutantes"]["total"] > 0 and r["mutantes"]["distinguidos"] >= 1


@pg
def test_pilot_schemas_execute_gold_as_prediction_without_certifying():
    """Solo verifica que el evaluador maneja los esquemas y fixtures reales del piloto (Gold contra sí mismo).
    No certifica, no escribe en el ledger y no produce métricas de selección."""
    ledger_before = (ev.PILOT / "certification_ledger.jsonl").read_bytes()
    recs = [json.loads(l) for l in (ev.PILOT / "pilot_20.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    fx = json.loads((ev.PILOT / "pilot_20_fixtures.json").read_text(encoding="utf-8"))
    from benchmarks.dev_v2_pilot.run_pilot import union_schema
    full = union_schema()
    with ev.IsolatedExecutor(DSN) as ex:
        for r in recs:
            case = {"id": r["id"], "request": r["request"], "sql": r["sql"], "db_schema": r["db_schema"],
                    "fixtures": fx[r["id"]], "ordered": bool(r["request"].get("order_by"))}
            res = ev.execute_case(ex, case, r["sql"], with_mutants=False, full_schema=full)
            assert res["ex"] and res["gold_consistente"] and res["discriminante"], (r["id"], res)
    assert (ev.PILOT / "certification_ledger.jsonl").read_bytes() == ledger_before
