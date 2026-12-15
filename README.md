# modeloQLoRA-erp — Text-to-SQL para un ERP con XiYanSQL + QLoRA

Ajuste fino con **QLoRA (4-bit)** de [`XGenerationLab/XiYanSQL-QwenCoder-7B-2504`](https://huggingface.co/XGenerationLab/XiYanSQL-QwenCoder-7B-2504) para generar **SQL de PostgreSQL de solo lectura** a partir de una solicitud JSON estructurada (dominio, intención, métricas, dimensiones, filtros, rango temporal, agrupación y orden) y del esquema M-Schema de un ERP.

El ERP (`los_betos`: ventas, compras y contabilidad) y todos sus datos son **sintéticos**.

**Adapters entrenados:** https://huggingface.co/ronaldordz7/xiyansql-qlora-adapters

## Estructura

| Carpeta | Contenido |
|---|---|
| `src/data/` | Construcción, validación, canonicalización y auditoría de datasets (v1.6.3 → v2.1) |
| `src/training/` | Entrenamiento QLoRA (`train_qlora_xiyansql.py`, `train_qlora_xiyansql_v2.py`), guardas y compuertas de entrenamiento |
| `src/evaluation/` | Exact Match (texto y AST SQLGlot), F1 por componentes, ejecución A/B en PostgreSQL, equivalencia (`pg_equivalence/`), TS/VES locales |
| `src/benchmarks/` | Benchmark de desarrollo v2, certificación y evaluación independiente v2.1 |
| `src/inference/` | Comprobación de carga del modelo |
| `scripts/` | Scripts puntuales de cada versión (sondas, evaluaciones, preparación v2.0) |
| `configs/` | Hiperparámetros QLoRA (YAML), contrato de solicitud y políticas canónicas (JSON) |
| `data/` | Datasets: `raw/`, `gold/`, `processed/`, `candidates/`, `benchmarks/` |
| `audits/` | Revisiones, procedencia y decisiones por versión |
| `outputs/metrics/` | Métricas de entrenamiento y evaluación |
| `tests/` | Pruebas con `pytest` |
| `docs/` | Protocolos de benchmark y decisiones de datasets |
| `LEEME_*.md` | Notas de cada versión (v1.8 → v2.0); algunas las usa `src/evaluation/contract_parity.py` como evidencia |

## Versiones de los adapters

| Versión | Dataset | Ejemplos | Val loss |
|---|---|---:|---:|
| v1.6.3 | `v1.6.3_json_v1.0` | 100 | 0.291 |
| v1.7 balanced | `v1.7_json_v1.0_balanced` | 400 | 0.128 |
| v1.7.1 semantic | `v1.7.1_json_v1.0_semantic` | 964 | 0.152 |
| v1.8.3 saldo warm-start | contrato de saldos contables | — | 0.124 |
| v1.9 curated | `v1.9_curated_candidate` | 400 | 0.129 |

Configuración LoRA común: `r=8`, `alpha=16`, `dropout=0.05`, `target_modules=[q_proj, v_proj]`. Pico de VRAM ≈ 9.5 GiB.

Las métricas de EM y F1 se calculan sobre una validación histórica de solo **7 casos**. Sirven para comparar versiones, no como benchmark general (ver `LEEME_EVALUADOR.md`).

## Instalación

Requiere Linux/WSL, Python 3.12 y una GPU NVIDIA con unos 10 GB de VRAM.

```bash
python3 -m venv venvQLoRA
./venvQLoRA/bin/pip install -r requirements-lock.txt
cp .env.example .env   # completar valores
```

## Uso rápido

Cargar un adapter publicado:

```python
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

base_id = "XGenerationLab/XiYanSQL-QwenCoder-7B-2504"
tok = AutoTokenizer.from_pretrained(base_id)
base = AutoModelForCausalLM.from_pretrained(
    base_id, quantization_config=BitsAndBytesConfig(load_in_4bit=True), device_map="auto"
)
model = PeftModel.from_pretrained(
    base, "ronaldordz7/xiyansql-qlora-adapters", subfolder="v1.9_curated_candidate"
)
```

Entrenar:

```bash
./venvQLoRA/bin/python src/training/train_qlora_xiyansql.py --mode full --config configs/<config>.yaml
```

Pruebas:

```bash
./venvQLoRA/bin/python -m pytest tests/
```

## Seguridad

- Los scripts de evaluación por ejecución usan **solo** `DATABASE_URL_READONLY`, transacciones `READ ONLY` y `statement_timeout`.
- No se incluyen credenciales; ver `.env.example`.

## Licencia

[Apache-2.0](LICENSE). El modelo base tiene su propia licencia; consúltala en su página de Hugging Face.
