# XiYanSQL v1.8 — candidato curado de 400 registros

## Estado

**Candidato experimental, NO certificado como Gold independiente.** No hay resultados de entrenamiento o mejora de precisión todavía. El paquete fue construido a partir de los archivos aportados por el usuario, sin conexión a Neon/PostgreSQL y sin ejecutar una GPU. La auditoría AST previa de 964/964 fue reportada por el usuario; el paquete incluye un verificador para repetir el chequeo sobre el candidato en su WSL.

## Qué cambió frente a v1.7

| Componente | v1.7 original | v1.8 candidato |
|---|---:|---:|
| Gold originales preservados | 100 | 100 |
| Variantes temporales | 300 | 240 |
| Variantes estructurales de v1.7.1 | 0 | 60 |
| Total | 400 | 400 |
| Ejemplos de SQL con CTE | 43 | 43 |

Se conservaron las 30 variantes temporales con CTE y los 13 Gold originales con CTE (43 registros de solo 13 casos originales). Se redujeron 60 variantes temporales sin CTE mediante selección distribuida por origen. Se añadieron 20 variantes `HAVING`, 20 `LIMIT 3` y 20 inversiones de orden `ASC/DESC` tomadas exclusivamente del conjunto de entrenamiento original. Se evitó incluir las 30 variantes `whole_period_metric` (riesgo de similitud estructural con validación y cambio de grano de agregación) y las variantes `reverse_bounded_rank` redundantes. No se utilizó la validación para elegir ejemplos.

Las 60 transformaciones nuevas se comprobaron contra la lógica del generador original: **60/60 correspondieron a su transformación SQL y request esperados**. Esto garantiza coherencia mecánica del cambio, NO que el resultado SQL tenga significado financiero correcto. El informe histórico confirma 564/564 consultas sintéticas ejecutables con PostgreSQL, sin certificación semántica independiente. El nuevo dataset tiene 400 IDs distintos, 400 SQL exactamente distintos, y no comparte IDs ni SQL exactos con los siete casos históricos de validación.

**Importante:** el problema de CTE no se ha resuelto por completo. Los casos con CTE siguen procediendo de 13 plantillas Gold. No corresponde afirmar mejora en F1 de CTE sin nuevos ejemplos Gold semánticamente revisados y un benchmark mayor.

## Qué incluye

- `data/processed/v1.8_curated_candidate/train_xiyansql.jsonl`: nuevo conjunto candidato, **400 ejemplos**.
- `data/processed/v1.8_curated_candidate/dataset_manifest.json`: conteos, procedencia y hashes.
- `configs/qlora_v18_curated_candidate.yaml`: configuración de 1 época, LoRA r=8, alpha=16, dropout=0.05, 4-bit NF4, BF16, batch 1, acumulación 4, LR 1e-4 y seed 42, conservando la validación original de 7 casos.
- `audits/v1.8_curated/trazabilidad_seleccion.csv`: procedencia, inclusión/exclusión y motivo de los 964 registros.
- `audits/v1.8_curated/revisar_60_nuevos.csv`: lista de 60 candidatos estructurales que requieren revisión semántica (sin SQL expuesto en la lista).
- `scripts/verificar_v18.py`: validador de 400 SQL y trazabilidad (solo lectura, sin PostgreSQL).

## Instalación en WSL (no sobrescribe los experimentos anteriores)

El archivo comprimido se descarga primero en Windows y se pasa a WSL. Desde `~/proyectos/modeloQLoRA`:

```bash
# Ajustar al nombre y ruta real del archivo descargado
PAQUETE="/mnt/c/Users/ronal/Downloads/xiyansql-v18-curated-candidate.tar.gz"

tar -tzf "$PAQUETE" | head -30
# Abortar si ya existe la carpeta candidata
if [ -e data/processed/v1.8_curated_candidate ] || [ -e configs/qlora_v18_curated_candidate.yaml ]; then
  echo "ALTO: ya hay archivos v1.8. No se va a sobrescribir nada."
else
  tar -xzf "$PAQUETE" --keep-old-files
fi
```

No se incluyen `.env`, tokens, configuraciones del ERP ni dependencias del sistema. Tampoco se incluyen los 7 casos históricos de validación: la ruta de configuración apunta al archivo ya existente en tu WSL.

## Verificación previa (obligatoria, sin GPU)

```bash
cd ~/proyectos/modeloQLoRA
./venvQLoRA/bin/python scripts/verificar_v18.py
```

Comprobar después los 60 IDs en `audits/v1.8_curated/revisar_60_nuevos.csv`. La clasificación `PENDIENTE` significa que todavía faltan comprobaciones de reglas contables y, idealmente, ejecución diferencial en PostgreSQL **aislado con datos autorizados**. No pasar directamente a un entrenamiento largo sin resolver estos puntos.

## Entrenamiento futuro (NO ejecutado ni recomendado todavía)

Tras aprobar los candidatos y completar evaluaciones suficientemente independientes, el comando técnico del proyecto sería:

```bash
./venvQLoRA/bin/python src/training/train_qlora_xiyansql.py \
  --mode smoke --config configs/qlora_v18_curated_candidate.yaml
```

El comando `--mode full` queda diferido hasta verificar la calidad semántica. No debe sobrescribirse ningún adaptador histórico.

## Metas académicas y límites

Las métricas ya calculadas en 7 casos son útiles para depurar, pero **no** prueban generalización. Las métricas de componentes AST son locales, no equivalen al Exact Match oficial Spider. La EX del informe anterior es histórica, no una reejecución actual. Para concluir mejora se necesita un conjunto Gold independiente más grande (mismo para v1.7 y v1.8), Precision/Recall/F1 por componentes, EM con protocolo explícito, EX en BD de pruebas aislada; para TS y VES son necesarios escenarios de ejecución controlados y un protocolo de eficiencia documentado.

