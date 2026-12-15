#!/usr/bin/env python3
"""Evalúa XiYanSQL A/B contra SQL Gold con PostgreSQL de solo lectura.

No persiste valores contables recuperados. Utiliza la misma instantánea para
las 21 consultas (7 Gold + 7 A + 7 B) y SAVEPOINT para aislar errores SQL.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from collections import Counter
from datetime import date, datetime, time as time_type
from decimal import Decimal, InvalidOperation
from pathlib import Path

import psycopg
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "outputs/metrics/ab_base_v1.6.3_20261010T194448Z.json"
DESTINATION = ROOT / "outputs/metrics/ab_execution_v1.6.3_20261010T194448Z.json"
MAX_ROWS = 2000
EXPECTED_IDS = {
    "LB-GOLD-0008", "LB-GOLD-0039", "LB-GOLD-0026",
    "LB-GOLD-0027", "LB-GOLD-0046", "LB-GOLD-0047",
    "LB-GOLD-0003",
}

START = re.compile(r"\A(?:SELECT|WITH)\b", re.IGNORECASE)
FORBIDDEN = re.compile(
    r"\b(?:INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|CREATE|TRUNCATE|"
    r"GRANT|REVOKE|COPY|CALL|DO|EXECUTE|VACUUM|ANALYZE|INTO|"
    r"LOCK|FOR\s+UPDATE|FOR\s+SHARE|pg_sleep|pg_read_file|"
    r"dblink|nextval|setval|set_config)\b",
    re.IGNORECASE,
)
ORDER_BY = re.compile(r"\bORDER\s+BY\b", re.IGNORECASE)


def permitida(sql: str) -> tuple[bool, str, str]:
    """Filtro conservador: solo permite una sentencia SELECT/CTE de lectura."""
    if not isinstance(sql, str):
        return False, "no_es_texto", ""
    cleaned = sql.strip()
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].rstrip()
    if not cleaned:
        return False, "vacia", ""
    if ";" in cleaned:
        return False, "multiples_sentencias", ""
    if "--" in cleaned or "/*" in cleaned or "*/" in cleaned:
        return False, "comentarios_no_permitidos", ""
    if not START.match(cleaned):
        return False, "no_es_select", ""
    if FORBIDDEN.search(cleaned):
        return False, "contiene_operacion_no_permitida", ""
    return True, "", cleaned


def canon(value):
    if value is None:
        return ("null",)
    if isinstance(value, bool):
        return ("bool", value)
    if isinstance(value, (int, float, Decimal)):
        try:
            number = Decimal(str(value))
            if number.is_nan():
                return ("num", "NaN")
            return ("num", number.normalize())
        except (InvalidOperation, ValueError):
            return ("num_text", str(value))
    if isinstance(value, (datetime, date, time_type)):
        return ("date_time", value.isoformat())
    if isinstance(value, memoryview):
        return ("binary", bytes(value).hex())
    if isinstance(value, bytes):
        return ("binary", value.hex())
    if isinstance(value, (dict, list)):
        return ("json", json.dumps(value, sort_keys=True, ensure_ascii=False, default=str))
    return (type(value).__name__, str(value))


def ejecutar(conn, sql: str, cursor_name: str):
    start = time.perf_counter()
    allowed, reason, cleaned = permitida(sql)
    if not allowed:
        return {
            "estado": "rechazado", "motivo": reason,
            "segundos": round(time.perf_counter() - start, 3),
        }, None

    try:
        # La transacción exterior usa una instantánea REPEATABLE READ.
        # Esta transacción anidada crea un SAVEPOINT: permite recuperar
        # los errores SQL sin perder la instantánea de toda la prueba.
        with conn.transaction():
            # Validate PostgreSQL parsing/planning before opening the result cursor.
            # EXPLAIN (without ANALYZE) never executes the SELECT itself.
            # The caller must maintain READ ONLY, statement_timeout and a read-only DB role.
            with conn.cursor() as syntax_cursor:
                syntax_cursor.execute("EXPLAIN (FORMAT JSON) " + cleaned)
                syntax_cursor.fetchone()
            with conn.cursor(name=cursor_name) as cur:
                cur.execute(cleaned)
                rows = cur.fetchmany(MAX_ROWS + 1)
                columns = [col.name for col in (cur.description or [])]
                truncated = len(rows) > MAX_ROWS
                if truncated:
                    rows = rows[:MAX_ROWS]
        return {
            "estado": "ok", "filas": len(rows),
            "columnas": columns, "excede_limite": truncated,
            "segundos": round(time.perf_counter() - start, 3),
        }, rows
    except psycopg.Error as exc:
        return {
            "estado": "error_postgresql",
            "sqlstate": exc.sqlstate or "desconocido",
            "tipo_error": type(exc).__name__,
            "segundos": round(time.perf_counter() - start, 3),
        }, None


def comparar(gold_info, gold_rows, candidate_info, candidate_rows, gold_sql):
    if gold_info["estado"] != "ok":
        return "no_evaluable_gold", "Falló el SQL Gold"
    if candidate_info["estado"] != "ok":
        return "incorrecto", "SQL generado rechazado o con error"
    if gold_info["excede_limite"] or candidate_info["excede_limite"]:
        return "no_evaluable_limite", f"Resultado excede {MAX_ROWS} filas"
    if len(gold_info["columnas"]) != len(candidate_info["columnas"]):
        return "incorrecto", "Cantidad de columnas distinta"
    if len(gold_rows) != len(candidate_rows):
        return "incorrecto", "Cantidad de filas distinta"

    g = [tuple(canon(v) for v in row) for row in gold_rows]
    c = [tuple(canon(v) for v in row) for row in candidate_rows]
    if Counter(g) != Counter(c):
        return "incorrecto", "Valores distintos"
    if ORDER_BY.search(gold_sql) and g != c:
        return "incorrecto", "Orden de filas distinto"
    if not gold_rows:
        return "coincide_sin_filas", "Ambas consultas devolvieron 0 filas"
    return "coincide", "Mismos valores en la instantánea evaluada"


def main():
    load_dotenv(dotenv_path=ROOT / ".env")
    db_url = os.getenv("DATABASE_URL_READONLY")
    if not db_url:
        sys.exit("ERROR: DATABASE_URL_READONLY no está configurada en .env")
    if not SOURCE.is_file():
        sys.exit(f"ERROR: No existe el experimento de origen: {SOURCE}")
    if DESTINATION.exists():
        sys.exit(f"ERROR: Reporte existente; no se sobrescribió: {DESTINATION}")

    source = json.loads(SOURCE.read_text(encoding="utf-8"))
    cases = source.get("results")
    if not isinstance(cases, list) or len(cases) != 7:
        sys.exit("ERROR: se esperaban exactamente 7 casos A/B")
    if {r.get("id") for r in cases} != EXPECTED_IDS:
        sys.exit("ERROR: los identificadores no coinciden con validación v1.6.3")
    for record in cases:
        if not all(isinstance(record.get(k), dict) and isinstance(record[k].get("sql"), str)
                   for k in ("A", "B")) or not isinstance(record.get("gold_sql"), str):
            sys.exit(f"ERROR: faltan SQL para {record.get('id')}")

    report = {
        "experimento_origen": SOURCE.name,
        "descripcion": "Igualdad de resultados sobre una sola instantánea; no demuestra equivalencia universal",
        "configuracion": {
            "solo_lectura": True, "aislamiento": "REPEATABLE READ",
            "statement_timeout_ms": 5000, "lock_timeout_ms": 2000,
            "max_filas_comparables": MAX_ROWS,
            "sin_datos_contables_en_reporte": True,
        },
        "casos": [],
    }

    print("=== EVALUACIÓN POSTGRESQL A/B V1.6.3 ===", flush=True)
    print("Origen:", SOURCE.name, flush=True)
    print("Consultas: 7 Gold + 7 naturales + 7 JSON", flush=True)

    try:
        with psycopg.connect(
            db_url, connect_timeout=10, autocommit=True, prepare_threshold=None
        ) as conn:
            with conn.transaction():
                conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                conn.execute("SET LOCAL statement_timeout = '5s'")
                conn.execute("SET LOCAL lock_timeout = '2s'")
                if conn.execute("SHOW transaction_read_only").fetchone()[0] != "on":
                    raise RuntimeError("La transacción no está en modo lectura")
                counter = 0
                for record in cases:
                    case_id = record["id"]
                    item = {"id": case_id, "modalidades": {}}
                    counter += 1
                    gold_info, gold_rows = ejecutar(conn, record["gold_sql"], f"ab_c{counter}")
                    item["gold"] = gold_info
                    print(f"\n{case_id} | Gold: {gold_info['estado']}", flush=True)

                    for mode in ("A", "B"):
                        counter += 1
                        info, rows = ejecutar(conn, record[mode]["sql"], f"ab_c{counter}")
                        state, reason = comparar(
                            gold_info, gold_rows, info, rows, record["gold_sql"]
                        )
                        info["evaluacion"] = state
                        info["motivo"] = reason
                        if info["estado"] == "ok" and gold_info["estado"] == "ok":
                            info["alias_columnas_iguales"] = (
                                info["columnas"] == gold_info["columnas"]
                            )
                        item["modalidades"][mode] = info
                        print(
                            f"  {mode}: {state} | {info['estado']} | "
                            f"{reason}", flush=True
                        )
                    report["casos"].append(item)
    except psycopg.Error as exc:
        sys.exit(
            f"ERROR de conexión/transacción: {type(exc).__name__}; "
            f"SQLSTATE={exc.sqlstate or 'desconocido'}. "
            "No compartas la URL de conexión."
        )

    report["resumen"] = {
        mode: dict(Counter(c["modalidades"][mode]["evaluacion"] for c in report["casos"]))
        for mode in ("A", "B")
    }
    DESTINATION.parent.mkdir(parents=True, exist_ok=True)
    with DESTINATION.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
        file.write("\n")

    print("\n=== RESUMEN ===")
    for mode in ("A", "B"):
        print(f"Modo {mode}: {report['resumen'][mode]}")
    print("Reporte:", DESTINATION)
    print("Nota: una coincidencia puede depender de los datos presentes.")


if __name__ == "__main__":
    main()
