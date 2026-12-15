#!/usr/bin/env python3
"""Generador reproducible de predicciones SQL sobre el benchmark dev_v2 CERTIFICADO y CONGELADO.

  ./venvQLoRA/bin/python src/evaluation/generate_dev_v2.py --model A0 --seed 42
  ./venvQLoRA/bin/python src/evaluation/generate_dev_v2.py --model base

--model: base | A0 | A1 | A2 | B (A* se resuelven desde configs/qlora_v20_grid.yaml; nada más es admisible).
--seed:  semilla del ENTRENAMIENTO del adaptador (selecciona outputs/adapters/<id>_s<seed>_full/epoch_<n>);
         también fija torch.manual_seed antes de generar. Con decodificación voraz no influye en la salida.

Salida (sin sobrescribir): outputs/predictions/dev_v2_<label>.jsonl ({"id","sql"} por línea, el formato que lee
evaluate_dev_v2.py) y dev_v2_<label>.meta.json (modelo, adaptador, hashes, semilla, parámetros, versiones).

Garantías:
- El benchmark se valida con evaluate_dev_v2.load_certified_benchmark ANTES de cargar nada; si no está certificado y
  congelado, se detiene.
- El generador solo recibe {id, prompt}. El prompt se reconstruye desde contrato + M-Schema + evidencia con la plantilla
  de entrenamiento y debe coincidir con el prompt congelado; el SQL Gold nunca entra en el prompt ni en la extracción.
- Chat template del tokenizador: solo mensaje user, add_generation_prompt=True (igual que el entrenamiento).
- Parámetros de generación fijos (configs/generation_dev_v2.yaml) para todos los modelos.
- Post-proceso: solo extract_sql_v1 (bloque ```sql, prefijo SQL:, corte en el primer ;). Sin correcciones.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from evaluation.evaluate_dev_v2 import DEFAULTS, BenchmarkRejected, load_certified_benchmark  # noqa: E402

GEN_CONFIG = ROOT / "configs/generation_dev_v2.yaml"
GRID = ROOT / "configs/qlora_v20_grid.yaml"
TEMPLATE_SOURCE = ROOT / "src/evaluation/evaluate_exact_match_xiyansql.py"
OUT_DIR = ROOT / "outputs/predictions"
MODELS = ("base", "A0", "A1", "A2", "B")
EXTRACTION_VERSION = "extract_sql_v1"
# Únicos adaptadores admitidos en la pista exploratoria NO_CERTIFICADA (solo lectura; hashes fijados).
EXPLORATORY_ADAPTERS = {
    "v17": {"ruta": "outputs/adapters/xiyansql_v17_json_v10_balanced_full",
            "config": "configs/qlora_v17_json_v10_balanced.yaml",
            "metricas": "outputs/metrics/xiyansql_v17_json_v10_balanced_full.json",
            "adapter_model_sha256": "5c0c8ad5af1a6d2e61a721889b6604f4c23828f99dfc623b0d297f8dc03478aa",
            "adapter_config_sha256": "b9c81be87976a0eee74822fcc0a61245b1d46631e7e5d15cb8c8ba1ea66074b7"},
    # Adaptador del entrenamiento exploratorio NO_CERTIFICADO: hashes tomados de sus propias métricas.
    "struct": {"ruta": "outputs/exploratory_v20/adapters/xiyansql_v20x_struct_qv_constant_s42_exploratorio/epoch_1",
               "config": "configs/exploratory/qlora_v20x_struct_qv_constant.yaml",
               "metricas": "outputs/exploratory_v20/metrics/xiyansql_v20x_struct_qv_constant_s42_exploratorio.json",
               "hashes_desde_metricas": True},
    "v21": {"ruta": "outputs/exploratory_v20/adapters/xiyansql_v21_struct_qv_constant_s42_exploratorio/epoch_1",
            "config": "configs/exploratory/qlora_v21_struct_qv_constant.yaml",
            "metricas": "outputs/exploratory_v20/metrics/xiyansql_v21_struct_qv_constant_s42_exploratorio.json",
            "hashes_desde_metricas": True},
}


def sha_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha_file(p: Path) -> str:
    return sha_bytes(p.read_bytes())


# --------------------------------------------------------------------------- extracción (reglas establecidas)

def extract_sql(decoded: str) -> str:
    """Copia literal de extract_sql en scripts/sonda_saldo_warmstart_v183.py (comprobado en las pruebas)."""
    text = decoded.strip()
    match = re.search(r'```(?:sql)?\s*(.*?)```', text, flags=re.I | re.S)
    if match:
        text = match.group(1).strip()
    else:
        text = re.sub(r'^```sql\s*', '', text, flags=re.I).strip()
        text = text.split('```')[0].strip()
    if text.upper().startswith('SQL:'):
        text = text[4:].strip()
    if ';' in text:
        text = text.split(';')[0].strip() + ';'
    return text


# --------------------------------------------------------------------------- entradas sin Gold

def training_template() -> str:
    from evaluation.contract_parity import extract_template
    t = extract_template(TEMPLATE_SOURCE)
    if not t:
        raise RuntimeError("No se encontró PROMPT_TEMPLATE de entrenamiento")
    return t


def load_generation_inputs(records: Path = DEFAULTS["records"], fixtures: Path = DEFAULTS["fixtures"],
                           manifest: Path = DEFAULTS["manifest"], ledger: Path = DEFAULTS["ledger"]) -> list[dict]:
    """Verifica la certificación y devuelve SOLO [{id, prompt}] en el orden del manifiesto."""
    cert_ids = [c["id"] for c in load_certified_benchmark(records, fixtures, manifest, ledger)]  # lanza si no certificado
    return _prompt_inputs(cert_ids, records)


def load_exploratory_inputs(records: Path = DEFAULTS["records"], fixtures: Path = DEFAULTS["fixtures"]) -> list[dict]:
    """Pista NO CERTIFICADA: los casos actuales sin certificación, con las mismas reglas de prompt y sin Gold."""
    from evaluation.evaluate_dev_v2 import load_exploratory_benchmark
    return _prompt_inputs([c["id"] for c in load_exploratory_benchmark(records, fixtures)], records)


def _prompt_inputs(ids: list[str], records: Path) -> list[dict]:
    from evaluation.contract_parity import render
    recs = {r["id"]: r for r in (json.loads(l) for l in records.read_text(encoding="utf-8").splitlines() if l.strip())}
    tmpl = training_template()
    out = []
    for cid in ids:
        r = recs[cid]
        if "evidence" not in r:
            raise BenchmarkRejected(f"{cid}: falta la evidencia para construir el prompt")
        prompt = render(tmpl, r["request"], r["db_schema"], r["evidence"])
        if r.get("prompt") is not None and r["prompt"] != prompt:
            raise BenchmarkRejected(f"{cid}: el prompt congelado no coincide con la plantilla de entrenamiento")
        out.append({"id": cid, "prompt": prompt})  # deliberadamente sin sql ni fixtures
    return out


# --------------------------------------------------------------------------- variante de prompt (solo exploratoria)
# Contrato de proyección construido EXCLUSIVAMENTE desde la política funcional disponible (nunca desde el Gold):
# projection_principle (approved_by_user) + projection_defaults (pending_business_review). La extensión P-DIM con
# ruc / document_number / voucher_type / journal_entry.code es PROPUESTA_TECNICA sin aprobación: NO se incluye y los
# casos que dependen de ella solo se registran.
PROJECTION_POLICY = ROOT / "configs/request_contract_v1.1_policies_draft.json"
PROJECTION_VARIANTS = ("proyeccion_v1",)
PDIM_PENDING = {"supplier": "ruc", "customer": "document_number", "sales_invoice": "voucher_type",
                "purchase_invoice": "voucher_type", "journal_entry": "code"}  # canonical_policies_v2.0_phase4_candidate
SECOND_QUESTION = "〖用户问题〗"


def projection_catalog(policy_path: Path = PROJECTION_POLICY) -> dict:
    pol = json.loads(policy_path.read_text(encoding="utf-8"))
    d = pol["projection_defaults"]
    ent = {e: [f.split(".", 1)[1] for f in fs] for e, fs in d["entity_identity_fields"].items()}
    special = {k: v for k, v in d["special_dimensions"].items()}
    return {"principio": pol["projection_principle"], "entidades": ent, "escalares": dict(d["scalar_dimension_column"]),
            "especiales": special}


def projection_instruction(cat: dict) -> str:
    ents = "; ".join(f"{e}({', '.join(fs)})" for e, fs in cat["entidades"].items())
    scal = ", ".join(k if k == v else f"{k} (column {v})" for k, v in cat["escalares"].items())
    roles = {k: v for k, v in cat["especiales"].items() if v["kind"] == "self_join_role"}
    derived = {k: v for k, v in cat["especiales"].items() if v["kind"] != "self_join_role"}
    der = ", ".join(f"{k} (alias {v['output_fields'][0].split('.')[-1]})" for k, v in derived.items())
    rol = "; ".join(f"{k}({', '.join(f.split('.', 1)[1] for f in v['output_fields'])} of the {k} role)"
                    for k, v in roles.items())
    return ("Return exactly these output columns, in this order, and no other column:\n"
            "1. For each entry of `dimensions`, in the given order, the identity fields of that dimension. "
            "Alias the identifier of an entity dimension as <dimension>_id and keep its other identity fields "
            "with their column name.\n"
            f"   Entity dimensions: {ents}.\n"
            f"   Scalar dimensions, one column each: {scal}.\n"
            f"   Derived dimensions, one column each: {der}.\n"
            f"   Role dimensions: {rol}.\n"
            "2. Then one column for each entry of `metrics`, in the given order, aliased with the exact metric name.")


def apply_projection_variant(prompt: str, instruction: str) -> str:
    """Inserta el bloque de proyección tras la evidencia (antes de la segunda 〖用户问题〗). No toca nada más."""
    anchor = "\n\n" + SECOND_QUESTION + "\n"  # la cabecera también menciona 〖用户问题〗, pero sin bloque
    pos = prompt.rfind(anchor) + 2
    if pos <= 2 or prompt.count(SECOND_QUESTION + "\n") != 2:
        raise BenchmarkRejected("Prompt sin la estructura esperada para insertar la variante")
    block = f"〖Projection contract〗\n{instruction}\n\n"
    out = prompt[:pos] + block + prompt[pos:]
    if out.replace(block, "", 1) != prompt:
        raise BenchmarkRejected("La variante alteró algo más que el bloque de proyección")
    return out


def projection_log(request: dict, cat: dict) -> dict:
    """Registro desde la solicitud y el catálogo (sin Gold): ¿la proyección queda determinada por la política?"""
    known = set(cat["entidades"]) | set(cat["escalares"]) | set(cat["especiales"])
    roles = {k for k, v in cat["especiales"].items() if v["kind"] == "self_join_role"}
    flags = []
    dims = request.get("dimensions") or []
    pend = {d: PDIM_PENDING[d] for d in dims if d in PDIM_PENDING}
    if pend:
        flags.append({"estado": "DEPENDE_P-DIM", "detalle": f"identificadores PROPUESTA_TECNICA no aplicados: {pend}"})
    if unknown := [d for d in dims if d not in known]:
        flags.append({"estado": "AMBIGUA_SIN_CATALOGO", "detalle": unknown})
    if role := [d for d in dims if d in roles]:
        flags.append({"estado": "AMBIGUA_ALIAS_ROL", "detalle": f"alias de code/name del rol no definidos: {role}"})
    if request.get("intent") in ("list", "detail") and not request.get("group_by"):
        flags.append({"estado": "POSIBLE_P-ATTR/P-DIM-OPC", "detalle": "listado: atributos opcionales sin aprobar"})
    if request.get("intent") == "comparison" or request.get("comparison"):
        flags.append({"estado": "P-COMP", "detalle": "objeto comparison pendiente"})
    if special := [d for d in dims if d in cat["especiales"] and d not in roles]:
        flags.append({"estado": "ESPECIAL_PENDIENTE_REVISION", "detalle": special})
    return {"estado": "DETERMINADA" if not flags else flags[0]["estado"], "marcas": flags}


def projection_variant_inputs(inputs: list[dict], records: Path, variant: str) -> tuple[list[dict], dict]:
    """Aplica la variante a prompts YA validados contra los congelados. Lee de los registros solo `request`."""
    if variant not in PROJECTION_VARIANTS:
        raise SystemExit(f"Variante no admitida: {variant}")
    cat = projection_catalog()
    text = projection_instruction(cat)
    reqs = {r["id"]: r["request"] for r in (json.loads(l) for l in records.read_text(encoding="utf-8").splitlines()
                                             if l.strip())}
    out = [{"id": x["id"], "prompt": apply_projection_variant(x["prompt"], text)} for x in inputs]
    meta = {"variante_prompt": variant, "variante_texto": text, "variante_sha256": sha_bytes(text.encode()),
            "politica_proyeccion": str(PROJECTION_POLICY.relative_to(ROOT)),
            "politica_proyeccion_sha256": sha_file(PROJECTION_POLICY),
            "prompts_base_sha256": sha_bytes("".join(x["prompt"] for x in inputs).encode()),
            "registro_proyeccion": {x["id"]: projection_log(reqs[x["id"]], cat) for x in inputs}}
    return out, meta


def chat_inputs(tokenizer, prompt: str):
    """Misma llamada que el entrenamiento (prepare_training_data) y la inferencia histórica."""
    return tokenizer.apply_chat_template([{"role": "user", "content": prompt}], tokenize=True,
                                         add_generation_prompt=True, return_tensors="pt", return_dict=True)


# --------------------------------------------------------------------------- modelos

def resolve_model(model: str, seed: int | None) -> dict:
    if model not in MODELS:
        raise SystemExit(f"Modelo no admitido: {model}. Opciones: {MODELS}")
    grid = yaml.safe_load(GRID.read_text(encoding="utf-8"))
    base_cfg = yaml.safe_load((ROOT / grid["configuraciones"]["A0"]).read_text(encoding="utf-8"))
    info = {"modelo": model, "base_model_id": base_cfg["model"]["id"], "adaptador": None}
    if model == "base":
        return info
    if seed is None:
        raise SystemExit("--seed es obligatorio para A0/A1/A2/B")
    cfg_path = grid["configuraciones"][model]
    cfg = yaml.safe_load((ROOT / cfg_path).read_text(encoding="utf-8"))
    epochs = cfg["training"]["num_train_epochs"]
    adir = ROOT / "outputs/adapters" / f"{cfg['experiment']['id']}_s{seed}_full" / f"epoch_{epochs}"
    acfg_p = adir / "adapter_config.json"
    if not acfg_p.exists():
        raise SystemExit(f"No existe el adaptador entrenado: {adir.relative_to(ROOT)}")
    acfg = json.loads(acfg_p.read_text(encoding="utf-8"))
    if acfg.get("r") != cfg["lora"]["r"] or sorted(acfg.get("target_modules") or []) != \
            sorted(cfg["lora"]["target_modules"]):
        raise SystemExit("El adaptador no coincide con su configuración (r / target_modules)")
    weights = adir / "adapter_model.safetensors"
    # Solo adaptadores de un entrenamiento completo que pasó la compuerta (no smokes renombrados ni copias).
    mpath = ROOT / "outputs/metrics" / f"{cfg['experiment']['id']}_s{seed}_full.json"
    met = json.loads(mpath.read_text(encoding="utf-8")) if mpath.exists() else {}
    if (met.get("tipo_ejecucion") != "entrenamiento_completo_autorizado"
            or not (met.get("compuerta") or {}).get("autorizado")
            or not weights.exists() or met.get("adapter_model_sha256") != sha_file(weights)):
        raise SystemExit("El adaptador no procede de un entrenamiento completo autorizado por la compuerta "
                         f"(o no coincide con {mpath.relative_to(ROOT)})")
    info["adaptador"] = {"config": cfg_path, "experimento": cfg["experiment"]["id"], "semilla_entrenamiento": seed,
                         "ruta": str(adir.relative_to(ROOT)), "adapter_config_sha256": sha_file(acfg_p),
                         "adapter_model_sha256": sha_file(weights) if weights.exists() else None}
    return info


def resolve_exploratory_adapter(name: str) -> dict:
    """Adaptador histórico para la pista NO_CERTIFICADA: hashes fijados y compatibilidad con modelo y prompt."""
    spec = dict(EXPLORATORY_ADAPTERS[name])
    adir = ROOT / spec["ruta"]
    acfg_p, w = adir / "adapter_config.json", adir / "adapter_model.safetensors"
    if spec.get("hashes_desde_metricas"):
        mp = ROOT / spec["metricas"]
        met = json.loads(mp.read_text(encoding="utf-8")) if mp.is_file() else {}
        if (met.get("tipo_ejecucion") != "exploratorio_no_certificado" or met.get("certificacion") != "NO_CERTIFICADA"
                or not (met.get("exploratorio") or {}).get("receta_igual_v17")):
            raise SystemExit(f"Sin métricas de un entrenamiento exploratorio NO_CERTIFICADO en {spec['metricas']}")
        if not w.is_file() or not acfg_p.is_file():
            raise SystemExit(f"No existe el adaptador exploratorio {spec['ruta']}")
        spec["adapter_model_sha256"], spec["adapter_config_sha256"] = met.get("adapter_model_sha256"), sha_file(acfg_p)
    if not w.is_file() or sha_file(w) != spec["adapter_model_sha256"] or sha_file(acfg_p) != spec["adapter_config_sha256"]:
        raise SystemExit(f"El adaptador {spec['ruta']} no coincide con los hashes fijados")
    acfg = json.loads(acfg_p.read_text(encoding="utf-8"))
    cfg = yaml.safe_load((ROOT / spec["config"]).read_text(encoding="utf-8"))
    base = resolve_model("base", None)
    problems = []
    if acfg.get("base_model_name_or_path") != base["base_model_id"] or cfg["model"]["id"] != base["base_model_id"]:
        problems.append("modelo base distinto")
    if acfg.get("r") != cfg["lora"]["r"] or sorted(acfg.get("target_modules") or []) != sorted(cfg["lora"]["target_modules"]):
        problems.append("r/target_modules distintos de su configuración")
    if cfg["dataset"]["contract_version"] != "1.0":
        problems.append("contrato de entrada distinto de 1.0")
    if problems:
        raise SystemExit(f"Adaptador incompatible: {problems}")
    return {**base, "modelo": name,
            "adaptador": {"ruta": spec["ruta"], "config": spec["config"], "historico": True,
                          "train": cfg["paths"]["train"], "r": acfg["r"], "target_modules": acfg["target_modules"],
                          "adapter_config_sha256": spec["adapter_config_sha256"],
                          "adapter_model_sha256": spec["adapter_model_sha256"],
                          "chat_template_jinja_sha256": sha_file(
                              adir / "chat_template.jinja" if (adir / "chat_template.jinja").is_file()
                              else adir.parent / "chat_template.jinja"),
                          "metricas_entrenamiento_sha256": sha_file(ROOT / spec["metricas"])}}


class HFBackend:
    """Carga real (GPU). No se usa en las pruebas."""

    def __init__(self, info: dict, gen: dict, seed: int):
        import os
        import torch
        from transformers import AutoModelForCausalLM, BitsAndBytesConfig
        from data.prepare_training_data import tokenizer
        self.torch, self.tokenizer, self.gen, self.seed = torch, tokenizer, gen, seed
        quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
                                   bnb_4bit_compute_dtype=torch.bfloat16)
        model = AutoModelForCausalLM.from_pretrained(info["base_model_id"], cache_dir=os.environ["HF_HUB_CACHE"],
                                                     local_files_only=True, quantization_config=quant,
                                                     device_map={"": 0}, dtype=torch.bfloat16)
        if info["adaptador"]:
            from peft import PeftModel
            model = PeftModel.from_pretrained(model, ROOT / info["adaptador"]["ruta"])
        self.model = model.eval()
        self.revision = getattr(model.config, "_commit_hash", None)

    def describe(self) -> dict:
        import importlib.metadata as md
        tmpl = self.tokenizer.chat_template or ""
        return {"base_model_revision": self.revision, "chat_template_sha256": sha_bytes(tmpl.encode()),
                "versiones": {p: md.version(p) for p in ("torch", "transformers", "peft", "bitsandbytes")}}

    def generate(self, prompt: str) -> str:
        torch = self.torch
        inputs = chat_inputs(self.tokenizer, prompt).to("cuda:0")
        torch.manual_seed(self.seed)
        with torch.inference_mode():
            out = self.model.generate(**inputs, pad_token_id=self.tokenizer.pad_token_id,
                                      eos_token_id=self.tokenizer.eos_token_id, **self.gen)
        return self.tokenizer.decode(out[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True)


# --------------------------------------------------------------------------- orquestación

def run(inputs: list[dict], backend, info: dict, gen_cfg: dict, label: str, seed: int, manifest: Path | None,
        out_dir: Path = OUT_DIR, prefix: str = "dev_v2_", extra_meta: dict | None = None) -> tuple[Path, Path]:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", label):
        raise SystemExit("label inválido")
    ids = [x["id"] for x in inputs]
    if len(ids) != len(set(ids)):
        raise SystemExit("ids duplicados en el benchmark")
    out_dir.mkdir(parents=True, exist_ok=True)
    pred_p, meta_p = out_dir / f"{prefix}{label}.jsonl", out_dir / f"{prefix}{label}.meta.json"
    if pred_p.exists() or meta_p.exists():
        raise SystemExit(f"Ya existe {pred_p.name}; no se sobrescribe")
    lines = []
    for x in inputs:
        lines.append(json.dumps({"id": x["id"], "sql": extract_sql(backend.generate(x["prompt"]))},
                                ensure_ascii=False) + "\n")
    body = "".join(lines).encode("utf-8")
    with pred_p.open("xb") as fh:
        fh.write(body)
    meta = {**info, **backend.describe(), "semilla": seed, "label": label,
            "parametros_generacion": gen_cfg["generacion"], "generation_config_sha256": sha_file(GEN_CONFIG),
            "extraccion": EXTRACTION_VERSION, "plantilla_prompt_sha256": sha_bytes(training_template().encode()),
            "prompts_sha256": sha_bytes("".join(x["prompt"] for x in inputs).encode()), "ids": ids,
            "manifest": str(manifest) if manifest else None, "manifest_sha256": sha_file(manifest) if manifest else None,
            "predicciones_sha256": sha_bytes(body), "fecha_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            **(extra_meta or {})}
    with meta_p.open("x", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)
    return pred_p, meta_p


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", required=True, choices=MODELS + tuple(EXPLORATORY_ADAPTERS),
                    help="v17 solo con --exploratorio (adaptador histórico, NO_CERTIFICADO)")
    ap.add_argument("--seed", type=int)
    ap.add_argument("--label")
    for k, v in DEFAULTS.items():
        ap.add_argument(f"--{k}", type=Path, default=v)
    ap.add_argument("--exploratorio", action="store_true",
                    help="pista NO CERTIFICADA (solo --model base); salida en outputs/exploratory_v20/predictions/")
    ap.add_argument("--variante-prompt", choices=PROJECTION_VARIANTS,
                    help="solo con --exploratorio: añade el contrato de proyección; salida en "
                         "outputs/exploratory_v20/prompt_<variante>/predictions/")
    ap.add_argument("--subdir-exploratorio",
                    help="solo con --exploratorio: predicciones en outputs/exploratory_v20/<subdir>/predictions/")
    a = ap.parse_args()
    if a.subdir_exploratorio and (not a.exploratorio or a.variante_prompt
                                  or not re.fullmatch(r"[A-Za-z0-9_.-]+", a.subdir_exploratorio)):
        raise SystemExit("--subdir-exploratorio exige --exploratorio, un nombre simple y ninguna variante de prompt")
    if a.variante_prompt and not a.exploratorio:
        raise SystemExit("--variante-prompt solo se admite con --exploratorio (NO_CERTIFICADO)")
    if a.exploratorio:
        return main_exploratory(a)
    if a.model in EXPLORATORY_ADAPTERS:
        raise SystemExit(f"--model {a.model} solo se admite con --exploratorio (NO_CERTIFICADO)")
    try:
        inputs = load_generation_inputs(a.records, a.fixtures, a.manifest, a.ledger)  # antes de cargar el modelo
    except BenchmarkRejected as e:
        raise SystemExit(f"Inferencia evaluativa detenida: {e}")
    info = resolve_model(a.model, a.seed)
    gen_cfg = yaml.safe_load(GEN_CONFIG.read_text(encoding="utf-8"))
    seed = a.seed if a.seed is not None else 0
    label = a.label or (f"{a.model}_s{a.seed}" if a.model != "base" else "base")
    backend = HFBackend(info, gen_cfg["generacion"], seed)
    pred_p, meta_p = run(inputs, backend, info, gen_cfg, label, seed, a.manifest)
    print("->", pred_p.relative_to(ROOT), "|", meta_p.relative_to(ROOT))


def main_exploratory(a):
    """Modelo base sobre los casos actuales SIN certificar. No toca ledger, manifiesto, G1, G3 ni la protección."""
    from evaluation import evaluate_dev_v2 as ev
    if a.model != "base" and a.model not in EXPLORATORY_ADAPTERS:
        raise SystemExit("La pista exploratoria solo admite --model base o "
                         f"{'/'.join(EXPLORATORY_ADAPTERS)} (los adaptadores A0–B exigen la compuerta)")
    try:
        inputs = load_exploratory_inputs(a.records, a.fixtures)  # antes de cargar el modelo
    except BenchmarkRejected as e:
        raise SystemExit(f"Inferencia exploratoria detenida: {e}")
    out_dir, variant_meta = ev.EXPLORATORY_DIR / "predictions", {}
    if getattr(a, "variante_prompt", None):
        inputs, variant_meta = projection_variant_inputs(inputs, a.records, a.variante_prompt)
        out_dir = ev.EXPLORATORY_DIR / f"prompt_{a.variante_prompt}" / "predictions"
    if getattr(a, "subdir_exploratorio", None):
        out_dir = ev.EXPLORATORY_DIR / a.subdir_exploratorio / "predictions"
    if (ROOT / "outputs/metrics/.gpu_run.lock").exists():
        raise SystemExit("Hay una ejecución GPU de entrenamiento en curso (outputs/metrics/.gpu_run.lock)")
    info = resolve_model("base", None) if a.model == "base" else resolve_exploratory_adapter(a.model)
    gen_cfg = yaml.safe_load(GEN_CONFIG.read_text(encoding="utf-8"))
    label = a.label or a.model
    print("*** " + ev.EXPLORATORY_NOTICE + " ***")
    backend = HFBackend(info, gen_cfg["generacion"], 0)
    if info["adaptador"] and backend.describe()["chat_template_sha256"] != info["adaptador"]["chat_template_jinja_sha256"]:
        raise SystemExit("El chat template del adaptador no coincide con el del tokenizador usado para generar")
    pred_p, meta_p = run(inputs, backend, info, gen_cfg, label, 0, None, out_dir=out_dir,
                         prefix="dev_v2_exploratorio_",
                         extra_meta={"certificacion": ev.EXPLORATORY_TAG, "aviso": ev.EXPLORATORY_NOTICE,
                                     "huella_piloto_sha256": ev.pilot_fingerprint(a.records, a.fixtures),
                                     **variant_meta})
    print("->", pred_p, "|", meta_p)


if __name__ == "__main__":
    main()
