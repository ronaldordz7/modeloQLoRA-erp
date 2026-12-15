# XiYanSQL — segregación por alcance contable v1.8.2

Este ZIP **no contiene un modelo nuevo ni garantiza mejora**: separe el dataset existente sin reescribir preguntas ni SQL.

## Contenido

- `data/processed/v1.8.2_accounting_scope/candidatos_contables_86.jsonl`: todos los casos etiquetados `domain=accounting` del v1.8.1; 19 originales, 55 variantes temporales y 12 estructurales todavía no certificadas.
- `data/processed/v1.8.2_accounting_scope/base_contable_74.jsonl`: 19 originales y 55 temporales, omite 12 estructurales sin revisión independiente. No implica Gold plenamente certificado.
- `audits/v1.8.2_accounting_scope/cobertura_400.csv`: trazabilidad completa, sin incluir SQL ni prompts completos.
- `audits/v1.8.2_accounting_scope/manifest.json`: cantidades, métricas, estado de calidad y SHA-256.

## Hallazgo que afecta al proyecto

- El dataset v1.8.1 tiene solo 86/400 ejemplos contables, basados en 19 familias originales.
- **Ningún ejemplo contable declara `saldo_cuenta` como métrica**; predominan débito/crédito y conteos. `SUM(debit)-SUM(credit)` puede indicar movimiento neto deudor pero no sustituye automáticamente un saldo al cierre según naturaleza y saldos iniciales.
- La validación histórica contiene solo **1/7 casos `domain=accounting`**; no sirve como benchmark completo de un nuevo modelo centrado en saldos.
- La base PostgreSQL utilizada por el usuario no encontró `dish` ni `supply` y 77 de 400 consultas SQL dependen de ellas. No se infiere que esas tablas sean erróneas en el esquema lógico original.

## Decisión recomendada

**No ejecutar `--mode full` con estos archivos**. Obtener el esquema operativo que sirve al chatbot y la definición validada de `saldo_cuenta` (naturaleza, saldos iniciales, estados de asiento, rango temporal). Crear casos Gold con ese contrato, separar 20–30 nuevos casos de evaluación y crear ejemplos de entrenamiento independientes. Entonces evaluar base/v1.7 y entrenar v1.8.2.

La extracción debe hacerse sin sobrescribir archivos antiguos. Ninguna validación PostgreSQL se ejecutó al generar este paquete; no incluye `.env`, credenciales, el test histórico ni datos financieros reales.
