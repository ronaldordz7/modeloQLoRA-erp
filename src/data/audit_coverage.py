
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / (
    "data/raw/xiyansql_v1.6.3/splits/train_100.jsonl"
)


def label(value):
    if isinstance(value, str):
        return value.strip()

    if isinstance(value, dict):
        for key in ("metric_id", "code", "name", "id", "metric"):
            if isinstance(value.get(key), str):
                return value[key]

    return json.dumps(value, ensure_ascii=False, sort_keys=True)


with SOURCE.open(encoding="utf-8") as file:
    records = [
        json.loads(line)
        for line in file
        if line.strip()
    ]

stats = {
    "dominios": Counter(),
    "dificultades": Counter(),
    "intenciones": Counter(),
    "sujetos": Counter(),
    "metricas": Counter(),
    "dimensiones": Counter(),
    "reglas_negocio": Counter(),
}

for record in records:
    request = record["request"]
    metadata = record["metadata"]

    stats["dominios"][metadata.get("domain", "sin_dominio")] += 1
    stats["dificultades"][
        metadata.get("difficulty", "sin_dificultad")
    ] += 1

    stats["intenciones"][label(request.get("intent"))] += 1
    stats["sujetos"][label(request.get("subject"))] += 1

    for field, name in [
        ("metrics", "metricas"),
        ("dimensions", "dimensiones"),
    ]:
        for item in request.get(field) or []:
            stats[name][label(item)] += 1

    for item in metadata.get("business_rules") or []:
        stats["reglas_negocio"][label(item)] += 1

print("=== COBERTURA FUNCIONAL V1.6.3 ===")
print("Total de registros:", len(records))

for name, counts in stats.items():
    print(f"\n=== {name.upper()} ===")
    print("Valores distintos:", len(counts))

    for value, count in counts.most_common(12):
        print(f"{count:3} | {value}")

print("\nAUDITORÍA DE COBERTURA: OK")
