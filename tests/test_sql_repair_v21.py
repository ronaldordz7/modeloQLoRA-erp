"""Validación y corrección controlada (sql_repair_v21). Sintético: sin casos DEV, sin Gold, sin GPU."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from evaluation import evaluate_dev_v2 as ev  # noqa: E402
from evaluation import sql_repair_v21 as rp  # noqa: E402
from test_evaluate_dev_v2 import DSN, pg  # noqa: E402

SCHEMA = ("〖DB_ID〗 t\n〖Schema〗\n# Table: venta\n[\n(id:INTEGER, Primary Key),\n(monto:DECIMAL(7,2)),\n"
          "(cliente_id:INTEGER)\n]\n# Table: cliente\n[\n(id:INTEGER, Primary Key),\n(nombre:VARCHAR(50))\n]\n"
          "〖Foreign keys〗\nventa.cliente_id=cliente.id")


def test_reserved_alias_renamed_only_where_used_as_alias():
    sql = "WITH a AS (SELECT 1 AS x), b AS (SELECT 2 AS y) SELECT a.x, is.y FROM a CROSS JOIN b is;"
    out, ren = rp.rename_reserved_aliases(sql)
    assert ren == ["is→is_t"] and out == "WITH a AS (SELECT 1 AS x), b AS (SELECT 2 AS y) SELECT a.x, is_t.y FROM a CROSS JOIN b is_t;"
    plain = "SELECT v.id FROM venta v WHERE v.monto IS NULL AND 'is.x' = 'is.x';"  # palabra clave y literal intactos
    assert rp.rename_reserved_aliases(plain) == (plain, [])
    assert rp.reserved_aliases("SELECT id FROM venta WHERE id > 0") == []  # WHERE tras tabla sin alias


def test_metric_reorder_only_permutes_metric_columns():
    sql = "SELECT c.id AS cliente_id, COUNT(v.id) AS n, SUM(v.monto) AS total FROM venta v JOIN cliente c ON c.id = v.cliente_id GROUP BY c.id;"
    out, why = rp.reorder_metrics(sql, ["total", "n"])
    assert [e.alias_or_name for e in ev.validate_sql(out)[0].expressions] == ["cliente_id", "total", "n"]
    assert "GROUP BY c.id" in out and "JOIN cliente" in out and why.startswith("métricas")
    assert rp.reorder_metrics(sql, ["n", "total"]) == (sql, None)  # ya en orden
    _, w = rp.reorder_metrics(sql, ["total", "otra"])
    assert w.startswith("omitido") and rp.reorder_metrics(sql, ["total", "otra"])[0] == sql
    ordinal = sql.replace(";", " ORDER BY 2;")
    assert rp.reorder_metrics(ordinal, ["total", "n"]) == (ordinal, "omitido: referencias ordinales (ORDER/GROUP BY n)")


def test_non_select_is_rejected_and_never_reaches_postgres():
    for bad in ("DELETE FROM venta", "SELECT 1; DROP TABLE venta", "INSERT INTO venta VALUES (1, 1, 1)"):
        assert rp.static_check(bad)["categoria"] in ("BLOQUEADO", "SINTACTICO")

    class NoPG:
        def setup(self, *a):
            raise AssertionError("no debe ejecutarse en PostgreSQL")
    log = rp.repair_case(NoPG(), {"id": "X", "request": {"metrics": []}, "db_schema": SCHEMA}, "DELETE FROM venta")
    assert log["sql_final"] == "DELETE FROM venta" and log["error_final"]["categoria"] == "BLOQUEADO"
    assert log["regeneracion"] is None and log["acciones"] == []


def test_corrective_prompt_carries_error_but_no_gold():
    p = "cabecera\n〖用户问题〗\n{}\n\n```sql"
    out = rp.corrective_prompt(p, "SELECT x FROM venta;", {"sqlstate": "42703", "mensaje": 'column "x" does not exist'})
    assert out.startswith("cabecera") and out.endswith("```sql") and "42703" in out and "SELECT x FROM venta;" in out
    with pytest.raises(ValueError):
        rp.corrective_prompt("sin cierre", "SELECT 1", {})


def test_component_never_reads_gold_fields(tmp_path):
    rec = tmp_path / "r.jsonl"
    rec.write_text('{"id": "X", "request": {}, "db_schema": "s", "prompt": "p", "sql": "GOLD", "fixtures": []}\n')
    assert rp.load_cases(rec) == [{"id": "X", "request": {}, "db_schema": "s", "prompt": "p"}]


@pg
def test_pg_detects_and_repairs_on_local_postgres():
    case = {"id": "X", "request": {"metrics": ["total", "n"]}, "db_schema": SCHEMA}
    with ev.IsolatedExecutor(DSN) as ex:
        bad_col = rp.repair_case(ex, case, "SELECT v.fecha FROM venta v;")
        assert bad_col["error_final"]["sqlstate"] == "42703" and bad_col["regeneracion"] == "CANDIDATO"
        scope = rp.repair_case(ex, case, "SELECT x.id FROM venta v;")
        assert scope["error_final"]["sqlstate"] == "42P01" and scope["sql_final"] == "SELECT x.id FROM venta v;"
        res = rp.repair_case(ex, case, "SELECT c.id AS cliente_id, COUNT(is.id) AS n, SUM(is.monto) AS total "
                                       "FROM venta is JOIN cliente c ON c.id = is.cliente_id GROUP BY c.id;")
        assert res["error_original"]["sqlstate"] == "42601" and res["error_final"] is None
        assert [a["regla"] for a in res["acciones"]] == ["R1_alias_reservado", "R2_orden_metricas"]
        assert "is_t" in res["sql_final"] and res["regeneracion"] is None
