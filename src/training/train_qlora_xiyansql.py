
import argparse
import gc
import json
import math
import os
import re
import sys
from pathlib import Path

import torch
import yaml
from dotenv import load_dotenv
from peft import (
    LoraConfig,
    get_peft_model,
    prepare_model_for_kbit_training,
)
from torch.optim import AdamW
from transformers import (
    AutoModelForCausalLM,
    BitsAndBytesConfig,
)

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from data.prepare_training_data import (
    MAX_LENGTH,
    MODEL_ID,
    load_split,
    tokenizer,
)
from training.dynamic_sql_collator import DynamicSQLCollator


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--mode",
        choices=["smoke", "full"],
        required=True,
    )
    parser.add_argument(
        "--config", required=True,
        help="Configuración explícita del experimento (rutas/versiones)",
    )
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")

    config_path = (ROOT / args.config).resolve()
    if not config_path.is_relative_to(ROOT):
        raise ValueError("La configuración debe estar dentro del proyecto")
    with config_path.open(encoding="utf-8") as f:
        config = yaml.safe_load(f)
    experiment_id = config["experiment"]["id"]
    if not re.fullmatch(r"[a-z0-9_]+", experiment_id):
        raise ValueError("experiment.id debe usar a-z, 0-9 y guiones bajos")
    if config["model"]["id"] != MODEL_ID:
        raise ValueError("MODEL_ID del tokenizer distinto al de la configuración")
    if config["model"]["max_length"] != MAX_LENGTH:
        raise ValueError("max_length distinto al usado por el tokenizador")

    dataset = config["dataset"]
    paths = {}
    for split in ("train", "validation"):
        path = (ROOT / config["paths"][split]).resolve()
        if not path.is_relative_to(ROOT / "data" / "processed"):
            raise ValueError(f"{split}: debe proceder de data/processed")
        paths[split] = path

    output_dir = ROOT / "outputs" / "adapters" / f"{experiment_id}_{args.mode}"
    metrics_path = ROOT / "outputs" / "metrics" / f"{experiment_id}_{args.mode}.json"
    if output_dir.exists() or metrics_path.exists():
        raise FileExistsError(
            "El experimento ya tiene salida. No se sobrescribirá: "
            f"{output_dir} / {metrics_path}"
        )

    tc = config["training"]
    lc = config["lora"]

    torch.manual_seed(tc["seed"])
    torch.cuda.manual_seed_all(tc["seed"])

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA no disponible")

    if not torch.cuda.is_bf16_supported():
        raise RuntimeError("BF16 no disponible")

    if tc["per_device_train_batch_size"] != 1:
        raise ValueError("Este script utiliza batch físico 1")

    accumulation = tc["gradient_accumulation_steps"]
    if accumulation < 1:
        raise ValueError("gradient_accumulation_steps inválido")

    print("=== ENTRENAMIENTO QLORA ===")
    print("Modo:", args.mode)
    print("Experimento:", experiment_id)
    print("Dataset:", dataset["id"])
    print("Config:", config_path.relative_to(ROOT))
    print("Train:", paths["train"].relative_to(ROOT))
    print("Validation:", paths["validation"].relative_to(ROOT))

    train_data = load_split(
        "train", paths["train"], dataset["contract_version"]
    )
    validation_data = load_split(
        "validation", paths["validation"], dataset["contract_version"]
    )
    if len(train_data) != dataset["train_examples"]:
        raise ValueError("Número inesperado de ejemplos train")
    if len(validation_data) != dataset["validation_examples"]:
        raise ValueError("Número inesperado de ejemplos validation")
    print("Registros verificados:", len(train_data), "+", len(validation_data))

    if args.mode == "smoke":
        train_data = train_data[:8]
        epochs = 1
    else:
        epochs = tc["num_train_epochs"]

    collator = DynamicSQLCollator(tokenizer.pad_token_id)

    quant_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.bfloat16,
    )

    model = AutoModelForCausalLM.from_pretrained(
        config["model"]["id"],
        cache_dir=os.environ["HF_HUB_CACHE"],
        local_files_only=True,
        quantization_config=quant_config,
        device_map={"": 0},
        dtype=torch.bfloat16,
        low_cpu_mem_usage=True,
    )

    model.config.use_cache = False

    model = prepare_model_for_kbit_training(
        model,
        use_gradient_checkpointing=tc["gradient_checkpointing"],
    )

    lora_config = LoraConfig(
        r=lc["r"],
        lora_alpha=lc["alpha"],
        lora_dropout=lc["dropout"],
        target_modules=lc["target_modules"],
        bias="none",
        task_type="CAUSAL_LM",
    )

    model = get_peft_model(model, lora_config)
    model.print_trainable_parameters()

    optimizer = AdamW(
        (p for p in model.parameters() if p.requires_grad),
        lr=tc["learning_rate"],
    )

    def make_batch(example):
        batch = collator([example])
        return {
            key: value.to("cuda:0")
            for key, value in batch.items()
        }

    global_step = 0
    losses = []
    optimizer.zero_grad(set_to_none=True)

    model.train()
    torch.cuda.reset_peak_memory_stats()

    for epoch in range(epochs):
        generator = torch.Generator().manual_seed(
            tc["seed"] + epoch
        )
        order = torch.randperm(
            len(train_data), generator=generator
        ).tolist()

        for start in range(0, len(order), accumulation):
            group = order[start:start + accumulation]
            optimizer.zero_grad(set_to_none=True)

            group_loss = 0.0

            for idx in group:
                batch = make_batch(train_data[idx])

                outputs = model(**batch)
                loss = outputs.loss

                if not torch.isfinite(loss):
                    raise RuntimeError("Loss no finita")

                group_loss += loss.detach().item()
                (loss / len(group)).backward()

                del batch, outputs, loss

            optimizer.step()
            global_step += 1

            mean_loss = group_loss / len(group)
            losses.append(mean_loss)

            peak = (
                torch.cuda.max_memory_allocated()
                / 1024**3
            )

            print(
                f"Epoch {epoch + 1} | "
                f"Step {global_step} | "
                f"Loss {mean_loss:.4f} | "
                f"VRAM pico {peak:.2f} GiB",
                flush=True,
            )

    metrics = {
        "experiment_id": experiment_id,
        "dataset_id": dataset["id"],
        "dataset_contract_version": dataset["contract_version"],
        "train_examples_available": len(train_data) if args.mode == "full" else dataset["train_examples"],
        "train_examples_used": len(train_data),
        "validation_examples": len(validation_data),
        "config_path": str(config_path.relative_to(ROOT)),
        "mode": args.mode,
        "optimizer_steps": global_step,
        "train_loss_mean": sum(losses) / len(losses),
        "peak_vram_gib": (
            torch.cuda.max_memory_allocated() / 1024**3
        ),
        "validation_loss": None,
    }

    if args.mode == "full":
        model.eval()

        val_losses = []
        with torch.inference_mode():
            for example in validation_data:
                batch = make_batch(example)
                outputs = model(**batch)
                val_losses.append(outputs.loss.item())
                del batch, outputs

        metrics["validation_loss"] = (
            sum(val_losses) / len(val_losses)
        )

    output_dir.mkdir(parents=True, exist_ok=False)
    model.save_pretrained(output_dir)
    tokenizer.save_pretrained(output_dir)

    metrics_path.parent.mkdir(parents=True, exist_ok=True)
    with metrics_path.open("x", encoding="utf-8") as f:
        json.dump(metrics, f, indent=2)

    print("\n=== RESULTADOS ===")
    print(json.dumps(metrics, indent=2))
    print("Adaptador guardado en:", output_dir)

    del model, optimizer
    gc.collect()
    torch.cuda.empty_cache()


if __name__ == "__main__":
    main()
