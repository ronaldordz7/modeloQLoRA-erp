
import os

import torch
from dotenv import load_dotenv
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    BitsAndBytesConfig,
)

load_dotenv()

MODEL_ID = os.environ["MODEL_ID"]
CACHE_DIR = os.environ["HF_HUB_CACHE"]

quantization_config = BitsAndBytesConfig(
    load_in_4bit=True,
    bnb_4bit_quant_type="nf4",
    bnb_4bit_use_double_quant=True,
    bnb_4bit_compute_dtype=torch.bfloat16,
)

print("Cargando tokenizer...")

tokenizer = AutoTokenizer.from_pretrained(
    MODEL_ID,
    cache_dir=CACHE_DIR,
    local_files_only=True,
)

print("Cargando XiYanSQL en 4 bits...")

model = AutoModelForCausalLM.from_pretrained(
    MODEL_ID,
    cache_dir=CACHE_DIR,
    local_files_only=True,
    quantization_config=quantization_config,
    device_map={"": 0},
    dtype=torch.bfloat16,
    low_cpu_mem_usage=True,
)

model.eval()

print("\n=== RESULTADO ===")
print("Modelo:", MODEL_ID)
print("CUDA:", torch.cuda.is_available())
print("Dispositivo:", next(model.parameters()).device)
print("Cuantización:", "NF4 4-bit")
print(
    "VRAM reservada:",
    round(torch.cuda.memory_reserved() / 1024**3, 2),
    "GiB",
)
print("Carga finalizada correctamente.")
