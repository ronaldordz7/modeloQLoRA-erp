# Protocolo: evaluación independiente de v2.1 y v2.1 + planificador r3 (NO_CERTIFICADO)

> **Versión 1 (paquete de 20 casos centrados en el planificador).** Se conserva para trazabilidad. El protocolo definitivo de la comparación de aprendizaje es [PROTOCOLO_EVALUACION_INDEPENDIENTE_V21_G60.md](PROTOCOLO_EVALUACION_INDEPENDIENTE_V21_G60.md).

El sistema que se evalúa quedó pre-registrado **antes** de recibir los casos, en
`data/candidates/v2.1_independent/sistema_congelado.json`. Ese archivo guarda el SHA-256 de:
- los pesos y la configuración del adaptador v2.1;
- el planificador r3 y su catálogo de métricas;
- el generador, la configuración de generación y la plantilla del prompt;
- el evaluador.

Si alguno de esos archivos cambia, `check-system` detiene el proceso.

## 1. Entrega al autor independiente
Entregue solo `data/candidates/v2.1_independent/paquete_autor_v1.tgz` y anote su SHA-256. El autor no debe tener
acceso a `data/`, `outputs/` ni `src/`.

## 2. Validación (las veces que haga falta, sin GPU)
```bash
cd ~/proyectos/modeloQLoRA
./.venv_pgtest/bin/python src/evaluation/pg_equivalence/local_server.py start
export XIYAN_LOCAL_PG_DSN='postgresql://postgres:@/xiyan_eq_local?host=/home/ronaldo/proyectos/modeloQLoRA/.pgdata_xiyan_eq'
./venvQLoRA/bin/python src/benchmarks/independent_v21.py --step validate --submission /ruta/casos_<autor>.jsonl
```
Devuelva al autor solo la sección `problemas` del informe. El informe nunca muestra el material anterior.

## 3. Revisión y congelación (una sola vez)
Revise usted mismo que las preguntas y la `evidence` sean comprensibles. No corrija los Gold ni los resultados
esperados del autor: si algo está mal, devuélvalo al autor. Después:
```bash
./venvQLoRA/bin/python src/benchmarks/independent_v21.py --step freeze \
    --submission /ruta/casos_<autor>.jsonl --revisado-por "<su nombre>"
```
Genera `congelado_v1/` (casos, fixtures y manifiesto con SHA-256) y nunca sobrescribe.

## 4. Evaluación (requiere autorizar la GPU para inferencia)
```bash
C=data/candidates/v2.1_independent/congelado_v1
P=outputs/exploratory_v20
./venvQLoRA/bin/python src/benchmarks/independent_v21.py --step check-system
# (a) MODELO v2.1: una única generación en GPU
./venvQLoRA/bin/python src/evaluation/generate_dev_v2.py --exploratorio --model v21 --label ind21_v21 \
    --subdir-exploratorio independiente_v21_modelo --records $C/casos.jsonl --fixtures $C/fixtures.json
./venvQLoRA/bin/python src/evaluation/evaluate_dev_v2.py --exploratorio --subdir-exploratorio independiente_v21_modelo \
    --label ind21_v21 --records $C/casos.jsonl --fixtures $C/fixtures.json \
    --predictions $P/independiente_v21_modelo/predictions/dev_v2_exploratorio_ind21_v21.jsonl
# (b) SISTEMA v2.1 + planificador r3: las MISMAS predicciones de (a), sin GPU
./venvQLoRA/bin/python src/evaluation/plan_two_routes_v21.py --subdir independiente_v21_sistema --label ind21_v21_plan_r3 \
    --predictions $P/independiente_v21_modelo/predictions/dev_v2_exploratorio_ind21_v21.jsonl \
    --records $C/casos.jsonl --fixtures $C/fixtures.json
./venvQLoRA/bin/python src/evaluation/evaluate_dev_v2.py --exploratorio --subdir-exploratorio independiente_v21_sistema \
    --label ind21_v21_plan_r3 --records $C/casos.jsonl --fixtures $C/fixtures.json \
    --predictions $P/independiente_v21_sistema/predictions/dev_v2_exploratorio_ind21_v21_plan_r3.jsonl
./.venv_pgtest/bin/python src/evaluation/pg_equivalence/local_server.py stop
```

## Reglas
- Se ejecuta una sola vez y se informa el resultado tal como salga, sin repetir la generación ni elegir entre pasadas.
- Las métricas del modelo (`independiente_v21_modelo/`) y las del sistema (`independiente_v21_sistema/`) se
  mantienen separadas.
- Prohibido modificar el modelo, el planificador, el TRAIN o los Gold a partir de estos resultados. Cualquier mejora
  posterior necesita un conjunto nuevo.
- Todo resultado se etiqueta NO_CERTIFICADO.
