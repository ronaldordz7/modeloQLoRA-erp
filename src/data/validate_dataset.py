
import json
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
DATA = BASE / "data" / "processed"

EXPECTED = {"train": 35, "validation": 7, "test": 7}

all_records = []
errors = []

for split, expected in EXPECTED.items():
    path = DATA / f"{split}_xiyansql.jsonl"

    with path.open(encoding="utf-8") as file:
        records = [json.loads(line) for line in file if line.strip()]

    if len(records) != expected:
        errors.append(f"{split}: cantidad incorrecta")

    for record in records:
        record_id = record.get("id")
        if not record_id:
            errors.append(f"{split}: identificador vacío")

        if record.get("split") != split:
            errors.append(f"{record_id}: split incorrecto")

        if not record.get("prompt", "").strip():
            errors.append(f"{record_id}: prompt vacío")

        if not record.get("response", "").strip():
            errors.append(f"{record_id}: response vacío")

        if not record.get("db_schema", "").strip():
            errors.append(f"{record_id}: db_schema vacío")

        all_records.append(record)

ids = Counter(record["id"] for record in all_records)

for record_id, count in ids.items():
    if count > 1:
        errors.append(f"ID duplicado: {record_id}")

# Verificación de grupos de separación
groups = {}
for record in all_records:
    group = record.get("metadata", {}).get("leakage_group")
    if group is None:
        errors.append(f"{record['id']}: falta leakage_group")
        continue

    groups.setdefault(group, set()).add(record["split"])

for group, splits in groups.items():
    if len(splits) > 1:
        errors.append(f"Grupo {group} aparece en {splits}")

print("Registros:", len(all_records))
print("IDs únicos:", len(ids))
print("Grupos:", len(groups))

if errors:
    for error in errors:
        print("ERROR:", error)
    raise SystemExit(1)

print("VALIDACIÓN DATASET: OK")
