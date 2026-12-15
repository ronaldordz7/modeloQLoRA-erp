
import gc
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import torch
from dotenv import load_dotenv
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    BitsAndBytesConfig,
)

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

MODEL_ID = os.getenv(
    "MODEL_ID",
    "XGenerationLab/XiYanSQL-QwenCoder-7B-2504",
)
CACHE_DIR = os.getenv("HF_HUB_CACHE")
MAX_NEW_TOKENS = 384

VALIDATION = (
    ROOT / "data/raw/xiyansql_v1.6.3/"
    "splits/validation_7_frozen.jsonl"
)

OUTPUT_DIR = ROOT / "outputs/metrics"

# Preguntas equivalentes al contrato JSON congelado.
QUESTIONS = {
    "LB-GOLD-0008": (
        "¿Cuántos pedidos de venta se registraron "
        "durante septiembre de 2026?"
    ),
    "LB-GOLD-0039": (
        "¿Cuántos asientos contables tienen fecha "
        "contable en septiembre de 2026?"
    ),
    "LB-GOLD-0026": (
        "Muestra por cada insumo su identificador, "
        "nombre, unidad de medida y suma de cantidades "
        "recibidas registradas en ítems de órdenes de "
        "compra. Ordena de mayor a menor, con totales "
        "nulos al final. No conviertas NULL en cero."
    ),
    "LB-GOLD-0027": (
        "Lista los ítems de órdenes de compra cuya "
        "cantidad recibida está registrada y difiere "
        "de la cantidad solicitada. Muestra identificador "
        "del ítem, identificador y nombre del insumo, "
        "cantidades solicitada y recibida, y diferencia "
        "solicitada menos recibida. Ordena por diferencia "
        "descendente."
    ),
    "LB-GOLD-0046": (
        "Compara en una sola fila el total facturado "
        "en ventas emitidas durante septiembre de 2026 "
        "y el total de cobros de ventas recibidos durante "
        "el mismo mes. Usa las fechas de emisión y cobro "
        "respectivamente. Devuelve cero si no hay registros."
    ),
    "LB-GOLD-0047": (
        "Compara en una sola fila el total facturado "
        "en compras emitidas durante septiembre de 2026 "
        "y el total pagado por compras durante el mismo "
        "mes. Usa las fechas de emisión y pago "
        "respectivamente. Devuelve cero si no hay registros."
    ),
    "LB-GOLD-0003": (
        "Lista los insumos cuyo stock actual sea menor "
        "o igual al stock mínimo configurado. Muestra "
        "identificador, nombre, unidad de medida, stock "
        "actual y mínimo. Ordena por stock actual ascendente."
    ),
}

# Plantilla de inferencia publicada por XiYanSQL.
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


def normalize_sql(sql):
    sql = sql.strip().rstrip(";")
    return re.sub(r"\s+", " ", sql).casefold()


def clean_sql(text):
    text = text.strip()
    if text.startswith("```sql"):
        text = text[6:].strip()
    elif text.startswith("```"):
        text = text[3:].strip()
    return text.split("```", 1)[0].strip()


def main():
    with VALIDATION.open(encoding="utf-8") as file:
        records = [
            json.loads(line)
            for line in file
            if line.strip()
        ]

    ids = [record["id"] for record in records]

    assert len(records) == 7
    assert len(set(ids)) == 7
    assert set(ids) == set(QUESTIONS)
    assert all(r["dialect"] == "PostgreSQL" for r in records)

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA no disponible")

    print("=== PRUEBA A/B XIYANSQL BASE ===")
    print("Casos:", len(records))
    print("Modelo:", MODEL_ID)

    tokenizer = AutoTokenizer.from_pretrained(
        MODEL_ID,
        cache_dir=CACHE_DIR,
        local_files_only=True,
    )

    quantization = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.bfloat16,
    )

    model = AutoModelForCausalLM.from_pretrained(
        MODEL_ID,
        cache_dir=CACHE_DIR,
        local_files_only=True,
        quantization_config=quantization,
        device_map={"": 0},
        dtype=torch.bfloat16,
    )
    model.eval()

    pad_id = tokenizer.pad_token_id
    if pad_id is None:
        pad_id = tokenizer.eos_token_id

    @torch.inference_mode()
    def generate(question, record, max_tokens=MAX_NEW_TOKENS):
        prompt = PROMPT_TEMPLATE.format(
            dialect=record["dialect"],
            question=question,
            db_schema=record["db_schema"],
            evidence=record["evidence"],
        )

        rendered = tokenizer.apply_chat_template(
            [{"role": "user", "content": prompt}],
            tokenize=False,
            add_generation_prompt=True,
        )

        inputs = tokenizer(
            rendered,
            return_tensors="pt",
        ).to("cuda:0")

        input_count = inputs["input_ids"].shape[1]

        torch.cuda.synchronize()
        start = time.perf_counter()

        output = model.generate(
            **inputs,
            max_new_tokens=max_tokens,
            do_sample=False,
            num_beams=1,
            pad_token_id=pad_id,
            eos_token_id=tokenizer.eos_token_id,
        )

        torch.cuda.synchronize()
        elapsed = time.perf_counter() - start

        generated = output[0][input_count:]
        raw = tokenizer.decode(
            generated,
            skip_special_tokens=True,
        )

        result = {
            "sql": clean_sql(raw),
            "raw_response": raw,
            "input_tokens": int(input_count),
            "output_tokens": int(len(generated)),
            "latency_seconds": round(elapsed, 3),
            "possibly_truncated": (
                len(generated) >= max_tokens
            ),
        }

        del inputs, output, generated
        return result

    # Calentamiento independiente del conjunto Gold.
    print("\nCalentando GPU...")
    generate(
        "Devuelve una consulta SQL que seleccione el número 1.",
        {
            "dialect": "PostgreSQL",
            "db_schema": "No tables required.",
            "evidence": "Use SELECT 1.",
        },
        max_tokens=12,
    )

    results = []
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )
    output_path = OUTPUT_DIR / f"ab_base_v1.6.3_{stamp}.json"

    for index, record in enumerate(records):
        case_id = record["id"]
        natural = QUESTIONS[case_id]

        structured = json.dumps(
            record["request"],
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )

        result = {
            "id": case_id,
            "domain": record["metadata"]["domain"],
            "difficulty": record["metadata"]["difficulty"],
            "natural_question": natural,
            "structured_request": structured,
            "gold_sql": record["sql"],
        }

        # Alternamos el orden para reducir sesgos de calentamiento.
        modes = (
            ["A", "B"] if index % 2 == 0
            else ["B", "A"]
        )

        for mode in modes:
            question = natural if mode == "A" else structured

            print(f"\n{case_id} | Modo {mode}", flush=True)
            candidate = generate(question, record)

            candidate["text_match"] = (
                normalize_sql(candidate["sql"])
                == normalize_sql(record["sql"])
            )

            result[mode] = candidate

            print(
                f"Tiempo: {candidate['latency_seconds']} s | "
                f"Tokens: {candidate['input_tokens']} entrada, "
                f"{candidate['output_tokens']} salida"
            )
            print("SQL:", candidate["sql"], flush=True)

        results.append(result)

        # Guardado incremental para no perder resultados.
        output_path.write_text(
            json.dumps(
                {
                    "model": MODEL_ID,
                    "dataset": "v1.6.3-validation",
                    "generation": {
                        "do_sample": False,
                        "max_new_tokens": MAX_NEW_TOKENS,
                    },
                    "results": results,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

    print("\n=== RESUMEN ===")

    for mode, label in [("A", "Natural"), ("B", "JSON")]:
        matches = sum(r[mode]["text_match"] for r in results)
        mean_time = sum(
            r[mode]["latency_seconds"] for r in results
        ) / len(results)

        print(
            f"{label}: coincidencia textual {matches}/7 | "
            f"latencia media {mean_time:.2f} s"
        )

    print("\nResultados guardados:", output_path)
    print("Ejecución PostgreSQL: pendiente")

    del model
    gc.collect()
    torch.cuda.empty_cache()


if __name__ == "__main__":
    main()
