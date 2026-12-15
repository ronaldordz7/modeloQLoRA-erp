"""Prepare a versioned JSON-to-SQL SFT dataset (v1.6.3, request contract 1.0).

Default: validate train and frozen validation (no files written).
--build: create versioned train/validation chat-message JSONL only if checks pass.
Does not read test, modify raw Gold, or migrate the unapproved contract v1.1.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from transformers import AutoTokenizer

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/raw/xiyansql_v1.6.3/splits"
DEST = ROOT / "data/processed/v1.6.3_json_v1.0"
SPLITS = {
    "train": ("train_100.jsonl", 100),
    "validation": ("validation_7_frozen.jsonl", 7),
}
EXPECTED_TRAIN_SHA256 = "5481ea1bb5d20d0db8fc00c6618a96549b28bd19c15b66df31244843a32000c1"
MAX_LENGTH = 1024

# Same user-prompt template and canonical JSON serialization as A/B mode B.
PROMPT_TEMPLATE = """你是一名{dialect}专家，现在需要阅读并理解下面的〖数据库schema〗描述，以及可能用到的〖参考信息〗，并运用{dialect}知识生成sql语句回答〖用户问题〗。
〖用户问题〗
{question}

〖数据库schema〗
{db_schema}

〖参考信息〗
{evidence}

〖用户问题〗
{question}

```sql"""


def read_jsonl(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def build_messages(record):
    required = {"id", "dialect", "request", "db_schema", "evidence", "sql", "metadata"}
    missing = required - record.keys()
    if missing:
        raise ValueError(f"{record.get('id', '?')}: faltan campos {sorted(missing)}")
    if not isinstance(record["request"], dict):
        raise ValueError(f"{record['id']}: request debe ser JSON objeto")
    if record["dialect"] != "PostgreSQL":
        raise ValueError(f"{record['id']}: dialecto inesperado")
    if record["metadata"].get("contract_version") != "1.0":
        raise ValueError(f"{record['id']}: contrato no es 1.0")
    for key in ("db_schema", "evidence", "sql"):
        if not isinstance(record[key], str) or not record[key].strip():
            raise ValueError(f"{record['id']}: {key} no es texto no vacío")
    request_text = json.dumps(
        record["request"], ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    prompt = PROMPT_TEMPLATE.format(
        dialect=record["dialect"], question=request_text,
        db_schema=record["db_schema"], evidence=record["evidence"],
    )
    return {
        "id": record["id"],
        "dialect": record["dialect"],
        "contract_version": "1.0",
        "messages": [
            {"role": "user", "content": prompt},
            {"role": "assistant", "content": record["sql"].strip()},
        ],
    }


def token_length_and_mask_check(item, tokenizer):
    messages = item["messages"]
    prompt = tokenizer.apply_chat_template(
        messages[:1], tokenize=False, add_generation_prompt=True
    )
    full = tokenizer.apply_chat_template(
        messages, tokenize=False, add_generation_prompt=False
    )
    prompt_ids = tokenizer(prompt, add_special_tokens=False)["input_ids"]
    full_ids = tokenizer(full, add_special_tokens=False)["input_ids"]
    if full_ids[: len(prompt_ids)] != prompt_ids:
        raise ValueError(f"{item['id']}: el prompt no es prefijo del chat completo")
    if len(full_ids) == len(prompt_ids):
        raise ValueError(f"{item['id']}: no hay tokens supervisados")
    return len(full_ids)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true", help="Escribir los JSONL validados sin sobrescribir")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    model_id = os.getenv("MODEL_ID", "XGenerationLab/XiYanSQL-QwenCoder-7B-2504")
    train_hash = hashlib.sha256((RAW / SPLITS["train"][0]).read_bytes()).hexdigest()
    if train_hash != EXPECTED_TRAIN_SHA256:
        raise SystemExit(f"ERROR: hash de train_100 inesperado: {train_hash}")

    tokenizer = AutoTokenizer.from_pretrained(
        model_id,
        cache_dir=os.getenv("HF_HUB_CACHE") or None,
        local_files_only=True,
    )
    outputs = {}
    source_records = {}
    issues = []

    print("=== PREFLIGHT JSON → XiYanSQL v1.6.3 (contrato 1.0) ===")
    print("Modelo:", model_id)
    print("SHA256 train:", train_hash)
    for split, (filename, expected_n) in SPLITS.items():
        records = read_jsonl(RAW / filename)
        if len(records) != expected_n:
            raise ValueError(f"{split}: {len(records)} registros, esperados {expected_n}")
        ids = [r["id"] for r in records]
        if len(ids) != len(set(ids)):
            raise ValueError(f"{split}: IDs duplicados")
        if any(r["metadata"].get("split") != split for r in records):
            raise ValueError(f"{split}: metadata.split inconsistente")
        items = [build_messages(r) for r in records]
        lengths = []
        for item in items:
            n = token_length_and_mask_check(item, tokenizer)
            lengths.append(n)
            if n > MAX_LENGTH:
                issues.append((split, item["id"], n))
        source_records[split] = records
        outputs[split] = items
        print(f"{split}: {len(items)} ejemplos | tokens mín={min(lengths)} máx={max(lengths)} promedio={sum(lengths)/len(lengths):.1f}")

    for field in ("id", "source_case_id", "template_id", "leakage_group"):
        groups = []
        for split in SPLITS:
            groups.append({
                (r["id"] if field == "id" else r["metadata"].get(field))
                for r in source_records[split]
            } - {None})
        if groups[0] & groups[1]:
            raise ValueError(f"Fuga entre train/validation en campo {field}")

    if issues:
        print("ERROR: ejemplos que superan max_length=1024 (no se truncó nada):")
        for split, case_id, n in issues:
            print(f"  {split} {case_id}: {n} tokens")
        raise SystemExit(2)

    if not args.build:
        print("PREFLIGHT: OK. Vista previa; no se escribió ningún archivo.")
        return

    target_paths = {s: DEST / f"{s}_xiyansql.jsonl" for s in SPLITS}
    existing = [str(p) for p in target_paths.values() if p.exists()]
    if existing:
        raise SystemExit(f"ERROR: archivos existentes; no se sobrescribe: {existing}")
    DEST.mkdir(parents=True, exist_ok=True)
    for split, path in target_paths.items():
        with path.open("x", encoding="utf-8") as stream:
            for row in outputs[split]:
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
        print("Creado:", path.relative_to(ROOT))
    print("BUILD: OK. Los Gold originales permanecen intactos; test no fue leído.")


if __name__ == "__main__":
    main()
