#!/usr/bin/env python3
"""Evaluador de predicciones SQL sobre el benchmark DEV certificado y congelado (dev_v2).

  XIYAN_LOCAL_PG_DSN=... ./venvQLoRA/bin/python src/evaluation/evaluate_dev_v2.py \
      --predictions preds.jsonl --label A0_s42 [--manifest .../frozen_piloto_manifest.json]

predictions.jsonl: una línea {"id": "BDEV2-0001", "sql": "..."} por caso. No carga modelos: evalúa SQL ya generado.

--exploratorio: pista NO CERTIFICADA sobre los casos actuales (sin manifiesto ni ledger), solo con predicciones
etiquetadas NO_CERTIFICADA por generate_dev_v2.py --exploratorio; salida en outputs/exploratory_v20/metrics/.
El camino certificado rechaza esas predicciones y compare_dev_v2.py rechaza esos informes.

Métricas
- EM (LOCAL, NO es la EM oficial de Spider; Spider compara conjuntos de cláusulas sin valores):
  * em_texto: igualdad tras normalizar espacios, `;` final y mayúsculas/minúsculas FUERA de literales.
  * em_estructural: igualdad del AST de SQLGlot re-renderizado (dialecto postgres, identificadores normalizados).
- Precision/Recall/F1 de componentes por cláusula (SELECT, FROM, JOIN, WHERE, GROUP BY, HAVING, ORDER BY, CTE),
  micro (suma de tp/gold/pred) y macro (media del F1 por caso activo), en dos modos:
  * estricto: componente = fragmento del AST tal cual (alias de tabla y de salida incluidos);
  * normalizado: alias de tabla → nombre de tabla, columnas sin calificar → calificadas si son únicas en el ámbito,
    nombres de CTE → posición, sin alias de salida, operandos de =/<> ordenados, a>b ≡ b<a, ASC explícito.
    No normaliza BETWEEN↔(>= AND <=), IN↔OR ni subconsulta↔JOIN: esas equivalencias solo las detecta EX.
- EX: Gold y predicción se ejecutan en PostgreSQL LOCAL aislado sobre TODOS los fixtures certificados del caso.
  Acierto = mismo nº de columnas, misma clase de tipo por columna (num/text/date/timestamp/bool), mismos valores
  (NULL ≠ 0; decimales comparados exactos tras normalizar escala; fechas ≠ timestamps) como multiconjunto, o como
  secuencia si el contrato pide orden (`order_by` no vacío). `ex_contrato` exige además los nombres de columna.
  Casos sin ningún fixture con filas en el Gold = NO DISCRIMINANTES: se informan aparte y no entran en el denominador.
- TS y VES: NO IMPLEMENTADO. Ninguna aproximación se presenta como TS o VES.

Seguridad: validación previa con SQLGlot (una sola sentencia SELECT, sin DML/DDL/COPY/SELECT INTO/bloqueos, sin
funciones pg_*/lo_*/dblink/set_config/nextval…, sin esquemas de sistema); ejecución en transacción READ ONLY, con
statement_timeout, search_path al esquema temporal y SET LOCAL ROLE a un rol sin login con solo SELECT. Esquema y rol
temporales se eliminan al terminar. Solo DSN local (assert_local_dsn); nunca Neon ni bases compartidas.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import sqlglot  # noqa: E402
from sqlglot import exp  # noqa: E402

PILOT = ROOT / "data/candidates/dev_v2_pilot"
DEFAULTS = {"records": PILOT / "pilot_20.jsonl", "fixtures": PILOT / "pilot_20_fixtures.json",
            "manifest": PILOT / "frozen_piloto_manifest.json", "ledger": PILOT / "certification_ledger.jsonl"}
FORBIDDEN_PATHS = ("test_7_frozen", "legacy_test_7_frozen", "test_xiyansql", "validation_xiyansql",
                   "validation_7_frozen")
HISTORICAL_VALIDATION_IDS = {"LB-GOLD-0008", "LB-GOLD-0039", "LB-GOLD-0026", "LB-GOLD-0027", "LB-GOLD-0046",
                             "LB-GOLD-0047", "LB-GOLD-0003"}
CLAUSES = ("SELECT", "FROM", "JOIN", "WHERE", "GROUP BY", "HAVING", "ORDER BY", "CTE")
MAX_ROWS = 10_000
TS_VES = {"TS": "NO IMPLEMENTADO", "VES": "NO IMPLEMENTADO"}
# Pista exploratoria: los casos actuales SIN certificación. Salida separada; nunca entra en el camino certificado.
EXPLORATORY_TAG = "NO_CERTIFICADA"
EXPLORATORY_DIR = ROOT / "outputs/exploratory_v20"
EXPLORATORY_NOTICE = ("Evaluación exploratoria NO CERTIFICADA: casos sin revisión humana independiente ni congelación. "
                      "No sirve para seleccionar modelos, no cuenta para G1 y no se compara con informes certificados.")


class BenchmarkRejected(Exception):
    pass


# =========================================================================== benchmark certificado

def case_hash(sql: str, request: dict) -> str:
    """Mismo hash que certification.freeze."""
    return hashlib.sha256((sql + json.dumps(request, sort_keys=True)).encode()).hexdigest()


def load_certified_benchmark(records: Path = DEFAULTS["records"], fixtures: Path = DEFAULTS["fixtures"],
                             manifest: Path = DEFAULTS["manifest"], ledger: Path = DEFAULTS["ledger"]) -> list[dict]:
    """Devuelve solo casos CONGELADOS cuyo hash coincide con el manifiesto; si alguno falla, rechaza el benchmark."""
    from benchmarks.certification import current_state, read_ledger, verify_chain
    for p in (records, fixtures, manifest, ledger):
        if any(t in str(p) for t in FORBIDDEN_PATHS):
            raise BenchmarkRejected(f"Ruta prohibida (test congelado o validación histórica): {p}")
    if not manifest.exists():
        raise BenchmarkRejected(f"Sin manifiesto congelado: {manifest}")
    entries = read_ledger(ledger)
    if not entries or not verify_chain(entries):
        raise BenchmarkRejected("Ledger ausente o con cadena de hashes inválida")
    man = json.loads(manifest.read_text(encoding="utf-8"))
    if man.get("ledger_head") not in {e["hash"] for e in entries}:
        raise BenchmarkRejected("El ledger_head del manifiesto no está en el ledger")
    recs = {r["id"]: r for r in (json.loads(l) for l in records.read_text(encoding="utf-8").splitlines() if l.strip())}
    fx = json.loads(fixtures.read_text(encoding="utf-8"))
    rejected = {}
    for cid, h in man.get("casos", {}).items():
        if cid in HISTORICAL_VALIDATION_IDS:
            rejected[cid] = "caso de la validación histórica (no se usa para seleccionar)"
        elif cid not in recs:
            rejected[cid] = "ausente en los registros"
        elif current_state(entries, cid) != "CONGELADO":
            rejected[cid] = f"estado {current_state(entries, cid)} (no CONGELADO)"
        elif case_hash(recs[cid]["sql"], recs[cid]["request"]) != h:
            rejected[cid] = "SQL o contrato distintos del manifiesto"
        elif not fx.get(cid):
            rejected[cid] = "sin fixtures"
    if rejected or not man.get("casos"):
        raise BenchmarkRejected(f"Benchmark rechazado: {rejected or 'manifiesto sin casos'}")
    return [{"id": cid, "request": recs[cid]["request"], "sql": recs[cid]["sql"], "db_schema": recs[cid]["db_schema"],
             "fixtures": fx[cid], "ordered": bool(recs[cid]["request"].get("order_by"))} for cid in man["casos"]]


def pilot_fingerprint(records: Path = DEFAULTS["records"], fixtures: Path = DEFAULTS["fixtures"]) -> str:
    """Huella de la pista exploratoria (sustituye al hash del manifiesto congelado, que no existe)."""
    return hashlib.sha256((hashlib.sha256(records.read_bytes()).hexdigest() +
                           hashlib.sha256(fixtures.read_bytes()).hexdigest()).encode()).hexdigest()


def load_exploratory_benchmark(records: Path = DEFAULTS["records"], fixtures: Path = DEFAULTS["fixtures"]) -> list[dict]:
    """Todos los casos de `records` SIN certificación (NO_CERTIFICADA). No lee ni escribe ledger ni manifiesto."""
    for p in (records, fixtures):
        if any(t in str(p) for t in FORBIDDEN_PATHS):
            raise BenchmarkRejected(f"Ruta prohibida (test congelado o validación histórica): {p}")
    recs = [json.loads(l) for l in records.read_text(encoding="utf-8").splitlines() if l.strip()]
    fx = json.loads(fixtures.read_text(encoding="utf-8"))
    bad = {r["id"]: ("validación histórica" if r["id"] in HISTORICAL_VALIDATION_IDS else "sin fixtures")
           for r in recs if r["id"] in HISTORICAL_VALIDATION_IDS or not fx.get(r["id"])}
    if bad or not recs or len({r["id"] for r in recs}) != len(recs):
        raise BenchmarkRejected(f"Benchmark exploratorio rechazado: {bad or 'vacío o con ids duplicados'}")
    return [{"id": r["id"], "request": r["request"], "sql": r["sql"], "db_schema": r["db_schema"],
             "fixtures": fx[r["id"]], "ordered": bool(r["request"].get("order_by"))} for r in recs]


# =========================================================================== validación previa del SQL

DENY_FUNCS = {"set_config", "current_setting", "nextval", "setval", "currval", "lastval", "query_to_xml",
              "query_to_xml_and_xmlschema", "table_to_xml", "schema_to_xml", "database_to_xml", "txid_current",
              "dblink", "dblink_exec", "dblink_connect", "copy", "version", "inet_server_addr", "current_user"}
DENY_PREFIX = ("pg_", "lo_", "dblink")
DENY_NODES = tuple(getattr(exp, n) for n in ("Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter",
                                               "Command", "Copy", "Into", "Lock", "Transaction", "Commit",
                                               "Rollback", "Set", "Grant", "TruncateTable", "Use")
                   if hasattr(exp, n))
SYSTEM_SCHEMAS = {"pg_catalog", "information_schema", "pg_toast"}


def validate_sql(sql: str):
    """→ (ast | None, categoria | None, motivo). categoria: SINTACTICO | BLOQUEADO."""
    text = (sql or "").strip().rstrip(";").strip()
    if not text:
        return None, "SINTACTICO", "SQL vacío"
    try:
        stmts = [s for s in sqlglot.parse(text, read="postgres") if s is not None]
    except (sqlglot.errors.ParseError, sqlglot.errors.TokenError) as e:  # p. ej. comilla sin cerrar
        return None, "SINTACTICO", f"SQLGlot: {str(e).splitlines()[0][:160]}"
    if len(stmts) != 1:
        return None, "BLOQUEADO", "más de una sentencia"
    root = stmts[0]
    if not isinstance(root, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        return None, "BLOQUEADO", f"sentencia no SELECT ({type(root).__name__})"
    for node in root.walk():
        if isinstance(node, DENY_NODES):
            return None, "BLOQUEADO", f"nodo prohibido {type(node).__name__}"
        if isinstance(node, exp.Func):
            name = (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).lower()
            if name in DENY_FUNCS or name.startswith(DENY_PREFIX):
                return None, "BLOQUEADO", f"función prohibida {name}"
        if isinstance(node, exp.Table) and ((node.db or "").lower() in SYSTEM_SCHEMAS or
                                            node.name.lower().startswith("pg_")):
            return None, "BLOQUEADO", f"tabla de sistema {node.sql()}"
        if isinstance(node, exp.Select) and (node.args.get("into") is not None or node.args.get("locks")):
            return None, "BLOQUEADO", "SELECT INTO o cláusula de bloqueo"
    return root, None, ""


# =========================================================================== EM

def _outside_literals(sql: str, fn) -> str:
    parts = re.split(r"('(?:[^']|'')*'|\"(?:[^\"]|\"\")*\")", sql)
    return "".join(p if i % 2 else fn(p) for i, p in enumerate(parts))


def em_text_norm(sql: str) -> str:
    s = (sql or "").strip().rstrip(";").strip()
    return _outside_literals(s, lambda p: re.sub(r"\s+", " ", p).lower()).strip()


def structural(ast) -> str:
    return ast.sql(dialect="postgres", normalize=True, pretty=False)


# =========================================================================== componentes y P/R/F1

def _with(node):
    return node.args.get("with") or node.args.get("with_")


def _conjuncts(e) -> list:
    if e is None:
        return []
    e = e.unnest() if isinstance(e, exp.Paren) else e
    if isinstance(e, exp.And):
        return _conjuncts(e.left) + _conjuncts(e.right)
    return [e]


FLIP = {exp.GT: exp.LT, exp.LT: exp.GT, exp.GTE: exp.LTE, exp.LTE: exp.GTE}


def _render(e) -> str:
    return e.sql(dialect="postgres", normalize=True, pretty=False)


def _canon_predicate(e):
    def fn(node):
        if type(node) in (exp.EQ, exp.NEQ) and _render(node.left) > _render(node.right):
            return type(node)(this=node.right.copy(), expression=node.left.copy())
        if type(node) in FLIP and _render(node.left) > _render(node.right):
            return FLIP[type(node)](this=node.right.copy(), expression=node.left.copy())
        return node
    return e.transform(fn)


def _top_selects(ast) -> list:
    if isinstance(ast, exp.Select):
        return [ast]
    if isinstance(ast, (exp.Union, exp.Intersect, exp.Except)):
        return _top_selects(ast.left) + _top_selects(ast.right)
    if isinstance(ast, exp.Subquery):
        return _top_selects(ast.this)
    return []


def _normalize(ast, tables_schema: dict):
    """Copia del AST con alias de tabla resueltos, columnas calificadas, CTE por posición y sin alias de salida."""
    ast = ast.copy()
    w = _with(ast)
    cte_names = {}
    if w:
        for i, cte in enumerate(w.expressions):
            cte_names[cte.alias_or_name.lower()] = f"cte_{i + 1}"
    for sel in list(ast.find_all(exp.Select)):
        scope_tables = [t for t in sel.find_all(exp.Table) if t.find_ancestor(exp.Select) is sel]
        alias_map = {}
        names = []
        for t in scope_tables:
            real = cte_names.get(t.name.lower(), t.name.lower())
            alias_map[(t.alias or t.name).lower()] = real
            names.append(real)
        for col in [c for c in sel.find_all(exp.Column) if c.find_ancestor(exp.Select) is sel]:
            q = col.table.lower()
            if q:
                col.set("table", exp.to_identifier(alias_map.get(q, q)))
            else:
                owners = [n for n in names if n in tables_schema and col.name in tables_schema[n].columns]
                if len(owners) == 1:
                    col.set("table", exp.to_identifier(owners[0]))
        for t in scope_tables:
            t.set("this", exp.to_identifier(cte_names.get(t.name.lower(), t.name.lower())))
            t.set("alias", None)
    if w:
        for cte in w.expressions:
            cte.set("alias", exp.TableAlias(this=exp.to_identifier(cte_names[cte.alias_or_name.lower()])))
    return ast


def components(ast, mode: str = "estricto", tables_schema: dict | None = None) -> dict:
    out = {c: Counter() for c in CLAUSES}
    if ast is None:
        return out
    norm = mode == "normalizado"
    if norm:
        ast = _normalize(ast, tables_schema or {})
    w = _with(ast)
    if w:
        for cte in w.expressions:
            out["CTE"][(f"{cte.alias_or_name} AS " if not norm else "") + _render(cte.this)] += 1
    for sel in _top_selects(ast):
        for p in sel.expressions:
            out["SELECT"][_render(p.unalias() if norm else p)] += 1
        frm = sel.args.get("from") or sel.args.get("from_")
        if frm:
            out["FROM"][_render(frm.this)] += 1
        for j in sel.args.get("joins") or []:
            if not norm:
                out["JOIN"][_render(j)] += 1
                continue
            kind = " ".join(x for x in (j.side, j.kind) if x and x.upper() != "OUTER") or "INNER"
            conds = sorted(_render(_canon_predicate(c)) for c in _conjuncts(j.args.get("on")))
            out["JOIN"][f"{kind.upper()} JOIN {_render(j.this)} ON " + " AND ".join(conds)] += 1
        for c in _conjuncts((sel.args.get("where") or exp.Where()).this):
            out["WHERE"][_render(_canon_predicate(c) if norm else c)] += 1
        for g in (sel.args.get("group") or exp.Group()).expressions:
            out["GROUP BY"][_render(g)] += 1
        for c in _conjuncts((sel.args.get("having") or exp.Having()).this):
            out["HAVING"][_render(_canon_predicate(c) if norm else c)] += 1
        for i, o in enumerate((sel.args.get("order") or exp.Order()).expressions):
            direction = "DESC" if o.args.get("desc") else "ASC"
            out["ORDER BY"][f"{i + 1}:{_render(o.this)} {direction}" if norm else _render(o)] += 1
    return out


def prf_case(gold: dict, pred: dict) -> dict:
    res = {}
    for c in CLAUSES:
        tp = sum((gold[c] & pred[c]).values())
        g, p = sum(gold[c].values()), sum(pred[c].values())
        res[c] = {"tp": tp, "gold": g, "pred": p}
    return res


def aggregate_prf(per_case: list[dict]) -> dict:
    def f(tp, g, p):
        return {"precision": tp / p if p else None, "recall": tp / g if g else None,
                "f1": 2 * tp / (g + p) if g + p else None}
    out = {}
    for c in CLAUSES + ("TOTAL",):
        tp = g = p = 0
        f1s = []
        for case in per_case:
            if c == "TOTAL":
                ctp = sum(case[k]["tp"] for k in CLAUSES)
                cg = sum(case[k]["gold"] for k in CLAUSES)
                cp = sum(case[k]["pred"] for k in CLAUSES)
            else:
                ctp, cg, cp = case[c]["tp"], case[c]["gold"], case[c]["pred"]
            tp, g, p = tp + ctp, g + cg, p + cp
            if cg + cp:
                f1s.append(2 * ctp / (cg + cp))
        out[c] = {"micro": f(tp, g, p), "macro_f1": sum(f1s) / len(f1s) if f1s else None, "casos_activos": len(f1s)}
    return out


# =========================================================================== EX: ejecución aislada

TYPE_CLASS = {"int2": "num", "int4": "num", "int8": "num", "numeric": "num", "float4": "num", "float8": "num",
              "text": "text", "varchar": "text", "bpchar": "text", "name": "text", "date": "date",
              "timestamp": "timestamp", "timestamptz": "timestamptz", "bool": "bool"}


def classify_pg_error(sqlstate: str | None) -> str:
    s = sqlstate or ""
    if s == "42601":
        return "SINTACTICO"
    if s in ("42501", "25006"):
        return "BLOQUEADO"
    if s.startswith("42"):
        return "SEMANTICO"
    if s == "57014":
        return "TIEMPO_EXCEDIDO"
    return "EJECUCION"


class IsolatedExecutor:
    """Un esquema y un rol temporales por caso; consultas en transacción READ ONLY con statement_timeout."""

    def __init__(self, dsn: str, timeout_ms: int = 5000):
        from evaluation.pg_equivalence.runner import assert_local_dsn
        assert_local_dsn(dsn)
        self.dsn, self.timeout_ms = dsn, int(timeout_ms)

    def __enter__(self):
        import psycopg
        self.conn = psycopg.connect(self.dsn, autocommit=True)
        tag = secrets.token_hex(4)
        self.schema, self.role = f"xiyan_eq_eval_{tag}", f"xiyan_eval_ro_{tag}"
        self.conn.execute(f'CREATE ROLE "{self.role}" NOLOGIN')
        return self

    def setup(self, tables, fks):
        from evaluation.pg_equivalence.schema import to_ddl
        self.conn.execute(f'DROP SCHEMA IF EXISTS "{self.schema}" CASCADE')
        for stmt in to_ddl(tables, fks, self.schema):
            self.conn.execute(stmt)
        self.conn.execute(f'GRANT USAGE ON SCHEMA "{self.schema}" TO "{self.role}"')
        self.conn.execute(f'GRANT SELECT ON ALL TABLES IN SCHEMA "{self.schema}" TO "{self.role}"')
        self.tables, self.fks = tables, fks

    def load(self, data: dict):
        from evaluation.pg_equivalence.assertions import load
        load(self.conn, self.schema, self.tables, self.fks, data)

    def query(self, sql: str):
        """→ (cols, rows, type_classes). Lanza psycopg.Error o RuntimeError."""
        with self.conn.transaction():
            self.conn.execute("SET TRANSACTION READ ONLY")
            self.conn.execute(f"SET LOCAL statement_timeout = {self.timeout_ms}")
            self.conn.execute(f'SET LOCAL search_path = "{self.schema}"')
            self.conn.execute(f'SET LOCAL ROLE "{self.role}"')
            with self.conn.cursor() as cur:
                cur.execute(sql.strip().rstrip(";"))
                if cur.description is None:
                    raise RuntimeError("la sentencia no devuelve filas")
                rows = cur.fetchmany(MAX_ROWS + 1)
                if len(rows) > MAX_ROWS:
                    raise RuntimeError(f"más de {MAX_ROWS} filas")
                cols = [d.name for d in cur.description]
                types = []
                for d in cur.description:
                    info = self.conn.adapters.types.get(d.type_code)
                    types.append(TYPE_CLASS.get(info.name if info else "", "otro"))
                return cols, rows, types

    def __exit__(self, *exc):
        try:
            self.conn.execute(f'DROP SCHEMA IF EXISTS "{self.schema}" CASCADE')
            self.conn.execute(f'DROP OWNED BY "{self.role}"')
            self.conn.execute(f'DROP ROLE IF EXISTS "{self.role}"')
        finally:
            self.conn.close()


def compare_results(gold, pred, ordered: bool) -> dict:
    from evaluation.pg_equivalence.compare import multiset, norm_value
    gc, gr, gt = gold
    pc, pr, pt = pred
    n_ok = len(gc) == len(pc)
    types_ok = n_ok and gt == pt
    if ordered:
        vals_ok = n_ok and [tuple(map(norm_value, r)) for r in gr] == [tuple(map(norm_value, r)) for r in pr]
    else:
        vals_ok = n_ok and multiset(gr) == multiset(pr)
    ex = n_ok and types_ok and vals_ok
    motivo = ("" if ex else "nº de columnas" if not n_ok else "tipos" if not types_ok else
              "orden" if ordered and multiset(gr) == multiset(pr) else "valores")
    return {"ex": ex, "ex_contrato": ex and list(gc) == list(pc), "motivo": motivo, "filas_gold": len(gr),
            "filas_pred": len(pr)}


def _fixture_data(tables, fks, fixture: dict) -> dict:
    from benchmarks.dev_v2_pilot.review_import import typed_rows
    from evaluation.pg_equivalence.assertions import fill_rows
    return fill_rows(tables, fks, typed_rows(tables, fixture))


def execute_case(ex: IsolatedExecutor, case: dict, pred_sql: str, with_mutants: bool = True,
                 full_schema: tuple | None = None) -> dict:
    """full_schema: (tables, fks) completo de la base sintética, necesario cuando los fixtures certificados usan
    tablas de apoyo que no aparecen en el M-Schema del prompt del caso."""
    import psycopg
    from benchmarks.dev_v2_pilot.review_import import same_result
    from evaluation.pg_equivalence.schema import parse_mschema
    tables, fks = parse_mschema(case["db_schema"])
    used = {t for fx in case["fixtures"] for t in fx["fixture"]}
    if not used <= set(tables):
        if full_schema is None or not used <= set(full_schema[0]):
            return {"estado": "BENCHMARK_INVALIDO", "motivo": f"fixtures con tablas fuera del esquema: "
                                                              f"{sorted(used - set(tables))}"}
        tables, fks = full_schema
    ex.setup(tables, fks)
    p_ast, p_cat, p_why = validate_sql(pred_sql)
    g_ast, g_cat, g_why = validate_sql(case["sql"])
    if g_cat:
        return {"estado": "GOLD_INVALIDO", "motivo": g_why}
    res = {"escenarios": [], "error": None}
    if p_cat:
        res["error"] = {"categoria": p_cat, "motivo": p_why}
    mutants = []
    if with_mutants:
        from data.validate_benchmark_dev_v2_s56 import typed_mutants
        mutants = [m for m in typed_mutants(case["sql"], case["db_schema"]) if not m.get("equivalente_probado")]
    killed = set()
    for k, fx in enumerate(case["fixtures"]):
        ex.load(_fixture_data(tables, fks, fx["fixture"]))
        try:
            g = ex.query(case["sql"])
        except (psycopg.Error, RuntimeError) as e:
            return {"estado": "GOLD_INVALIDO", "motivo": f"el Gold falla en el fixture {k}: {e}"}
        sc = {"fixture": k, "filas_gold": len(g[1]),
              "gold_coincide_con_esperado": same_result(g[0], g[1], fx.get("expected_cols", g[0]),
                                                        fx.get("expected", []), case["ordered"])}
        for i, m in enumerate(mutants):
            try:
                mm = ex.query(m["sql"])
                if not compare_results(g, mm, case["ordered"])["ex"]:
                    killed.add(i)
            except (psycopg.Error, RuntimeError):
                killed.add(i)
        if not p_cat and not res["error"]:
            try:
                sc.update(compare_results(g, ex.query(pred_sql), case["ordered"]))
            except psycopg.Error as e:
                res["error"] = {"categoria": classify_pg_error(e.sqlstate), "motivo": f"{e.sqlstate}"}
            except RuntimeError as e:
                res["error"] = {"categoria": "EJECUCION", "motivo": str(e)}
        res["escenarios"].append(sc)
    res["discriminante"] = any(s["filas_gold"] > 0 for s in res["escenarios"])
    res["mutantes"] = {"total": len(mutants), "distinguidos": len(killed),
                       "no_distinguidos": [mutants[i]["categoria"] for i in range(len(mutants)) if i not in killed]}
    res["gold_consistente"] = all(s["gold_coincide_con_esperado"] for s in res["escenarios"])
    res["ex"] = res["error"] is None and all(s.get("ex") for s in res["escenarios"])
    res["ex_contrato"] = res["ex"] and all(s.get("ex_contrato") for s in res["escenarios"])
    res["estado"] = ("NO_DISCRIMINANTE" if not res["discriminante"] else
                     res["error"]["categoria"] if res["error"] else "EX_OK" if res["ex"] else "RESULTADO_DISTINTO")
    return res


# =========================================================================== orquestación

def evaluate(cases: list[dict], predictions: dict, dsn: str | None, timeout_ms: int = 5000,
             with_mutants: bool = True, full_schema: tuple | None = None) -> dict:
    from evaluation.pg_equivalence.schema import parse_mschema
    unknown = set(predictions) - {c["id"] for c in cases}
    if unknown:
        raise ValueError(f"Predicciones para casos fuera del benchmark: {sorted(unknown)}")
    per, prf = {}, {"estricto": [], "normalizado": []}
    em = Counter()
    for c in cases:
        pred = predictions.get(c["id"], "")
        g_ast, _, _ = validate_sql(c["sql"])
        p_ast, p_cat, _ = validate_sql(pred)
        tables, _ = parse_mschema(c["db_schema"])
        r = {"em_texto": em_text_norm(pred) == em_text_norm(c["sql"]),
             "em_estructural": bool(p_ast is not None and structural(p_ast) == structural(g_ast))}
        em.update(k for k, v in r.items() if v)
        for mode in prf:
            r_m = prf_case(components(g_ast, mode, tables), components(p_ast, mode, tables))
            prf[mode].append(r_m)
            r[f"prf_{mode}"] = r_m
        per[c["id"]] = r
    if dsn:
        with IsolatedExecutor(dsn, timeout_ms) as ex:
            for c in cases:
                per[c["id"]]["ejecucion"] = execute_case(ex, c, predictions.get(c["id"], ""), with_mutants,
                                                         full_schema)
    n = len(cases)
    summary = {"casos": n, "predicciones": len(predictions),
               "EM_local_no_spider": {k: em[k] / n for k in ("em_texto", "em_estructural")},
               "PRF": {m: aggregate_prf(v) for m, v in prf.items()}, **TS_VES}
    if dsn:
        exe = {i: r["ejecucion"] for i, r in per.items()}
        invalid = sorted(i for i, e in exe.items() if e["estado"] in ("GOLD_INVALIDO", "BENCHMARK_INVALIDO"))
        disc = [i for i, e in exe.items() if e.get("discriminante") and i not in invalid]
        summary["EX"] = {"aciertos": sum(exe[i]["ex"] for i in disc), "denominador_discriminantes": len(disc),
                         "EX": sum(exe[i]["ex"] for i in disc) / len(disc) if disc else None,
                         "EX_contrato": sum(exe[i]["ex_contrato"] for i in disc) / len(disc) if disc else None,
                         "no_discriminantes": sorted(set(exe) - set(disc) - set(invalid)),
                         "casos_invalidos": invalid,
                         "errores": dict(Counter(e["error"]["categoria"] for e in exe.values() if e.get("error"))),
                         "gold_inconsistente_con_esperado": sorted(i for i, e in exe.items()
                                                                   if not e.get("gold_consistente", True)),
                         "casos_con_mutantes_no_distinguidos": sorted(i for i, e in exe.items()
                                                                      if e.get("mutantes", {}).get("no_distinguidos"))}
    else:
        summary["EX"] = "NO EJECUTADO (sin DSN local)"
    return {"resumen": summary, "casos": per}


class PredictionsRejected(Exception):
    pass


def load_predictions(path: Path, cases: list[dict], manifest: Path | None,
                     huella_exploratoria: str | None = None) -> tuple[dict, dict]:
    """JSONL de generate_dev_v2.py + su .meta.json. Rechaza duplicados, faltantes, ids ajenos y hashes distintos.
    Camino certificado (huella_exploratoria=None): exige el manifiesto congelado y rechaza predicciones NO_CERTIFICADA.
    Camino exploratorio: exige la etiqueta NO_CERTIFICADA y la huella actual del piloto."""
    meta_p = path.with_name(path.name.removesuffix(".jsonl") + ".meta.json")
    if not meta_p.exists():
        raise PredictionsRejected(f"Falta {meta_p.name} (modelo, parámetros y hashes)")
    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    body = path.read_bytes()
    if meta.get("predicciones_sha256") != hashlib.sha256(body).hexdigest():
        raise PredictionsRejected("El JSONL no coincide con el hash registrado en .meta.json")
    if huella_exploratoria is None:
        if meta.get("certificacion") == EXPLORATORY_TAG:
            raise PredictionsRejected("Predicciones exploratorias NO_CERTIFICADA: no se admiten en la evaluación certificada")
        if manifest is None or meta.get("manifest_sha256") != hashlib.sha256(manifest.read_bytes()).hexdigest():
            raise PredictionsRejected("Las predicciones se generaron con otro manifiesto congelado")
    else:
        if meta.get("certificacion") != EXPLORATORY_TAG:
            raise PredictionsRejected("La pista exploratoria solo admite predicciones etiquetadas NO_CERTIFICADA")
        if meta.get("huella_piloto_sha256") != huella_exploratoria:
            raise PredictionsRejected("Las predicciones exploratorias se generaron sobre otros registros o fixtures")
    for k in ("modelo", "base_model_id", "semilla", "parametros_generacion", "extraccion"):
        if k not in meta:
            raise PredictionsRejected(f".meta.json sin {k}")
    preds, dups = {}, []
    for l in body.decode("utf-8").splitlines():
        if l.strip():
            d = json.loads(l)
            if d["id"] in preds:
                dups.append(d["id"])
            preds[d["id"]] = d.get("sql", "")
    expected = {c["id"] for c in cases}
    errs = []
    if dups:
        errs.append(f"duplicadas: {sorted(set(dups))}")
    if expected - set(preds):
        errs.append(f"faltantes: {sorted(expected - set(preds))}")
    if set(preds) - expected:
        errs.append(f"fuera del manifiesto: {sorted(set(preds) - expected)}")
    if errs:
        raise PredictionsRejected("; ".join(errs))
    return preds, meta


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--predictions", type=Path, required=True)
    ap.add_argument("--label", required=True)
    for k, v in DEFAULTS.items():
        ap.add_argument(f"--{k}", type=Path, default=v)
    ap.add_argument("--timeout-ms", type=int, default=5000)
    ap.add_argument("--sin-ejecucion", action="store_true", help="solo EM y P/R/F1")
    ap.add_argument("--exploratorio", action="store_true",
                    help="pista NO CERTIFICADA sobre los casos actuales; salida en outputs/exploratory_v20/metrics/")
    ap.add_argument("--subdir-exploratorio",
                    help="solo con --exploratorio: métricas en outputs/exploratory_v20/<subdir>/metrics/")
    a = ap.parse_args()
    if a.subdir_exploratorio and (not a.exploratorio or not re.fullmatch(r"[A-Za-z0-9_.-]+", a.subdir_exploratorio)):
        raise SystemExit("--subdir-exploratorio exige --exploratorio y un nombre simple")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", a.label):
        raise SystemExit("label inválido")
    huella = pilot_fingerprint(a.records, a.fixtures) if a.exploratorio else None
    try:
        cases = (load_exploratory_benchmark(a.records, a.fixtures) if a.exploratorio
                 else load_certified_benchmark(a.records, a.fixtures, a.manifest, a.ledger))
    except BenchmarkRejected as e:
        raise SystemExit(str(e))
    try:
        preds, meta = load_predictions(a.predictions, cases, None if a.exploratorio else a.manifest, huella)
    except PredictionsRejected as e:
        raise SystemExit(f"Predicciones rechazadas: {e}")
    if a.exploratorio:
        print("*** " + EXPLORATORY_NOTICE + " ***")
    dsn = None if a.sin_ejecucion else os.environ.get("XIYAN_LOCAL_PG_DSN")
    if not a.sin_ejecucion and not dsn:
        raise SystemExit("Falta XIYAN_LOCAL_PG_DSN (PostgreSQL local) o use --sin-ejecucion")
    from benchmarks.dev_v2_pilot.run_pilot import union_schema  # esquema sintético completo de los_betos
    res = evaluate(cases, preds, dsn, a.timeout_ms, full_schema=union_schema())
    if a.exploratorio:
        res = {"certificacion": EXPLORATORY_TAG, "aviso": EXPLORATORY_NOTICE, **res}
    res["procedencia"] = {"label": a.label,
                          "manifest": None if a.exploratorio else str(a.manifest.relative_to(ROOT)),
                          "manifest_sha256": None if a.exploratorio else hashlib.sha256(a.manifest.read_bytes()).hexdigest(),
                          "huella_piloto_sha256": huella,
                          "predicciones_sha256": hashlib.sha256(a.predictions.read_bytes()).hexdigest(),
                          "modelo": {k: meta.get(k) for k in ("modelo", "base_model_id", "base_model_revision",
                                                              "adaptador", "semilla", "parametros_generacion",
                                                              "generation_config_sha256", "extraccion",
                                                              "chat_template_sha256", "versiones")},
                          "fecha_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    ts = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    if a.exploratorio:
        base = EXPLORATORY_DIR / a.subdir_exploratorio if a.subdir_exploratorio else EXPLORATORY_DIR
        out = base / "metrics" / f"dev_v2_exploratorio_eval_{a.label}_{ts}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
    else:
        out = ROOT / "outputs/metrics" / f"dev_v2_eval_{a.label}_{ts}.json"
    with out.open("x", encoding="utf-8") as fh:
        json.dump(res, fh, ensure_ascii=False, indent=2, default=str)
    print(json.dumps(res["resumen"], ensure_ascii=False, indent=1, default=str)[:4000])
    print("->", out.relative_to(ROOT) if out.is_relative_to(ROOT) else out)


if __name__ == "__main__":
    main()
