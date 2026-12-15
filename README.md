# modeloQLoRA-erp — Text-to-SQL para un ERP con XiYanSQL + QLoRA

Ajuste fino con **QLoRA (4-bit)** de [`XGenerationLab/XiYanSQL-QwenCoder-7B-2504`](https://huggingface.co/XGenerationLab/XiYanSQL-QwenCoder-7B-2504) para generar **SQL de PostgreSQL de solo lectura** a partir de una solicitud JSON estructurada (dominio, intención, métricas, dimensiones, filtros, rango temporal, agrupación y orden) y del esquema M-Schema de un ERP de restaurante (ventas, compras, inventario y contabilidad).

El ERP (`los_betos`) y todos sus datos son **sintéticos**.

**Adapters entrenados:** https://huggingface.co/ronaldordz7/xiyansql-qlora-adapters

---

## Resultados principales

> Todas las cifras son **exploratorias y no certificadas**: conjuntos pequeños (20 y 30 consultas), escritos por el autor del proyecto y sin revisión humana independiente, con una sola semilla. Informe completo: [`INFORME_OE2.md`](outputs/exploratory_v20/informe_oe2/20261108T234149Z/INFORME_OE2.md).

Condiciones idénticas para todos los modelos: decodificación voraz (`max_new_tokens=384`), los mismos prompts (M-Schema + evidence) y el mismo evaluador ([`evaluate_dev_v2.py`](src/evaluation/evaluate_dev_v2.py)) sobre PostgreSQL local aislado en modo READ ONLY.

### Evaluación adicional (EVAL30: 30 consultas, 6 familias × 5)

| Modelo | EM | **EX** | TS local | VES local | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Base (sin ajuste) | 0.0 % | 46.7 % | 43.3 % | 40.1 % | 48.1 % | 51.3 % | 49.6 % |
| QLoRA v1.7 | 6.7 % | 36.7 % | 36.7 % | 36.3 % | 54.1 % | 63.4 % | 58.4 % |
| QLoRA v2.0x | 10.0 % | 53.3 % | 53.3 % | 53.0 % | 65.2 % | 72.3 % | 68.6 % |
| **QLoRA v2.1** | **16.7 %** | **66.7 %** | **66.7 %** | **66.7 %** | **79.2 %** | **81.2 %** | **80.2 %** |
| v2.1 + planificador r3 (sistema) | 16.7 % | **83.3 %** | — | — | 83.3 % | 84.4 % | 83.9 % |

### DEV exploratorio (DEV20: 20 consultas)

| Modelo | EM | **EX** | EX_contrato | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|
| Base | 0.0 % | 15.0 % | 10.0 % | 62.0 % | 50.2 % | 55.5 % |
| QLoRA v1.7 | 0.0 % | 35.0 % | 10.0 % | 70.0 % | 74.9 % | 72.3 % |
| QLoRA v2.0x | 5.0 % | 40.0 % | 25.0 % | 86.4 % | 92.1 % | 89.1 % |
| **QLoRA v2.1** | 5.0 % | **50.0 %** | 25.0 % | 87.9 % | 89.4 % | 88.6 % |

**Efecto del fine-tuning (v2.1 frente a base):** ΔEX = **+20.0 pp** en EVAL30 (IC95 [3.3; 36.7], McNemar p = 0.070) y **+35.0 pp** en DEV20 (IC95 [10.0; 60.0], p = 0.039).

### EX por familia de consulta (EVAL30)

| Familia | Base | v2.0x | v2.1 | v2.1 + planificador |
|---|---:|---:|---:|---:|
| EXISTS_METRICA | 2/5 | 4/5 | **5/5** | 5/5 |
| TEMPORAL_DERIVADA | 4/5 | 5/5 | **5/5** | 5/5 |
| PROYECCION_ORDENADA | 5/5 | 5/5 | **5/5** | 5/5 |
| CTE_ESCALAR_COALESCE | 0/5 | 0/5 | 3/5 | 3/5 |
| JERARQUIA_PADRE | 2/5 | 2/5 | 2/5 | 2/5 |
| CTE_DOS_RUTAS | 1/5 | 0/5 | 0/5 | **5/5** |

El planificador ([`plan_two_routes_v21.py`](src/evaluation/plan_two_routes_v21.py)) es un post-proceso determinista, sin GPU, que corrige la multiplicación de filas en las consultas con dos rutas de agregación y no modifica ningún otro caso. Dos de sus correcciones salieron del diagnóstico de esos mismos 5 casos, así que el 5/5 es optimista: sin ellas el resultado era 4/5. Detalle en [`PLAN_GRANULARIDAD_V1.md`](outputs/exploratory_v20/analysis/PLAN_GRANULARIDAD_V1.md).

### Cumplimiento de metas del objetivo OE2 (QLoRA v2.1)

| Métrica | Meta | DEV20 | EVAL30 |
|---|---:|---|---|
| EM | ≥ 75 % | 5.0 % ✘ | 16.7 % ✘ |
| EX | ≥ 60 % | 50.0 % ✘ | 66.7 % ✔ (estimación puntual; el IC95 incluye valores bajo la meta) |
| TS | ≥ 73 % | 50.0 % ✘ | 66.7 % ✘ |
| VES | ≥ 60 % | 54.8 % (no fiable) | 66.7 % ✔ |

### Evolución histórica (validación congelada de 7 casos)

| Versión | Ejemplos de entrenamiento | Val loss | EX (ejecución) | EM AST | F1 componentes |
|---|---:|---:|---:|---:|---:|
| Base | — | — | 3/7 | — | — |
| v1.6.3 | 100 | 0.291 | 3/7 | — | — |
| v1.7 balanced | 400 | 0.128 | **4/7** | 3/7* | 0.725 |
| v1.7.1 semantic | 964 | 0.152 | 4/7 | — | — |
| v1.8.3 saldo warm-start | 424 + 124 | 0.124 | — | 3/7* | 0.725 |
| v1.9 curated | 400 | 0.129 | — | 3/7* | 0.710 |

\* EM con normalización AST de SQLGlot, medida solo para v1.7, v1.8.3 y v1.9. La EM textual estricta es 0/7 en todas las versiones, incluida la base. "—" = no medido.
Prueba funcional de saldos contables (octubre 2026, 4 cuentas): v1.7, v1.8.3 y v1.9 aciertan **4/4**.

Con solo 7 casos ninguna versión superaba con claridad a v1.7. Eso motivó el benchmark DEV20/EVAL30 y los datasets por familia de v2.0x (635 ejemplos) y v2.1.

### Conclusiones

- **El fine-tuning aporta.** v2.1 mejora a la base en EX (+20 pp y +35 pp) y en F1 por componentes (+30 pp en EVAL30).
- **Los datos por familia estructural mejoran más que el volumen.** v1.7.1, con 964 ejemplos, no superó a v1.7 (400). En cambio, v2.0x y v2.1, que añadieron casos por familia (EXISTS, CTE, jerarquías), sí lo hicieron.
- **Pendiente.** Siguen fallando las jerarquías (2/5) y el EX_contrato (nombres de columna exactos). EM está lejos de la meta, porque el modelo produce SQL equivalente pero escrito de otra forma.
- **Siguiente paso.** Evaluar con un conjunto independiente escrito por otra persona, con el sistema ya pre-registrado por hash ([`PROTOCOLO_EVALUACION_INDEPENDIENTE_V21.md`](docs/benchmarks/PROTOCOLO_EVALUACION_INDEPENDIENTE_V21.md)).

### Glosario de métricas

- **EM**: coincidencia exacta del SQL. Aquí es estructural y local, más estricta que la de Spider.
- **EX**: el resultado de ejecutar el SQL coincide con el del SQL Gold.
- **EX_contrato**: EX y además los mismos nombres de columna que espera el ERP.
- **TS / VES**: Test-Suite Accuracy y Valid Efficiency Score, adaptados localmente a PostgreSQL (suite destilada del Gold y sus mutantes, base sintética de ≈2 M filas). No son cifras oficiales de Spider ni de BIRD.
- **Precision / Recall / F1**: por componentes SQL (tablas, uniones, filtros, agrupaciones, orden), micro y normalizados por alias.

---

## Estructura

| Carpeta | Contenido |
|---|---|
| `src/data/` | Construcción, validación, canonicalización y auditoría de datasets (v1.6.3 → v2.1) |
| `src/training/` | Entrenamiento QLoRA (`train_qlora_xiyansql.py`, `train_qlora_xiyansql_v2.py`), guardas y compuertas de entrenamiento |
| `src/evaluation/` | EM, F1 por componentes, ejecución A/B en PostgreSQL, equivalencia (`pg_equivalence/`), TS/VES locales, planificador de dos rutas |
| `src/benchmarks/` | Benchmark DEV v2, certificación y evaluación independiente v2.1 |
| `src/inference/` | Comprobación de carga del modelo |
| `scripts/` | Scripts puntuales de cada versión (sondas, evaluaciones, preparación v2.0) |
| `configs/` | Hiperparámetros QLoRA (YAML), contrato de solicitud y políticas canónicas (JSON) |
| `data/` | Datasets: `raw/`, `gold/`, `processed/`, `candidates/`, `benchmarks/` |
| `audits/` | Revisiones, procedencia y decisiones por versión |
| `outputs/metrics/` | Métricas de entrenamiento y evaluación (v1.6.3 → v2.0) |
| `outputs/exploratory_v20/` | Resultados v2.0x/v2.1: predicciones, métricas DEV20/EVAL30, TS/VES, informe OE2 y análisis |
| `tests/` | Pruebas con `pytest` |
| `docs/` | Protocolos de benchmark, decisiones de datasets y notas por versión (`docs/historial/`) |

## Configuración de entrenamiento

- LoRA: `r=8`, `lora_alpha=16`, `lora_dropout=0.05`, `target_modules=[q_proj, v_proj]`.
- Modelo base cuantizado en 4-bit NF4 (bitsandbytes).
- Hardware: GPU NVIDIA de 8 GB. El pico es ≈9.5 GiB y el exceso se desborda a la memoria compartida.

## Instalación

Requiere Linux/WSL, Python 3.12 y una GPU NVIDIA de al menos 8 GB.

```bash
python3 -m venv venvQLoRA
./venvQLoRA/bin/pip install -r requirements-lock.txt
cp .env.example .env   # completar valores
```

## Uso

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
