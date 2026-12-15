# XiYanSQL v1.8.1 — corrección puntual del candidato v1.8

**No es una versión del modelo entrenada.** Es un nuevo dataset candidato, construido sin modificar v1.7, v1.7.1 ni v1.8.

## Resultado de la revisión

- 400 registros: 100 originales, 240 temporales, 60 estructurales.
- 43 consultas con CTE, derivadas de 13 familias originales. **El defecto de cobertura de CTE no está resuelto.**
- 15 de las 20 variantes `LIMIT 3` carecían de criterio final que identificara de manera única la fila o grupo. Se agregó un desempate con PK o clave del grupo SQL. Otras 5 ya tenían clave única en su ordenación.
- Se examinaron las 60 solicitudes estructurales frente a sus SQL y la implementación del generador. Las transformaciones son estructuralmente coherentes; se requiere revisión de reglas contables, comerciales e inventario.
- No se ejecutó PostgreSQL para esta corrección ni se midió EM/EX. **No se certifican 60 casos como Gold.**
- Los 15 cambios resuelven ambigüedad de empates, pero pueden alterar cuál fila queda tercera cuando exista un empate; esto define un criterio estable, no implica mayor exactitud del modelo.

## Archivos

- `data/processed/v1.8.1_quality_patch/train_xiyansql.jsonl`
- `data/processed/v1.8.1_quality_patch/dataset_manifest.json`
- `configs/qlora_v181_quality_patch.yaml`
- `scripts/verificar_v181.py`
- `audits/v1.8.1_quality_patch/revision_60.csv`
- `audits/v1.8.1_quality_patch/correcciones_15_order_by.csv`

## Instalar (ZIP; Python incorporado en Ubuntu)

Extraer la raíz de este ZIP en `~/proyectos/modeloQLoRA` sin sobrescribir archivos existentes. Luego ejecutar:

```bash
./venvQLoRA/bin/python scripts/verificar_v181.py
```

No ejecutar `--mode full` antes de verificar la corrección financiera y contrastar consultas con PostgreSQL aislado.

## Criterios

- Los únicos cambios de SQL son los 15 desempates de `ORDER BY ... LIMIT 3` listados en `correcciones_15_order_by.csv`.
- Se preservaron IDs, solicitudes, schema/evidence y demás SQL.
- SHA-256 de dataset candidato anterior: `7205cc0217ca632830d008f1a682916b8aa0c2ba15e59af77ee85af460a5cdb8`
- SHA-256 del dataset nuevo: `68141fe2ad2e2d2b34a2e8bb24d1ede4714b59ff08f5ddf666fe2590e59c7557`
- El test congelado no fue leído, y no se usaron preguntas de validación para cambiar el dataset.
