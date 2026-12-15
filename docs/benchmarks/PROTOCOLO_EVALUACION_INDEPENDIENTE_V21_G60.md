# Protocolo definitivo: comparación de aprendizaje base / v2.0x / v2.1 en 60 casos independientes (NO_CERTIFICADO)

**Pregunta de investigación:** ¿XiYanSQL v2.1 genera SQL correcto con más frecuencia que el modelo base y que v2.0x
gracias al fine-tuning QLoRA, **sin ningún post-proceso**?

| Elemento | Definición |
|---|---|
| Evaluación principal | Base, v2.0x y v2.1 sobre los mismos 60 casos, con los mismos prompts, parámetros de generación y escenarios. Sin reparación ni planificación. Una sola generación por modelo |
| Evaluación secundaria | v2.1 + planificador r3 aplicado a **las mismas** predicciones de v2.1. Se informa por separado |
| Métricas | EX y EX_contrato (con IC95 de Wilson), EM estructural, Precision, Recall, F1 normalizado y estricto (micro). Desglose por dificultad (BASICA, INTERMEDIA, AVANZADA) y por el subconjunto sin coincidencia de esqueleto con material anterior |
| Comparaciones pareadas | v2.0x vs base, v2.1 vs base y v2.1 vs v2.0x: ΔEX con IC95 bootstrap pareado (10 000 remuestreos, semilla 0) y McNemar exacto |

**Hipótesis principal** (fijada antes de ver los casos): v2.1 supera al modelo base en EX. Las demás comparaciones
son secundarias. Con 3 comparaciones pareadas, la conclusión principal usa α = 0,05 sin corrección; las demás se
informan con su p y con Bonferroni (α = 0,0167).

## Pre-registro y trazabilidad (ya hecho, antes de recibir los casos)

| Archivo | Fija |
|---|---|
| `data/candidates/v2.1_independent/sistema_congelado.json` (v1, sin cambios, sha `7f1d081c…`) | Adaptador v2.1, planificador r3 y su catálogo, generador, configuración de generación, plantilla del prompt y evaluador |
| `data/candidates/v2.1_independent/preregistro_comparacion_v2.json` | Adaptador v2.0x, comparador, validador, revisión del modelo base (`681ba8b3…`), chat template (`cd8e9439…`) y el sha del sistema congelado |

Versiones del paquete. El v1 se conserva y no se entrega para esta comparación:

| Paquete | Contenido |
|---|---|
| `paquete_autor_v1/` y `.tgz` | 20 casos complejos, centrados en el planificador |
| `paquete_autor_v2/` y `.tgz` | 60 casos por dificultad. Su manifiesto enlaza con el del v1 |

`check-system` detiene cualquier paso si cambió alguno de los archivos pre-registrados. `compare_dev_v2 --preregistro`
rechaza predicciones generadas con otra revisión del modelo base, otro chat template, otro adaptador u otros
parámetros, y también las que tengan post-proceso en la evaluación principal.

## Pasos exactos (en WSL, desde la raíz del proyecto)

### 1. Entrega al autor independiente
```bash
cd ~/proyectos/modeloQLoRA
sha256sum data/candidates/v2.1_independent/paquete_autor_v2.tgz   # anotar en el registro de entrega
```
Entregue solo ese `.tgz`. El autor no debe tener acceso a `data/`, `outputs/` ni `src/`.

### 2. Validación (las veces necesarias; sin GPU)
```bash
./.venv_pgtest/bin/python src/evaluation/pg_equivalence/local_server.py start
export XIYAN_LOCAL_PG_DSN='postgresql://postgres:@/xiyan_eq_local?host=/home/ronaldo/proyectos/modeloQLoRA/.pgdata_xiyan_eq'
./venvQLoRA/bin/python src/benchmarks/independent_v21.py --step validate --perfil v2 --submission /ruta/casos_<autor>.jsonl
```
Devuelva al autor solo la sección `problemas`. No corrija usted sus casos.

### 3. Revisión y congelación (una sola vez)
Lea las 60 preguntas y su `evidence` para confirmar que se entienden. Después:
```bash
./venvQLoRA/bin/python src/benchmarks/independent_v21.py --step freeze --perfil v2 \
    --submission /ruta/casos_<autor>.jsonl --revisado-por "<su nombre>"
```

### 4. Evaluación principal (requiere autorizar la GPU solo para inferencia)
```bash
C=data/candidates/v2.1_independent/congelado_v2
S=independiente_g60_modelos
P=outputs/exploratory_v20/$S
./venvQLoRA/bin/python src/benchmarks/independent_v21.py --step check-system
for m in base struct v21; do       # una única generación por modelo, mismos prompts y parámetros
  ./venvQLoRA/bin/python src/evaluation/generate_dev_v2.py --exploratorio --model $m --label g60_$m \
      --subdir-exploratorio $S --records $C/casos.jsonl --fixtures $C/fixtures.json
done
for m in base struct v21; do
  ./venvQLoRA/bin/python src/evaluation/evaluate_dev_v2.py --exploratorio --subdir-exploratorio $S --label g60_$m \
      --records $C/casos.jsonl --fixtures $C/fixtures.json --predictions $P/predictions/dev_v2_exploratorio_g60_$m.jsonl
done
./venvQLoRA/bin/python src/evaluation/compare_dev_v2.py --exploratorio --records $C/casos.jsonl \
    --reports $(for m in base struct v21; do ls $P/metrics/dev_v2_exploratorio_eval_g60_${m}_2*.json; done) \
    --predictions $(for m in base struct v21; do echo $P/predictions/dev_v2_exploratorio_g60_$m.jsonl; done) \
    --orden g60_base g60_struct g60_v21 \
    --preregistro data/candidates/v2.1_independent/preregistro_comparacion_v2.json \
    --subdir independiente_g60_comparacion
```

### 5. Evaluación secundaria del sistema (sin GPU; mismas predicciones de v2.1)
```bash
Q=outputs/exploratory_v20/independiente_g60_sistema
./venvQLoRA/bin/python src/evaluation/plan_two_routes_v21.py --subdir independiente_g60_sistema \
    --label g60_v21_plan_r3 --predictions $P/predictions/dev_v2_exploratorio_g60_v21.jsonl \
    --records $C/casos.jsonl --fixtures $C/fixtures.json
./venvQLoRA/bin/python src/evaluation/evaluate_dev_v2.py --exploratorio --subdir-exploratorio independiente_g60_sistema \
    --label g60_v21_plan_r3 --records $C/casos.jsonl --fixtures $C/fixtures.json \
    --predictions $Q/predictions/dev_v2_exploratorio_g60_v21_plan_r3.jsonl
./venvQLoRA/bin/python src/evaluation/compare_dev_v2.py --exploratorio --permitir-postproceso --records $C/casos.jsonl \
    --reports $(ls $P/metrics/dev_v2_exploratorio_eval_g60_v21_2*.json) \
              $(ls $Q/metrics/dev_v2_exploratorio_eval_g60_v21_plan_r3_2*.json) \
    --predictions $P/predictions/dev_v2_exploratorio_g60_v21.jsonl \
                  $Q/predictions/dev_v2_exploratorio_g60_v21_plan_r3.jsonl \
    --orden g60_v21 g60_v21_plan_r3 --subdir independiente_g60_sistema_comparacion
./.venv_pgtest/bin/python src/evaluation/pg_equivalence/local_server.py stop
```

**Resultados:**

| Evaluación | Resultado | Ubicación |
|---|---|---|
| Principal | `comparacion_<fecha>.json` y `.md` | `outputs/exploratory_v20/independiente_g60_comparacion/` |
| Secundaria | Su propia comparación | `outputs/exploratory_v20/independiente_g60_sistema_comparacion/` |

## Reglas
- Una sola ejecución. Ningún paso se repite para mejorar un resultado; si un paso falla por una causa técnica, se
  documenta y se repite completo.
- Prohibido modificar modelos, planificador, TRAIN, Gold o reglas a partir de estos resultados. Cualquier mejora
  posterior requiere otro conjunto independiente.
- Todo resultado se etiqueta NO_CERTIFICADO. La declaración del autor no es una certificación; no se registra
  ninguna aprobación.
- Límites que deben citarse:
  - un solo autor independiente;
  - una sola semilla de entrenamiento por modelo;
  - decodificación voraz;
  - un único esquema de base de datos.
