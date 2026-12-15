"""Auditoría de preparación para request v1.1.

Solo lectura: analiza exclusivamente train_100 y metrics_catalog.
No lee validation/test, no modifica Gold ni hace conexiones a la BD.
"""

import argparse
import json
from collections import Counter
from pathlib import Path


def read_jsonl(path):
    with path.open(encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    root = Path(__file__).resolve().parents[2]
    base = root / "data/raw/xiyansql_v1.6.3"
    parser.add_argument("--train", type=Path, default=base / "splits/train_100.jsonl")
    parser.add_argument("--catalog", type=Path, default=base / "rules/metrics_catalog_v0.3.json")
    args = parser.parse_args()

    records = read_jsonl(args.train)
    with args.catalog.open(encoding="utf-8") as file:
        raw_catalog = json.load(file)
    if not isinstance(raw_catalog, list):
        raise ValueError("Catálogo inesperado: se esperaba una lista de métricas")
    catalog = {metric["id"]: metric for metric in raw_catalog}

    errors = []
    ids = [record.get("id") for record in records]
    if len(ids) != len(set(ids)):
        errors.append("Hay IDs duplicados")

    conditions = Counter()
    metric_status = Counter()
    intents = Counter()
    missing_projection = []
    missing_comparison = []
    generic_time = []
    source_versions = Counter()

    for record in records:
        case_id = record["id"]
        req = record["request"]
        if not isinstance(req, dict):
            errors.append(f"{case_id}: request no es un objeto")
            continue
        metadata = record.get("metadata") or {}
        source_versions[metadata.get("contract_version", "sin_version")] += 1
        intents[req.get("intent", "sin_intent")] += 1

        if not req.get("output_fields"):
            missing_projection.append(case_id)

        if req.get("intent") == "comparison" and not req.get("comparison"):
            missing_comparison.append(case_id)

        time_spec = req.get("time")
        if isinstance(time_spec, dict) and time_spec.get("concept") == "date":
            generic_time.append(case_id)

        for condition in req.get("conditions") or []:
            conditions[condition] += 1

        for metric_id in req.get("metrics") or []:
            definition = catalog.get(metric_id)
            if definition is None:
                errors.append(f"{case_id}: métrica desconocida {metric_id}")
                continue
            status = definition.get("status", "unknown")
            metric_status[status] += 1
            if status == "blocked":
                errors.append(f"{case_id}: métrica bloqueada {metric_id}")

    print("=== DIAGNÓSTICO DE CONTRATO JSON v1.1 ===")
    print(f"Train: {len(records)} registros")
    print(f"Versiones de contrato existentes: {dict(source_versions)}")
    print(f"Intenciones: {dict(intents)}")
    print(f"Sin output_fields explícito: {len(missing_projection)}")
    print(f"Intención comparison sin comparación definida: {len(missing_comparison)}")
    print(f"Período con concept=date (requiere revisar origen temporal): {len(generic_time)}")
    print(f"Condiciones distintas pendientes de catalogación: {len(conditions)}")
    print(f"Usos de métricas por estado: {dict(metric_status)}")
    print("\nCondiciones existentes:")
    for condition, count in sorted(conditions.items()):
        print(f"  {count:2}  {condition}")

    print("\n=== CONCLUSIÓN ===")
    if errors:
        for error in errors:
            print("ERROR:", error)
        raise SystemExit(2)
    print("Datos fuente consistentes con el catálogo; migración v1.1 aún NO realizada.")
    print("No se escribieron archivos ni se modificaron datasets.")


if __name__ == "__main__":
    main()
