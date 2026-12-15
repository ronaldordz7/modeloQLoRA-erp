#!/usr/bin/env python3
"""Fase 1: evaluacion offline de componentes SQL para XiYanSQL + QLoRA.

Entradas: cuatro reportes *_exact_match.json ya existentes y validacion Gold.
Salida: reporte NUEVO (nunca sobrescribe entradas).
Requiere: sqlglot>=27,<29. No requiere GPU ni conecta a PostgreSQL.

Definiciones:
- Component P/R/F1: comparacion de multiconjuntos de fragmentos AST SQLGlot,
  separados por clausula y por subconsulta SELECT. Las proyecciones y ORDER BY
  conservan posicion; AND se separa en predicados. Si un componente no existe
  en Gold ni prediccion, su F1 es N/A, no un acierto artificial.
- Component-set match proxy: igualdad de TODOS esos multiconjuntos. Es una
  metrica LOCAL, no Spider oficial ni equivalencia semantica.
- SQL parse rate: parseo con SQLGlot dialect postgres; no garantiza ejecucion
  PostgreSQL. Read-only shape: SELECT o combinacion SELECT sin DML.
- EX: referencia historica almacenada, no se reejecuta.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
METRICS = ROOT / "outputs/metrics"
VALIDATION = ROOT / "data/raw/xiyansql_v1.6.3/splits/validation_7_frozen.jsonl"
TARGET = METRICS / "xiyansql_phase1_sql_components_v1.json"
MODEL_STEMS = (
    "xiyansql_base_json",
    "xiyansql_v163_json_v10",
    "xiyansql_v17_json_v10_balanced",
    "xiyansql_v171_json_v10_semantic",
)
EXPECTED_IDS = frozenset({
    "LB-GOLD-0008", "LB-GOLD-0039", "LB-GOLD-0026", "LB-GOLD-0027",
    "LB-GOLD-0046", "LB-GOLD-0047", "LB-GOLD-0003",
})
COMPONENTS = (
    "SELECT", "FROM", "JOIN", "WHERE", "GROUP_BY", "HAVING", "ORDER_BY",
    "LIMIT", "OFFSET", "DISTINCT", "CTE", "SET_OP", "OTHER",
)


def get_sqlglot():
    try:
        import sqlglot
        from sqlglot import exp
        from sqlglot.errors import ErrorLevel
    except ImportError as exc:
        raise RuntimeError(
            'Falta SQLGlot. Instala en venvQLoRA: python -m pip install "sqlglot>=27,<29"'
        ) from exc
    return sqlglot, exp, ErrorLevel


def read_gold() -> tuple[dict[str, str], str]:
    if not VALIDATION.is_file():
        raise RuntimeError(f"No se encontro la validacion congelada: {VALIDATION}")
    records = [json.loads(line) for line in VALIDATION.read_text(encoding="utf-8").splitlines() if line.strip()]
    ids = [r.get("id") for r in records]
    if len(records) != 7 or len(set(ids)) != 7 or set(ids) != EXPECTED_IDS:
        raise RuntimeError("Los IDs de validacion no son los 7 esperados")
    return {r["id"]: r["sql"] for r in records}, hashlib.sha256(VALIDATION.read_bytes()).hexdigest()


def load_reports() -> list[dict]:
    gold, expected_hash = read_gold()
    outputs = []
    for stem in MODEL_STEMS:
        path = METRICS / f"{stem}_exact_match.json"
        if not path.is_file():
            raise RuntimeError(f"Reporte faltante: {path}")
        report = json.loads(path.read_text(encoding="utf-8"))
        if report.get("evaluation") != "Text-to-SQL Exact Match (validation, JSON request 1.0)":
            raise RuntimeError(f"Formato de reporte no reconocido: {path}")
        if report.get("validation_sha256") != expected_hash:
            raise RuntimeError(f"Checksum de validacion divergente: {path}")
        cases = report.get("cases")
        if not isinstance(cases, list) or len(cases) != 7:
            raise RuntimeError(f"Se esperaban 7 casos: {path}")
        ids = [c.get("id") for c in cases]
        if len(set(ids)) != 7 or set(ids) != EXPECTED_IDS:
            raise RuntimeError(f"IDs duplicados o inesperados: {path}")
        for case in cases:
            if case.get("gold_sql", "").strip() != gold[case["id"]].strip():
                raise RuntimeError(f"SQL Gold alterado: {case['id']} en {path}")
            if not isinstance(case.get("predicted_sql"), str):
                raise RuntimeError(f"Falta SQL generado: {case['id']} en {path}")
        outputs.append({"stem": stem, "source_path": path, "report": report})
    return outputs


def is_read_only_shape(ast: Any, exp: Any) -> bool:
    allowed = (exp.Select, exp.Union, exp.Intersect, exp.Except)
    if not isinstance(ast, allowed):
        return False
    forbidden_types = tuple(
        getattr(exp, name) for name in (
            "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "Command",
            "Into", "Copy", "TruncateTable", "Transaction", "Lock", "Grant", "Revoke",
        ) if hasattr(exp, name)
    )
    if any(isinstance(node, forbidden_types) for node in ast.walk()):
        return False
    for node in ast.find_all(exp.Select):
        if node.args.get("into") or node.args.get("locks"):
            return False
    return True


def parse_sql(sql: str, sqlglot: Any, exp: Any, ErrorLevel: Any) -> tuple[Any | None, str | None, bool]:
    """Retorna (AST, error, read_only_shape). Parse failure NO equivale a error PostgreSQL."""
    if not sql.strip():
        return None, "sql_vacio", False
    try:
        statements = [part for part in sqlglot.parse(sql, read="postgres", error_level=ErrorLevel.RAISE) if part is not None]
        if len(statements) != 1:
            return None, f"numero_de_sentencias_{len(statements)}", False
        ast = statements[0]
        return ast, None, is_read_only_shape(ast, exp)
    except (sqlglot.errors.SqlglotError, ValueError) as exc:
        # Captura solo errores de parseo; fallos de programacion se propagan.
        return None, type(exc).__name__, False


def fragment(node: Any) -> str:
    """SQL de un fragmento AST en forma uniforme para PostgreSQL."""
    return node.sql(dialect="postgres", pretty=False, normalize=True)


def and_parts(node: Any, exp: Any) -> list[Any]:
    if isinstance(node, exp.And):
        return and_parts(node.this, exp) + and_parts(node.expression, exp)
    return [node]


def components_of(ast: Any, exp: Any) -> dict[str, Counter]:
    """Extraccion conservadora: posiciones de SELECT y ORDER BY importan.

    Los scopes reciben un indice determinista de recorrido AST. Se incluyen
    SELECT de subconsultas y CTE. No se renombra alias, ni se resuelven columnas
    contra el esquema, ni se declara equivalencia semantica.
    """
    out = {k: Counter() for k in COMPONENTS}
    select_nodes = list(ast.find_all(exp.Select, bfs=False))
    if not select_nodes:
        raise ValueError("sin_select")

    for scope, query in enumerate(select_nodes):
        prefix = f"scope{scope}:"
        for idx, item in enumerate(query.expressions or []):
            out["SELECT"][f"{prefix}{idx}:{fragment(item)}"] += 1

        from_part = query.args.get("from_")
        if from_part is not None:
            # Incluye las fuentes (subconsultas, tabla y alias) pero no SELECT interior.
            for idx, item in enumerate(from_part.expressions or ([from_part.this] if from_part.this else [])):
                out["FROM"][f"{prefix}{idx}:{fragment(item)}"] += 1

        for idx, join in enumerate(query.args.get("joins") or []):
            qualifier = "/".join(str(join.args.get(key) or "").upper() for key in ("side", "kind", "method"))
            out["JOIN"][f"{prefix}{idx}:relation:{qualifier}:{fragment(join.this)}"] += 1
            if join.args.get("on") is not None:
                for part in and_parts(join.args["on"], exp):
                    out["JOIN"][f"{prefix}{idx}:on:{fragment(part)}"] += 1
            if join.args.get("using") is not None:
                for item in join.args["using"]:
                    out["JOIN"][f"{prefix}{idx}:using:{fragment(item)}"] += 1

        for name, target in (("WHERE", "where"), ("HAVING", "having")):
            clause = query.args.get(target)
            if clause is not None:
                for item in and_parts(clause.this, exp):
                    out[name][f"{prefix}{fragment(item)}"] += 1

        group = query.args.get("group")
        if group is not None:
            for item in group.expressions or []:
                out["GROUP_BY"][f"{prefix}{fragment(item)}"] += 1

        order = query.args.get("order")
        if order is not None:
            for idx, item in enumerate(order.expressions or []):
                # SQLGlot conserva las preferencias ASC/DESC y NULLS FIRST/LAST.
                out["ORDER_BY"][f"{prefix}{idx}:{fragment(item)}"] += 1

        for name, arg in (("LIMIT", "limit"), ("OFFSET", "offset"), ("DISTINCT", "distinct")):
            item = query.args.get(arg)
            if item is not None:
                out[name][f"{prefix}{fragment(item)}"] += 1

        with_part = query.args.get("with_")
        if with_part is not None:
            for idx, cte in enumerate(with_part.expressions or []):
                out["CTE"][f"{prefix}{idx}:{cte.alias_or_name}"] += 1
            if with_part.args.get("recursive"):
                out["CTE"][f"{prefix}recursive"] += 1

        for arg in ("windows", "qualify", "sort", "cluster", "distribute", "sample", "pivots", "laterals"):
            value = query.args.get(arg)
            if value:
                values = value if isinstance(value, list) else [value]
                for idx, item in enumerate(values):
                    out["OTHER"][f"{prefix}{arg}:{idx}:{fragment(item)}"] += 1

    for idx, node in enumerate(ast.find_all(exp.Union, exp.Intersect, exp.Except, bfs=False)):
        # Incluye UNION ALL vs DISTINCT, sin repetir SQL completo de ramas.
        distinct = node.args.get("distinct")
        out["SET_OP"][f"{idx}:{type(node).__name__}:distinct={distinct}"] += 1

    return out


def precision_recall_f1(gold: Counter, pred: Counter) -> dict[str, Any]:
    tp = sum((gold & pred).values())
    g = sum(gold.values())
    p = sum(pred.values())
    precision = tp / p if p else (0.0 if g else None)
    recall = tp / g if g else (0.0 if p else None)
    f1 = 2 * tp / (p + g) if p + g else None
    return {
        "true_positive": tp,
        "gold_count": g,
        "predicted_count": p,
        "precision": None if precision is None else round(precision, 6),
        "recall": None if recall is None else round(recall, 6),
        "f1": None if f1 is None else round(f1, 6),
        "exact_component_match": gold == pred,
    }


def analyze_pair(gold_sql: str, predicted_sql: str, sqlglot: Any, exp: Any, ErrorLevel: Any) -> dict:
    gold_ast, gold_error, gold_ro = parse_sql(gold_sql, sqlglot, exp, ErrorLevel)
    pred_ast, pred_error, pred_ro = parse_sql(predicted_sql, sqlglot, exp, ErrorLevel)
    result = {
        "gold_parse_ok": gold_error is None,
        "prediction_parse_ok": pred_error is None,
        "gold_read_only_shape": gold_ro,
        "prediction_read_only_shape": pred_ro,
        "gold_parse_error_type": gold_error,
        "prediction_parse_error_type": pred_error,
        "component_match_evaluable": False,
        "component_set_match_proxy": None,
        "component_scores": None,
        "overall_component_score": None,
    }
    if not (gold_ro and pred_ro):
        return result
    try:
        gold_parts = components_of(gold_ast, exp)
        pred_parts = components_of(pred_ast, exp)
    except (ValueError, AttributeError, TypeError) as exc:
        result["component_error_type"] = type(exc).__name__
        return result
    result["component_match_evaluable"] = True
    result["component_scores"] = {
        key: precision_recall_f1(gold_parts[key], pred_parts[key])
        for key in COMPONENTS
    }
    gtotal = Counter()
    ptotal = Counter()
    for key in COMPONENTS:
        gtotal.update({f"{key}|{k}": v for k, v in gold_parts[key].items()})
        ptotal.update({f"{key}|{k}": v for k, v in pred_parts[key].items()})
    result["overall_component_score"] = precision_recall_f1(gtotal, ptotal)
    result["component_set_match_proxy"] = all(gold_parts[k] == pred_parts[k] for k in COMPONENTS)
    return result


def postgres_planning_check(models: list[dict], sources: list[dict]) -> None:
    """EXPLAIN sin ANALYZE en transacciones READ ONLY, una conexion por caso.

    Este modo SI consulta PostgreSQL, pero NO ejecuta SELECT ni obtiene filas.
    Errores de red y timeouts son NO EVALUABLES, no SQL invalidos.
    """
    import os
    try:
        import psycopg
        from dotenv import load_dotenv
    except ImportError as exc:
        raise RuntimeError('Falta psycopg o python-dotenv en el entorno') from exc
    load_dotenv(ROOT / '.env')
    dsn = os.getenv('DATABASE_URL_READONLY')
    if not dsn:
        raise RuntimeError('DATABASE_URL_READONLY no configurada en .env')

    for model, source in zip(models, sources):
        by_id = {c['id']: c for c in model['cases']}
        for old in source['report']['cases']:
            case = by_id[old['id']]
            # No enviar SQL a PostgreSQL si no es una sentencia SELECT segura segun AST.
            if not case['prediction_read_only_shape']:
                case['postgres_explain_status'] = 'not_evaluable_non_readonly_ast'
                continue
            statement = old['predicted_sql'].strip().removesuffix(';').strip()
            try:
                with psycopg.connect(dsn, connect_timeout=10, autocommit=True, prepare_threshold=None) as conn:
                    with conn.transaction():
                        conn.execute('SET TRANSACTION READ ONLY')
                        conn.execute("SET LOCAL statement_timeout = '3500ms'")
                        conn.execute("SET LOCAL lock_timeout = '1500ms'")
                        with conn.cursor() as cur:
                            cur.execute('EXPLAIN (FORMAT JSON) ' + statement)
                            cur.fetchone()  # Solo plan de ejecucion, no datos del negocio.
                case['postgres_explain_status'] = 'valid'
            except psycopg.Error as exc:
                state = exc.sqlstate
                if state and state[:2] in ('42', '22', '0A', '3F'):
                    status = 'invalid'
                elif state == '57014':
                    status = 'not_evaluable_timeout'
                else:
                    status = 'not_evaluable_db_error'
                case['postgres_explain_status'] = status
                case['postgres_sqlstate'] = state
                case['postgres_error_class'] = type(exc).__name__
        checked = sum(c.get('postgres_explain_status') in ('valid', 'invalid') for c in model['cases'])
        good = sum(c.get('postgres_explain_status') == 'valid' for c in model['cases'])
        model['postgres_explain_validity'] = {
            'valid': good,
            'invalid': checked - good,
            'evaluated': checked,
            'not_evaluable': len(model['cases']) - checked,
            'percent_on_evaluable': round(100 * good / checked, 2) if checked else None,
        }


def evaluate(postgres_check: bool = False) -> dict:
    sqlglot, exp, ErrorLevel = get_sqlglot()
    sources = load_reports()
    models = []
    for source in sources:
        original = source["report"]
        cases = []
        by_component = {key: {"tp": 0, "gold": 0, "predicted": 0} for key in COMPONENTS}
        aggregated_all = {"tp": 0, "gold": 0, "predicted": 0}
        for case in original["cases"]:
            analysis = analyze_pair(case["gold_sql"], case["predicted_sql"], sqlglot, exp, ErrorLevel)
            data = {
                "id": case["id"],
                "historical_execution_status": case.get("execution_status_existing_report"),
                "strict_em_historical": case.get("exact_match_textual"),
                "lexical_em_historical": case.get("exact_match_normalized"),
                **analysis,
            }
            if data["component_match_evaluable"]:
                for key, score in analysis["component_scores"].items():
                    agg = by_component[key]
                    agg["tp"] += score["true_positive"]
                    agg["gold"] += score["gold_count"]
                    agg["predicted"] += score["predicted_count"]
                all_score = analysis["overall_component_score"]
                aggregated_all["tp"] += all_score["true_positive"]
                aggregated_all["gold"] += all_score["gold_count"]
                aggregated_all["predicted"] += all_score["predicted_count"]
            cases.append(data)

        def aggregate(agg: dict) -> dict:
            g = Counter({"_": agg["tp"], "gold_extra": agg["gold"] - agg["tp"]})
            p = Counter({"_": agg["tp"], "pred_extra": agg["predicted"] - agg["tp"]})
            # Constructing counters like this preserves TP with no raw SQL leakage.
            return precision_recall_f1(g, p)

        scores = {k: aggregate(a) for k, a in by_component.items()}
        total = len(cases)
        models.append({
            "model": original["model"],
            "source_report": str(source["source_path"].relative_to(ROOT)),
            "case_count": total,
            "sql_parse_rate": {
                "parsed": sum(c["prediction_parse_ok"] for c in cases), "total": total,
                "percent": round(100 * sum(c["prediction_parse_ok"] for c in cases) / total, 2),
            },
            "sql_read_only_shape_rate": {
                "accepted": sum(c["prediction_read_only_shape"] for c in cases), "total": total,
                "percent": round(100 * sum(c["prediction_read_only_shape"] for c in cases) / total, 2),
            },
            "component_evaluable_cases": sum(c["component_match_evaluable"] for c in cases),
            "component_set_match_proxy": {
                "matched": sum(c["component_set_match_proxy"] is True for c in cases),
                "evaluated": sum(c["component_match_evaluable"] for c in cases),
                "total": total,
            },
            "overall_component_micro": aggregate(aggregated_all),
            "component_micro_scores": scores,
            "historical_execution_matches": sum(c["historical_execution_status"] in ("coincide", "coincide_sin_filas") for c in cases),
            "cases": cases,
        })

    if postgres_check:
        postgres_planning_check(models, sources)
    hashes = {s["report"]["validation_sha256"] for s in sources}
    return {
        "evaluation": "Text-to-SQL phase 1: AST component multiset metrics (not Spider official)",
        "version": "1.0",
        "parser": {"library": "sqlglot", "version": sqlglot.__version__, "read_dialect": "postgres"},
        "validation_sha256": next(iter(hashes)),
        "validation_cases": 7,
        "models": models,
        "metric_definitions": {
            "component_micro_f1": "Micro F1 sobre multiconjuntos de expresiones AST por clausula y por SELECT/subconsulta; posiciones importan en proyeccion y ordenamiento; AND separado. No resuelve sinonimos, alias renombrados ni equivalencia semantica.",
            "component_set_match_proxy": "Coincidencia exacta de todos los multiconjuntos AST extraidos. Metrica LOCAL: no es Spider Exact Set Match oficial.",
            "sql_parse_rate": "Fraccion de predicciones parseables por SQLGlot con dialecto postgres. No certifica que PostgreSQL acepte SQL o tablas/columnas.",
            "sql_read_only_shape_rate": "Fraccion parseable con forma SELECT/UNION/INTERSECT/EXCEPT sin DML visible en AST.",
            "postgres_explain_validity": "Solo con --postgres-check: fraccion que PostgreSQL puede planificar usando EXPLAIN sin ANALYZE, en transaccion READ ONLY. No demuestra equivalencia semantica.",
            "historical_execution_matches": "Coincidencias almacenadas de ejecuciones pasadas sobre una instantanea; no reejecutadas.",
        },
        "limitations": [
            "Solo 7 casos de validacion reutilizados en desarrollo; no prueba generalizacion.",
            "No se uso el split test; no se entreno ni uso GPU. PostgreSQL solo se consulta si se elige --postgres-check.",
            "Sin --postgres-check la metrica de validez es parseo offline, NO validacion SQL real en PostgreSQL.",
            "Metrica estructural heuristica AST: no reproduce las reglas del exact set match oficial de Spider.",
            "No se infieren consultas correctas a partir de coincidencias por ejecucion historicas.",
        ],
        "postgres_explain_checked": postgres_check,
        "no_database_queries_executed": not postgres_check,
        "no_model_inference": True,
        "test_split_used": False,
    }


def show_report(report: dict) -> None:
    print("=== FASE 1: COMPONENT MATCHING (7 VALIDACION) ===")
    print(f"{'Modelo':42} {'Parse':>7} {'AST RO':>7} {'Set*':>7} {'Micro F1':>9} {'EX hist.':>8}")
    for model in report["models"]:
        em = model["component_set_match_proxy"]
        f1 = model["overall_component_micro"]["f1"]
        print(f"{model['model'][-42:]:42} "
              f"{model['sql_parse_rate']['parsed']}/7".rjust(7) + " "
              f"{model['sql_read_only_shape_rate']['accepted']}/7".rjust(7) + " "
              f"{em['matched']}/{em['evaluated']}".rjust(7) + " "
              f"{(f'{f1:.3f}' if f1 is not None else 'N/A'):>9} "
              f"{model['historical_execution_matches']}/7".rjust(8))
    print("* Set = proxy local basado en AST, NO Exact Set Match oficial de Spider.")
    print("Parse = SQLGlot offline; no es validacion de PostgreSQL.")
    for model in report["models"]:
        print(f"\n--- {model['model']} ---")
        print("\n".join(
            f"{key:>11}: " + (
                f"P={score['precision']:.3f} R={score['recall']:.3f} F1={score['f1']:.3f}"
                if score["f1"] is not None else "N/A (ausente en Gold y predicciones)"
            ) for key, score in model["component_micro_scores"].items()
        ))
        for case in model["cases"]:
            if not case["component_match_evaluable"]:
                print(f"  {case['id']}: NO EVALUABLE (parse Gold/Pred o tipo AST)")
            elif not case["component_set_match_proxy"]:
                wrong = [k for k, s in case["component_scores"].items() if not s["exact_component_match"]]
                print(f"  {case['id']}: difiere en {', '.join(wrong)}")
    if report['postgres_explain_checked']:
        print('EXPLAIN PostgreSQL (sin ANALYZE), transaccion READ ONLY:')
        for model in report['models']:
            result = model['postgres_explain_validity']
            print(f"  {model['model']}: valido={result['valid']} invalido={result['invalid']} "
                  f"no_evaluable={result['not_evaluable']}")
    else:
        print('No se uso GPU ni PostgreSQL. Los 4 reportes EM originales siguen intactos.')
    print('Test congelado: NO LEIDO.')


def self_test() -> None:
    sqlglot, exp, ErrorLevel = get_sqlglot()
    a = "SELECT COUNT(so.id) AS n FROM sales_order AS so WHERE so.ordered_at >= DATE '2026-09-01'"
    b = "SELECT COUNT(so.id) AS n FROM sales_order so WHERE so.ordered_at >= DATE '2026-09-01'"
    result = analyze_pair(a, b, sqlglot, exp, ErrorLevel)
    assert result["component_match_evaluable"] and result["component_set_match_proxy"], result

    c = "SELECT COUNT(so.id) AS n FROM sales_order so WHERE so.ordered_at >= DATE '2026-10-01'"
    result = analyze_pair(a, c, sqlglot, exp, ErrorLevel)
    assert not result["component_set_match_proxy"] and result["component_scores"]["WHERE"]["f1"] == 0, result

    d = "SELECT so.id FROM sales_order so WHERE so.id > 0 ORDER BY so.id DESC NULLS LAST"
    e = "SELECT so.id FROM sales_order so WHERE so.id > 0 ORDER BY so.id DESC"
    result = analyze_pair(d, e, sqlglot, exp, ErrorLevel)
    assert not result["component_set_match_proxy"], result

    f = "SELECT a.id FROM a JOIN b ON a.id = b.aid"
    g = "SELECT a.id FROM a JOIN b ON a.id = b.id"
    result = analyze_pair(f, g, sqlglot, exp, ErrorLevel)
    assert result["component_scores"]["JOIN"]["f1"] < 1.0, result

    h = "SELECT x FROM a; DELETE FROM a;"
    ast, err, ro = parse_sql(h, sqlglot, exp, ErrorLevel)
    assert ast is None and err and not ro

    i = "SELECT 1 FROM a JOIN b ON TRUE"
    j = "SELECT 1 FROM a"
    result = analyze_pair(i, j, sqlglot, exp, ErrorLevel)
    assert not result["component_set_match_proxy"]
    print("SELF-TEST: OK (AS, WHERE, NULLS LAST, JOIN, multisentencia, JOIN ausente)")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--self-test", action="store_true", help="Pruebas locales de extraccion AST, sin informes ni BD")
    p.add_argument("--save", action="store_true", help="Guardar reporte nuevo, sin sobrescribir")
    p.add_argument("--postgres-check", action="store_true", help="Opcional: EXPLAIN read-only real, sin ANALYZE ni filas")
    args = p.parse_args()
    if args.self_test:
        self_test()
        return
    report = evaluate(postgres_check=args.postgres_check)
    show_report(report)
    if args.save:
        METRICS.mkdir(parents=True, exist_ok=True)
        destination = TARGET.with_name(TARGET.stem + '_pg_explain.json') if args.postgres_check else TARGET
        if destination.exists():
            current = json.loads(destination.read_text(encoding="utf-8"))
            if current != report:
                raise RuntimeError(f"Reporte existente y diferente: {destination}")
            print("Reporte existente identico:", destination.relative_to(ROOT))
        else:
            with destination.open("x", encoding="utf-8") as dest:
                json.dump(report, dest, ensure_ascii=False, indent=2)
                dest.write("\n")
            print("Reporte guardado:", destination.relative_to(ROOT))


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError, KeyError, OSError) as exc:
        raise SystemExit(f"ERROR: {exc}")
