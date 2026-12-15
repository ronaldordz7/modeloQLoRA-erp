#!/usr/bin/env python3
"""Entrenador QLoRA v2 (NUEVO; el entrenador histórico train_qlora_xiyansql.py no se modifica).

Diferencias respecto al histórico, todas controladas por configuración:
- training.lr_scheduler: constant | linear | cosine; training.warmup_ratio; training.max_grad_norm (null = sin recorte);
  training.weight_decay (por defecto 0.01, igual que torch.optim.AdamW en el histórico).
- Validación opcional y SOLO diagnóstica: la selección de configuraciones se hará en dev_v2, nunca con los 7 casos
  históricos (paths.validation debe ser null o el reporte la marca como no utilizable para selección).
- --seed para repetir con varias semillas sin editar la configuración.
- --mode plan: valida configuración y datos y muestra pasos, warmup y parámetros LoRA SIN cargar modelo ni tokenizer.

  ./venvQLoRA/bin/python src/training/train_qlora_xiyansql_v2.py --config configs/qlora_v20_A0_qv_constant.yaml --mode plan
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import re
import resource
import subprocess
import sys
import threading
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from training.memory_utils_v2 import masked_lm_loss  # noqa: E402
from training.schedule_utils_v2 import (  # noqa: E402
    SCHEDULERS, build_scheduler, count_optimizer_steps, lora_trainable_params, lr_factor, optimizer_step,
    warmup_steps,
)

FORBIDDEN = ("test_7_frozen", "legacy_test_7_frozen", "test_xiyansql")


def smoke_subset(data: list, train_path: Path) -> list:
    """Los 8 ejemplos congelados en audits/training_v20/smoke_selection_v1.json (verifica hash y longitudes)."""
    import hashlib
    sel_path = ROOT / "audits/training_v20/smoke_selection_v1.json"
    if not sel_path.exists():
        raise SystemExit("Falta la selección congelada: smoke_protocol_v20.py --step select")
    sel = json.loads(sel_path.read_text(encoding="utf-8"))
    if sel["train_sha256"] != hashlib.sha256(train_path.read_bytes()).hexdigest():
        raise SystemExit("El TRAIN no coincide con el de la selección congelada")
    picked = [data[i] for i in sel["indices"]]
    if [len(ex["input_ids"]) for ex in picked] != sel["tokens"]:
        raise SystemExit("Las longitudes tokenizadas no coinciden con la selección congelada")
    return picked


def read_meminfo() -> dict | None:
    """RAM disponible y swap usada de WSL2 en GiB (/proc/meminfo); None si no se puede leer."""
    try:
        kv = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, v = line.split(":", 1)
            kv[k] = int(v.split()[0]) / 1024 ** 2  # kB -> GiB
        return {"disponible": kv["MemAvailable"], "swap_usada": kv["SwapTotal"] - kv["SwapFree"]}
    except Exception:
        return None


def ram_preflight(policy_path: Path | None = None) -> float | None:
    """Control G7 v2: no arranca si la RAM disponible es menor que el mínimo de la política."""
    pol = yaml.safe_load((policy_path or ROOT / "configs/g7_memory_policy_v2.yaml").read_text(encoding="utf-8"))
    minimo = pol["ram"]["minimo_disponible_al_inicio_gib"]
    info = read_meminfo()
    if info is None:
        raise SystemExit("No se puede leer /proc/meminfo; G7 v2 exige controlar la RAM")
    if info["disponible"] < minimo:
        raise SystemExit(f"RAM disponible {info['disponible']:.2f} GiB < mínimo {minimo} GiB (G7 v2); no se arranca")
    return info["disponible"]


class NvidiaSmiSampler:
    """Muestrea memory.used de nvidia-smi cada 0,5 s (VRAM dedicada vista por el controlador) y, desde la política
    G7 v2, la RAM disponible mínima y la swap usada máxima de WSL2."""

    def __init__(self, every: float = 0.5):
        self.every, self.peak, self.total, self._stop = every, None, None, threading.Event()
        self.ram_min, self.swap_max = None, None

    def _read(self):
        try:
            out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=5).stdout.split(",")
            return int(out[0]), int(out[1])
        except Exception:
            return None

    def _loop(self):
        while not self._stop.is_set():
            r = self._read()
            if r:
                self.peak = max(self.peak or 0, r[0])
                self.total = r[1]
            m = read_meminfo()
            if m:
                self.ram_min = m["disponible"] if self.ram_min is None else min(self.ram_min, m["disponible"])
                self.swap_max = max(self.swap_max or 0.0, m["swap_usada"])
            self._stop.wait(self.every)

    def start(self):
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()
        return self

    def stop(self):
        self._stop.set()
        self._t.join(timeout=10)
        return self.peak, self.total


def runtime_versions() -> dict:
    import importlib.metadata as md
    out = {}
    for pkg in ("torch", "transformers", "peft", "bitsandbytes"):
        try:
            out[pkg] = md.version(pkg)
        except md.PackageNotFoundError:
            out[pkg] = None
    try:
        out["driver"] = subprocess.run(["nvidia-smi", "--query-gpu=driver_version,name", "--format=csv,noheader"],
                                       capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:
        out["driver"] = None
    return out


def load_config(path: str) -> dict:
    p = (ROOT / path).resolve()
    if not p.is_relative_to(ROOT):
        raise ValueError("La configuración debe estar dentro del proyecto")
    cfg = yaml.safe_load(p.read_text(encoding="utf-8"))
    tc = cfg["training"]
    if not re.fullmatch(r"[a-z0-9_]+", cfg["experiment"]["id"]):
        raise ValueError("experiment.id inválido")
    if tc.get("lr_scheduler", "constant") not in SCHEDULERS:
        raise ValueError("lr_scheduler inválido")
    if tc["per_device_train_batch_size"] != 1:
        raise ValueError("Este entrenador usa batch físico 1")
    for key in ("train", "validation"):
        v = cfg["paths"].get(key)
        if v and any(t in v for t in FORBIDDEN):
            raise ValueError("Ruta prohibida (test congelado)")
    if cfg["paths"].get("validation") and not cfg.get("evaluation", {}).get("validacion_solo_diagnostico"):
        raise ValueError("La validación histórica solo puede usarse como diagnóstico explícito")
    return cfg


def plan(cfg: dict, seed: int) -> dict:
    tc, lc = cfg["training"], cfg["lora"]
    train = ROOT / cfg["paths"]["train"]
    n = sum(1 for line in train.read_text(encoding="utf-8").splitlines() if line.strip())
    if n != cfg["dataset"]["train_examples"]:
        raise ValueError(f"Registros de entrenamiento: {n} != {cfg['dataset']['train_examples']}")
    total = count_optimizer_steps(n, tc["gradient_accumulation_steps"], tc["num_train_epochs"])
    nw = warmup_steps(total, tc.get("warmup_ratio", 0.0))
    kind = tc.get("lr_scheduler", "constant")
    preview = {s: round(tc["learning_rate"] * lr_factor(s, kind, nw, total), 10)
               for s in sorted({0, max(0, nw - 1), nw, total // 2, total - 1})}
    return {"experimento": cfg["experiment"]["id"], "semilla": seed, "registros": n, "pasos_optimizador": total,
            "warmup_pasos": nw, "scheduler": kind, "lr_por_paso_muestra": preview,
            "max_grad_norm": tc.get("max_grad_norm"), "weight_decay": tc.get("weight_decay", 0.01),
            "lora": {"r": lc["r"], "alpha": lc["alpha"], "modulos": lc["target_modules"],
                     "parametros_entrenables_estimados": lora_trainable_params(lc["r"], lc["target_modules"])},
            "validacion": cfg["paths"].get("validation") or "ninguna (selección en dev_v2)"}


def train(cfg: dict, mode: str, seed: int, config_path: str):
    """Punto único de entrada a la GPU. --mode full pasa SIEMPRE por la compuerta G1–G7 evaluada en vivo, antes de
    importar torch o cargar pesos; no existe variable de entorno, flag ni parámetro que lo omita."""
    if mode not in ("smoke", "full", "exploratorio"):
        raise ValueError(f"Modo no entrenable: {mode}")
    gate_record = None
    if mode == "full":
        from training.full_training_guard import check as full_training_check
        gate_record = full_training_check(config_path, seed)  # lanza FullTrainingRefused si no está autorizado
    elif mode == "exploratorio":  # camino NO_CERTIFICADO aislado; nunca para la rejilla ni para selección certificada
        from training.exploratory_training_v20 import check as exploratory_check
        gate_record = exploratory_check(cfg, config_path, seed)  # lanza ExploratoryRefused
    return _run_training(cfg, mode, seed, config_path, gate_record)


def _run_training(cfg: dict, mode: str, seed: int, config_path: str, gate_record: dict | None):
    if mode == "full" and not (gate_record and gate_record.get("autorizado")):
        raise RuntimeError("Entrenamiento completo sin autorización de la compuerta")
    if mode == "exploratorio" and not (gate_record and gate_record.get("certificacion") == "NO_CERTIFICADA"
                                       and gate_record.get("receta_igual_v17")):
        raise RuntimeError("Entrenamiento exploratorio sin la comprobación NO_CERTIFICADA")
    import torch
    from dotenv import load_dotenv
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from transformers import AutoModelForCausalLM, BitsAndBytesConfig
    from data.prepare_training_data import MAX_LENGTH, MODEL_ID, load_split, tokenizer
    from training.dynamic_sql_collator import DynamicSQLCollator

    load_dotenv(ROOT / ".env")
    tc, lc, ds = cfg["training"], cfg["lora"], cfg["dataset"]
    if cfg["model"]["id"] != MODEL_ID or cfg["model"]["max_length"] != MAX_LENGTH:
        raise ValueError("Modelo o max_length distintos del tokenizador")
    exp_id = f"{cfg['experiment']['id']}_s{seed}"
    out_root = ROOT / "outputs/exploratory_v20" if mode == "exploratorio" else ROOT / "outputs"
    out_dir = out_root / "adapters" / f"{exp_id}_{mode}"
    metrics_path = out_root / "metrics" / f"{exp_id}_{mode}.json"
    if out_dir.exists() or metrics_path.exists():
        raise FileExistsError("El experimento ya tiene salida; no se sobrescribe")
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise RuntimeError("CUDA con BF16 requerido")
    ram_start = ram_preflight()
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)
    data = load_split("train", ROOT / cfg["paths"]["train"], ds["contract_version"])
    if len(data) != ds["train_examples"]:
        raise ValueError("Número inesperado de ejemplos")
    epochs = tc["num_train_epochs"]
    if mode == "smoke":  # peor caso de memoria: los 8 ejemplos más largos CONGELADOS por smoke_protocol_v20.py
        data, epochs = smoke_subset(data, ROOT / cfg["paths"]["train"]), 1
    collator = DynamicSQLCollator(tokenizer.pad_token_id)
    quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
                               bnb_4bit_compute_dtype=torch.bfloat16)
    model = AutoModelForCausalLM.from_pretrained(cfg["model"]["id"], cache_dir=os.environ["HF_HUB_CACHE"],
                                                 local_files_only=True, quantization_config=quant,
                                                 device_map={"": 0}, dtype=torch.bfloat16, low_cpu_mem_usage=True)
    model.config.use_cache = False
    model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=tc["gradient_checkpointing"])
    model = get_peft_model(model, LoraConfig(r=lc["r"], lora_alpha=lc["alpha"], lora_dropout=lc["dropout"],
                                             target_modules=lc["target_modules"], bias="none", task_type="CAUSAL_LM"))
    params = [p for p in model.parameters() if p.requires_grad]
    optimizer = torch.optim.AdamW(params, lr=tc["learning_rate"], weight_decay=tc.get("weight_decay", 0.01))
    accum = tc["gradient_accumulation_steps"]
    total = count_optimizer_steps(len(data), accum, epochs)
    nw = warmup_steps(total, tc.get("warmup_ratio", 0.0))
    scheduler = build_scheduler(optimizer, tc.get("lr_scheduler", "constant"), nw, total)
    losses, norms, lrs, step, step_secs = [], [], [], 0, []
    masked_logits = bool(tc.get("memoria", {}).get("logits_solo_etiquetados", False))  # por defecto: como A0/v1.7
    model.train()
    torch.cuda.reset_peak_memory_stats()
    sampler = NvidiaSmiSampler().start()
    for epoch in range(epochs):
        order = torch.randperm(len(data), generator=torch.Generator().manual_seed(seed + epoch)).tolist()
        for start in range(0, len(order), accum):
            group = order[start:start + accum]
            optimizer.zero_grad(set_to_none=True)
            gl, t0 = 0.0, time.perf_counter()
            for idx in group:
                batch = {k: v.to("cuda:0") for k, v in collator([data[idx]]).items()}
                loss = (masked_lm_loss(model, batch) if masked_logits else model(**batch).loss)
                if not torch.isfinite(loss):
                    raise RuntimeError("Loss no finita")
                gl += loss.detach().item()
                (loss / len(group)).backward()
                del batch, loss
            lrs.append(scheduler.get_last_lr()[0])
            norms.append(optimizer_step(params, optimizer, scheduler, tc.get("max_grad_norm")))
            torch.cuda.synchronize()
            step_secs.append(time.perf_counter() - t0)
            step += 1
            losses.append(gl / len(group))
            print(f"Epoch {epoch + 1} | Step {step}/{total} | Loss {losses[-1]:.4f} | LR {lrs[-1]:.2e}", flush=True)
        ep_dir = out_dir / f"epoch_{epoch + 1}"
        ep_dir.mkdir(parents=True, exist_ok=False)
        model.save_pretrained(ep_dir)
    tokenizer.save_pretrained(out_dir)
    smi_peak, smi_total = sampler.stop()
    dedicated = torch.cuda.mem_get_info()[1] / 1024 ** 3
    valid_norms = [n for n in norms if n is not None]
    metrics = {"experiment_id": exp_id, "config_path": config_path, "mode": mode, "seed": seed,
               "optimizer_steps": step, "warmup_steps": nw, "scheduler": tc.get("lr_scheduler", "constant"),
               "max_grad_norm": tc.get("max_grad_norm"), "train_loss_mean": sum(losses) / len(losses),
               "grad_norm_max": max(valid_norms) if valid_norms else None,
               "clipped_steps": sum(1 for n in valid_norms if n > tc["max_grad_norm"]) if valid_norms else 0,
               "peak_vram_gib": torch.cuda.max_memory_allocated() / 1024 ** 3,
               "peak_vram_reserved_gib": torch.cuda.max_memory_reserved() / 1024 ** 3,
               "max_input_tokens": max(len(ex["input_ids"]) for ex in data),
               "dedicated_total_gib": dedicated,
               "desborde_memoria_compartida": torch.cuda.max_memory_reserved() / 1024 ** 3 > dedicated,
               "nvidia_smi_peak_used_mib": smi_peak, "nvidia_smi_total_mib": smi_total,
               "segundos_por_paso": step_secs, "segundos_total_pasos": sum(step_secs),
               "logits_solo_etiquetados": masked_logits,
               "pytorch_cuda_alloc_conf": os.environ.get("PYTORCH_CUDA_ALLOC_CONF"),
               "ram_disponible_inicio_gib": ram_start, "ram_min_disponible_gib": sampler.ram_min,
               "swap_usado_max_gib": sampler.swap_max,
               "ram_proceso_pico_gib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024 ** 2,
               "politica_g7": 2,
               "tipo_ejecucion": {"full": "entrenamiento_completo_autorizado",
                                  "exploratorio": "exploratorio_no_certificado"}.get(
                   mode, "prueba_tecnica_smoke_no_autorizada_como_entrenamiento"),
               "certificacion": "NO_CERTIFICADA" if mode == "exploratorio" else None,
               "compuerta": gate_record if mode == "full" else None,
               "exploratorio": gate_record if mode == "exploratorio" else None,
               "train_sha256": __import__("hashlib").sha256((ROOT / cfg["paths"]["train"]).read_bytes()).hexdigest(),
               "adapter_model_sha256": __import__("hashlib").sha256(
                   (ep_dir / "adapter_model.safetensors").read_bytes()).hexdigest(),
               "seleccion_smoke": "smoke_selection_v1" if mode == "smoke" else None,
               "versiones": runtime_versions(),
               "seleccion": "dev_v2 certificado (EX, EM, P/R/F1); NO usar la validación histórica"}
    metrics_path.parent.mkdir(parents=True, exist_ok=True)
    with metrics_path.open("x", encoding="utf-8") as fh:
        json.dump(metrics, fh, indent=2)
    print(json.dumps(metrics, indent=2))
    del model, optimizer
    gc.collect()
    torch.cuda.empty_cache()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config", required=True)
    p.add_argument("--mode", choices=("plan", "smoke", "full", "exploratorio"), required=True,
                   help="exploratorio: NO_CERTIFICADO, solo configs/exploratory/, salidas en outputs/exploratory_v20/")
    p.add_argument("--seed", type=int)
    a = p.parse_args()
    cfg = load_config(a.config)
    seed = a.seed if a.seed is not None else cfg["training"]["seed"]
    if a.mode == "plan":
        print(json.dumps(plan(cfg, seed), ensure_ascii=False, indent=2))
        return
    lock = ROOT / "outputs/metrics/.gpu_run.lock"  # una sola ejecución GPU a la vez
    lock.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise SystemExit(f"Ya hay una ejecución GPU en curso ({lock.relative_to(ROOT)}); no se lanza otra")
    os.write(fd, f"{os.getpid()} {cfg['experiment']['id']} {a.mode}".encode())
    os.close(fd)
    try:
        train(cfg, a.mode, seed, a.config)
    except Exception as exc:  # OOM: registro aparte, nunca sobrescribe
        if type(exc).__name__ == "OutOfMemoryError":
            import torch
            rec = (ROOT / ("outputs/exploratory_v20/metrics" if a.mode == "exploratorio" else "outputs/metrics")
                   / f"{cfg['experiment']['id']}_s{seed}_{a.mode}_OOM.json")
            rec.parent.mkdir(parents=True, exist_ok=True)
            with rec.open("x", encoding="utf-8") as fh:
                json.dump({"experiment_id": cfg["experiment"]["id"], "seed": seed, "mode": a.mode, "oom": True,
                           "peak_vram_gib": torch.cuda.max_memory_allocated() / 1024 ** 3,
                           "mensaje": str(exc)[:500]}, fh, indent=2)
            print("OOM registrado en", rec.relative_to(ROOT), file=sys.stderr)
        raise
    finally:
        lock.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
