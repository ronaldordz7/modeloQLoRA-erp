
import argparse
import json
import os
import yaml
from pathlib import Path

from dotenv import load_dotenv
from transformers import AutoTokenizer

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

MODEL_ID = os.getenv(
    "MODEL_ID",
    "XGenerationLab/XiYanSQL-QwenCoder-7B-2504",
)
CACHE_DIR = os.getenv("HF_HUB_CACHE")

MAX_LENGTH = 1024

tokenizer = AutoTokenizer.from_pretrained(
    MODEL_ID,
    cache_dir=CACHE_DIR,
    local_files_only=True,
)

if tokenizer.pad_token_id is None:
    tokenizer.pad_token = tokenizer.eos_token


def prepare_example(record):
    messages = record["messages"]

    if (
        len(messages) != 2
        or messages[0]["role"] != "user"
        or messages[1]["role"] != "assistant"
    ):
        raise ValueError(
            f"Formato de mensajes inválido: {record['id']}"
        )

    # Prompt con apertura del turno del asistente.
    prompt_text = tokenizer.apply_chat_template(
        [messages[0]],
        tokenize=False,
        add_generation_prompt=True,
    )

    # Conversación completa, incluida la respuesta SQL.
    full_text = tokenizer.apply_chat_template(
        messages,
        tokenize=False,
        add_generation_prompt=False,
    )

    prompt_ids = tokenizer(
        prompt_text,
        add_special_tokens=False,
    )["input_ids"]

    full_ids = tokenizer(
        full_text,
        add_special_tokens=False,
    )["input_ids"]

    if full_ids[:len(prompt_ids)] != prompt_ids:
        raise ValueError(
            f"El prompt no coincide con la secuencia: {record['id']}"
        )

    if len(full_ids) > MAX_LENGTH:
        raise ValueError(
            f"Ejemplo {record['id']} supera {MAX_LENGTH} tokens: "
            f"{len(full_ids)}"
        )

    labels = (
        [-100] * len(prompt_ids)
        + full_ids[len(prompt_ids):]
    )

    if not any(label != -100 for label in labels):
        raise ValueError(
            f"No existen tokens supervisados: {record['id']}"
        )

    return {
        "input_ids": full_ids,
        "attention_mask": [1] * len(full_ids),
        "labels": labels,
    }


def load_split(split, path, expected_contract_version=None):
    """Prepara una partición indicada explícitamente (sin rutas implícitas a v1.2)."""
    path = Path(path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Partición no encontrada: {path}")

    with path.open(encoding="utf-8") as file:
        records = [
            json.loads(line)
            for line in file
            if line.strip()
        ]

    ids = [record["id"] for record in records]
    if len(ids) != len(set(ids)):
        raise ValueError(f"Identificadores duplicados en {path}")
    if expected_contract_version is not None:
        for record in records:
            if record.get("contract_version") != expected_contract_version:
                raise ValueError(
                    f"Contrato inesperado: {record['id']} en {path}"
                )
    return [prepare_example(record) for record in records]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    args = parser.parse_args()
    config_path = (ROOT / args.config).resolve()
    if not config_path.is_relative_to(ROOT):
        raise ValueError("La configuración debe estar dentro del proyecto")
    with config_path.open(encoding="utf-8") as stream:
        config = yaml.safe_load(stream)
    for split in ("train", "validation"):
        path = (ROOT / config["paths"][split]).resolve()
        examples = load_split(
            split, path, config["dataset"]["contract_version"]
        )
        lengths = [len(ex["input_ids"]) for ex in examples]

        print(f"\n=== {split.upper()} ===")
        print("Ejemplos:", len(examples))
        print("Tokens mínimos:", min(lengths))
        print("Tokens máximos:", max(lengths))
        print("Tokens promedio:", round(sum(lengths) / len(lengths), 2))

    print("\nPREPARACIÓN DE DATOS: OK")
