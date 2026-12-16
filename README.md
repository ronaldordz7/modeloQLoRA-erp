# modeloQLoRA-erp — Text-to-SQL para un ERP con XiYanSQL + QLoRA

Ajuste fino con **QLoRA (4-bit)** de [`XGenerationLab/XiYanSQL-QwenCoder-7B-2504`](https://huggingface.co/XGenerationLab/XiYanSQL-QwenCoder-7B-2504) para generar **SQL de PostgreSQL de solo lectura** a partir de una solicitud JSON estructurada (dominio, intención, métricas, dimensiones, filtros, rango temporal, agrupación y orden) y del esquema M-Schema de un ERP de restaurante (ventas, compras, inventario y contabilidad).

El ERP (`los_betos`) y todos sus datos son **sintéticos**.

**Adapters entrenados:** https://huggingface.co/ronaldordz7/xiyansql-qlora-adapters

**En resumen:**
- **Modelo aislado (offline):** QLoRA v2.1 alcanza **66.7 % de EX** en EVAL30, frente a 46.7 % del modelo base.
- **Integrado en el ERP (Modelo R):** QLoRA v1.7 más un intérprete con RAG y un planificador determinista llega a **81.9 % ± 1.0 de EX** en 7 corridas sobre 350 preguntas (desde 45.7 %). Detalle en [Integración en el ERP](#integración-en-el-erp-modelo-r).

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

### Datos y registro de entrenamiento de v2.0x y v2.1

Las dos versiones usan la misma receta que v1.7 (1 época, lote 1 × acumulación 4, lr 1e-4 constante, semilla 42) y se entrenaron desde el modelo base.

| Versión | Ejemplos de entrenamiento | Archivo de entrenamiento | Pasos | Pérdida media de entrenamiento | Duración |
|---|---:|---|---:|---:|---:|
| v2.0x | **635** (400 de v1.7 + 235 por familia) | `data/candidates/v2.0_struct_exploratory/train_v17_400_mas_235.jsonl` | 159 | 0.1326 | 86 min |
| v2.1 | **784** (635 de v2.0x + 149 semánticos validados en PostgreSQL) | `data/candidates/v2.1_struct_exploratory/train_v20x_635_mas_149.jsonl` | 196 | 0.1158 | 101 min |

- El registro de cada entrenamiento está en `outputs/exploratory_v20/metrics/xiyansql_<versión>_struct_qv_constant_s42_exploratorio.json`. Incluye la configuración y su SHA-256, el SHA-256 de los datos y de los pesos, la semilla, los pasos, la pérdida media, el tiempo de cada paso, la VRAM y las versiones.
- **La pérdida de cada paso no se conservó.** El script la muestra en consola, pero solo guarda la media.
- **No hay pérdida de validación.** En v2.0x y v2.1 la configuración tiene `validation: null`. La selección se hizo con DEV20 y EVAL30 (EX, EM y F1), no con la pérdida.
- Pesos publicados en Hugging Face:
  - v2.0x: [`v2.0x_struct_qv_constant_s42`](https://huggingface.co/ronaldordz7/xiyansql-qlora-adapters/tree/main/v2.0x_struct_qv_constant_s42). SHA-256 de `adapter_model.safetensors`: `a767a89650a9617302d6a4b98a36749aad0b242d2a790db98ed9f943b81d717d`
  - v2.1: [`v2.1_struct_qv_constant_s42`](https://huggingface.co/ronaldordz7/xiyansql-qlora-adapters/tree/main/v2.1_struct_qv_constant_s42). SHA-256 de `adapter_model.safetensors`: `a552f91aaa8bba2405835f31cbea71c58be503ce13e2549fd7b2c10165b518f8`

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

## Integración en el ERP: Modelo R

El adapter **QLoRA v1.7** se integró en el `ai-service` del ERP ([repositorio del ERP](https://github.com/Cesar-Sanchez-sof/Polleria)) como **Modelo R**: un chatbot que responde preguntas de negocio en lenguaje natural con datos reales de la base. Todas las mejoras posteriores se hicieron **por ingeniería del sistema, sin reentrenar**: los pesos de v1.7 son los mismos en todas las corridas. Informes completos en [`docs/erp_modelo_r/`](docs/erp_modelo_r/).

### Arquitectura

1. **Prefiltro** de seguridad.
2. **Intérprete (OpenAI)** con conocimiento recuperado por RAG (corpus v2.1, E5 + léxico): decide entre una familia entrenada, una consulta libre o un plan compuesto.
3. **Planificador determinista:** períodos, referencias PCGE, catálogo contable, proyección de columnas y consultas compuestas.
4. **XiYanSQL + QLoRA v1.7** genera el SQL.
5. **Reparaciones deterministas** (`COALESCE`, filtros sin efecto, fan-out) y **validador SQL** con permisos por módulo.
6. **Ejecución** en PostgreSQL (Neon) con usuario de **solo lectura**, cálculo en `Decimal` y **explicación** con cifras verificadas.

Cada componente se activa con banderas (`AI_METRICS_CATALOG`, `AI_RAG_INTERPRETER`, `AI_INTEGRAL`, `AI_COMPOSITE`, `AI_ROBUST`…) y es reversible. Configuración final: [`DEFINICIONES_Y_CONFIGURACION_FINAL.md`](docs/erp_modelo_r/DEFINICIONES_Y_CONFIGURACION_FINAL.md).

### Evolución en el benchmark congelado de 350 casos

350 preguntas balanceadas: 5 módulos (ventas, compras, caja, inventario y contabilidad) × 70, con 90 fáciles, 190 medias y 70 difíciles.

| Corrida | Cambio | EX | VES | TS |
|---|---|---:|---:|---:|
| 16-11 | v1.7 inicial | 45.71 % | — | — |
| 17-11 | v1.7 con EX/VES/TS | 48.00 % | 49.28 | 23.71 % |
| 25-11 | Optimización de la inferencia | 44.57 % | 45.64 | 20.86 % |
| 25-11 | Mejora contable (catálogo, año, reparación, explicación) | 47.43 % | 48.20 | 32.00 % |
| 26-11 | Estrategia D: RAG v2.1 en el intérprete | 63.71 % | 64.95 | 40.57 % |
| **26-11** | **Configuración consolidada** | **83.14 %** (291/350) | **83.80** | **50.29 %** |
| 29-11 | Consolidada, repetida sobre la réplica congelada de la base (A′) | 82.00 % | 83.41 | 51.14 % |
| 29-11 | + reglas semánticas (`AI_ROBUST`: claves, estados, sin movimientos, métricas, empates) (B) | 82.29 % | 81.74 | 66.86 % |
| **01-12** | **Configuración final** = B + «definiciones» del 30-11; media ± DE de 7 corridas (ver abajo) | **81.88 % ± 0.99** | **81.52** | **66.78 %** |

Desde el 29-11 las corridas se hacen sobre una réplica congelada de la base, porque el 26-11 se registraron datos nuevos en Neon. Por eso las cifras del 29-11 en adelante no se comparan directamente con las del 26-11.

Frente a la corrida inicial: **135 casos mejoran y 4 empeoran** (McNemar exacto, p = 4·10⁻³⁵).

EX consolidado por módulo: Ventas 68/70 · Caja 66/70 · Inventario 56/70 · Contabilidad 52/70 · Compras 49/70.
Por dificultad: Fácil 88/90 · Media 162/190 · Difícil 41/70.

### Estabilidad: 7 corridas independientes

Como el intérprete de OpenAI no es determinista, se repitió el benchmark de 350 siete veces con la configuración final ([`ESTABILIDAD_7_CORRIDAS.md`](docs/erp_modelo_r/ESTABILIDAD_7_CORRIDAS.md)).

**Configuración de las 7 corridas (1-12-2026):** perfil `final` de `ai-service/scripts/perf/perfiles_modelo_r.json` en el ERP (commit `9dd6129`, del 30-11). Es la consolidada, más las reglas semánticas del 29-11 (`AI_ROBUST=claves,estados,sin_movimientos,metricas,empates`), más el componente «definiciones» del 30-11, que añade a `AI_ROBUST` las opciones `pedidos,inventario,jerarquia,periodos,pronosticos`. **No es la configuración B del 29-11**, que se midió en una sola corrida (EX 82.29 %).

| Corrida | EX oficial | EX réplica | VES | R-VES | TS | p50 (ms)* | p95 (ms)* | Rechazos |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 82.00 | 84.00 | 81.58 | 77.37 | 66.29 | 8 924 | 14 005 | 17 |
| 2 | 81.43 | 83.43 | 81.12 | 76.91 | 66.29 | 8 491 | 14 609 | 19 |
| 3 | 80.29 | 82.29 | 79.87 | 75.39 | 66.57 | 8 104 | 12 484 | 12 |
| 4 | 82.57 | 84.57 | 82.36 | 78.40 | 68.00 | 8 077 | 14 201 | 14 |
| 5 | 81.14 | 83.14 | 80.77 | 76.40 | 65.71 | 8 123 | 14 520 | 15 |
| 6 | 83.14 | 85.14 | 82.84 | 78.78 | 67.43 | 7 943 | 12 827 | 13 |
| 7 | 82.57 | 84.57 | 82.13 | 77.94 | 67.14 | 8 165 | 13 626 | 15 |
| **Media ± DE** | **81.88 ± 0.99** | **83.88 ± 0.99** | **81.52 ± 1.02** | **77.31 ± 1.19** | **66.78 ± 0.79** | 8 261 | 13 753 | 15 |

\* Latencia del servidor sin la explicación generativa. En producción hay que sumar unos 1.6 s (p50) y 2.8 s (p95).

- **Por pregunta:** en EX sobre la réplica, 253 casos (72.3 %) aciertan siempre, 32 (9.1 %) fallan siempre y 65 (18.6 %) varían entre corridas.
- **Control** (interpretaciones de la corrida 1 reproducidas, sin OpenAI): mismos resultados y mismo SQL en 350/350. La variabilidad viene del intérprete, no de XiYanSQL.
- **Costo:** ≈ US$ 0.25 por corrida de 350 preguntas, US$ 1.78 en total.

### Evaluaciones especializadas en reservados sellados

Conjuntos nuevos, sellados con SHA-256 y controlados por contaminación; cada uno se usó una sola vez por configuración. Son la evidencia de **generalización**, porque el benchmark de 350 ya se usó para analizar errores.

| Etapa | Conjunto reservado | Antes → después |
|---|---|---|
| Mejora contable | Especializado, 50 casos | 26 → **42** (p = 3·10⁻⁵); contabilidad 3/16 → **15/16** |
| RAG v2 inyectado en XiYanSQL | RAG v2, 26 | 16 → 15: sin ganancia, **descartado** |
| Estrategia D (RAG en el intérprete) | RAG v2 + sin entrenamiento, 45 | 25 → **27**; columnas 27 → 33 |
| Proyección y cuentas | Integral, 34 | 16 → **17**, sin regresiones |
| Consultas compuestas v1 | Compuestas, 21 | cifras 5 → **16**/20; cálculos 3 → **12**/18 |
| Consultas compuestas v2 | Compuestas v2, 17 | cifras 6 → **12**/16; cálculos 1 → **5**/8 |

Preguntas contables del docente y sus variantes: **2/9 → 9/9**.

### ¿Por qué v1.7 y no v2.1 en el ERP?

Aunque v2.1 es mejor en la evaluación offline (EVAL30), dentro del sistema completo rindió peor ([`COMPARACION_V17_V21_60.md`](docs/erp_modelo_r/COMPARACION_V17_V21_60.md)):

| Modelo en Modelo R | EX (60 casos del benchmark) |
|---|---:|
| **QLoRA v1.7** | **53.3 %** (32/60) |
| QLoRA v2.1 | 45.0 % (27/60) |

Hubo 6 casos que empeoraron y 1 que mejoró, sobre todo por columnas y orden distintos a lo que espera el ERP. Por eso producción mantiene v1.7, y las mejoras se buscaron en el sistema y no en el reentrenamiento.

### Lectura crítica

- **El 83 % del benchmark de 350 es optimista:** ese benchmark se usó para diagnosticar categorías de error. Mide regresión y estabilidad, no generalización. Los reservados muestran ganancias reales, pero menores.
- **Brecha EX → TS:** 115 casos aciertan con los datos actuales pero no son equivalentes al Gold en otros estados de la base (filtros de estado implícitos, JOIN interno frente a externo, orden). Es el principal margen pendiente.
- **TS y VES** son adaptaciones locales a PostgreSQL, no las cifras oficiales de Spider ni de BIRD.
- **Recursos:** VRAM pico de 5.4–5.5 GiB en inferencia; ≤ 768 tokens de entrada; 760 tests de pytest en verde en el `ai-service`.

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
| `outputs/exploratory_v20/` | Resultados v2.0x/v2.1: predicciones, métricas DEV20/EVAL30, TS/VES, informe OE2, salidas por pregunta de RQ1 (`rq1/`) y análisis |
| `tests/` | Pruebas con `pytest` |
| `docs/` | Protocolos de benchmark, decisiones de datasets y notas por versión (`docs/historial/`) |
| `docs/erp_modelo_r/` | Informes de la integración en el ERP: benchmark 350, 7 corridas de estabilidad, reservados, v1.7 vs v2.1, definiciones y mejora de noviembre |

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
    base, "ronaldordz7/xiyansql-qlora-adapters", subfolder="v2.1_struct_qv_constant_s42"
)
# Otras carpetas: v2.0x_struct_qv_constant_s42, v1.9_curated_candidate, v1.7_json_v10_balanced (la que usa el ERP), …
```

Entrenar:

```bash
./venvQLoRA/bin/python src/training/train_qlora_xiyansql.py --mode full --config configs/<config>.yaml
```

Pruebas:

```bash
./venvQLoRA/bin/python -m pytest tests/
```

## Reproducibilidad

| Qué | Cómo |
|---|---|
| Versiones exactas | [`requirements-lock.txt`](requirements-lock.txt): Python 3.12.3, torch 2.13.0+cu132, transformers 5.17.0, peft 0.21.0, bitsandbytes 0.50.2 |
| Decodificación | Voraz en todas las evaluaciones: `do_sample=False`, `num_beams=1`, `max_new_tokens=384`. No hay muestreo, así que la temperatura no se aplica. Semilla `0`, registrada en cada `.meta.json` de `predictions/` |
| Entrenamiento | Semilla `42` (`configs/*.yaml`) |
| **RQ1** (efecto del ajuste QLoRA frente al modelo base) | `./venvQLoRA/bin/python src/evaluation/rq1_por_pregunta.py`. No necesita GPU. Lee las predicciones versionadas y escribe [`outputs/exploratory_v20/rq1/`](outputs/exploratory_v20/rq1/): `rq1_por_pregunta.csv` (una fila por pregunta y modelo, con SQL Gold, SQL del modelo, EX y EM) y `rq1_resumen.json` (ΔEX, IC95 bootstrap con 10 000 remuestreos y semilla 0, McNemar exacto) |
| Asistente híbrido (Modelo R) por caso | En el repositorio del ERP: `eval/sql/results/publicado/modelo_r_350_estabilidad/` (7 corridas × 350 casos, con EX, TS, VES y SQL por caso). Guía completa: `ai-service/docs/REPRODUCIR_EVALUACION.md` |

## Seguridad

- Los scripts de evaluación por ejecución usan **solo** `DATABASE_URL_READONLY`, transacciones `READ ONLY` y `statement_timeout`.
- No se incluyen credenciales; ver `.env.example`.

## Licencia

El código se distribuye bajo la licencia [MIT](LICENSE). Los datos sintéticos, las predicciones y las métricas del proyecto se distribuyen bajo [CC BY 4.0](LICENSE-DATA.md). Los pesos de los adaptadores publicados en [Hugging Face](https://huggingface.co/ronaldordz7/xiyansql-qlora-adapters) también se distribuyen bajo [MIT](LICENSE). El modelo base [`XGenerationLab/XiYanSQL-QwenCoder-7B-2504`](https://huggingface.co/XGenerationLab/XiYanSQL-QwenCoder-7B-2504) tiene su propia licencia (Apache-2.0); los adaptadores no incluyen sus pesos.
