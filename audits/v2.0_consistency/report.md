# Auditoría contrato JSON ↔ SQL Gold (v2.0, fase 1)

Generado por `src/data/audit_contract_sql_consistency.py`. Sin SQL, valores de filtros ni importes.

## Políticas de referencia

- **P-PROJ-1**: Principio de proyección: identidad/descripción de cada dimensión explícita + métricas (APROBADO por el usuario; columnas concretas pendientes de revisión de negocio).
- **P-ORD-1**: Significado de order_by: [] (sin ORDER BY / orden libre). NO definido en el contrato v1.0.
- **P-ORD-2**: Desempates de ORDER BY no solicitados. NO definido en el contrato v1.0.
- **P-NULL-1**: COALESCE solo si la métrica o las reglas del caso lo exigen (doc. contrato v1.1 §3.3, propuesta).
- **P-TIME-1**: Intervalo semiabierto [start, end_exclusive) sobre la columna temporal del concepto.
- **P-COND-1**: Condiciones resueltas por definiciones confiables (condition_catalog, pendiente de aprobación).
- **P-MET-1**: Métricas según metrics_catalog v0.3 (fuente, agregación, estado).
- **P-SQL-1**: SQL válido en PostgreSQL (sin alias reservados).
- **P-STY-1**: Guía de estilo canónica (alias con AS, literales). Aún no definida.

## gold_100 (100 casos)

Clasificación por caso: `{'CORRECTO': 29, 'CONTRATO_AMBIGUO': 63, 'REQUIERE_REVISION': 8}`

Naturaleza de los errores confirmados: `{}`

| Regla | Conteo por clasificación |
|---|---|
| R01_ORDER_NO_SOLICITADO | {'CONTRATO_AMBIGUO': 43} |
| R02_ORDER_NO_COINCIDE | {'CONTRATO_AMBIGUO': 5} |
| R04_ORDER_DESEMPATE | {'CONTRATO_AMBIGUO': 11} |
| R05_NULLS_ORDER | {'CONTRATO_AMBIGUO': 1} |
| R07_METRICA_NO_PROYECTADA | {'CONTRATO_AMBIGUO': 10} |
| R08_COLUMNA_NO_JUSTIFICADA | {'CONTRATO_AMBIGUO': 60, 'REQUIERE_REVISION': 15} |
| R09_AGREGACION | {'CONTRATO_AMBIGUO': 4} |
| R10_COALESCE | {'CONTRATO_AMBIGUO': 15} |
| R16_ESTILO_ALIAS | {'CORRECTO': 65} |
| R18_CONTRATO | {'CONTRATO_AMBIGUO': 7} |

## staging_v2.0 (400 casos)

Clasificación por caso: `{'CORRECTO': 154, 'CONTRATO_AMBIGUO': 208, 'REQUIERE_REVISION': 38}`

Naturaleza de los errores confirmados: `{}`

| Regla | Conteo por clasificación |
|---|---|
| R01_ORDER_NO_SOLICITADO | {'CONTRATO_AMBIGUO': 135} |
| R02_ORDER_NO_COINCIDE | {'CONTRATO_AMBIGUO': 16} |
| R04_ORDER_DESEMPATE | {'CONTRATO_AMBIGUO': 39} |
| R05_NULLS_ORDER | {'CONTRATO_AMBIGUO': 1} |
| R07_METRICA_NO_PROYECTADA | {'CONTRATO_AMBIGUO': 50} |
| R08_COLUMNA_NO_JUSTIFICADA | {'CONTRATO_AMBIGUO': 232, 'REQUIERE_REVISION': 65} |
| R09_AGREGACION | {'CONTRATO_AMBIGUO': 9} |
| R10_COALESCE | {'CONTRATO_AMBIGUO': 27} |
| R16_ESTILO_ALIAS | {'CORRECTO': 257} |
| R18_CONTRATO | {'CONTRATO_AMBIGUO': 30} |

## Detalle Gold 100 (casos con hallazgos distintos de estilo)

### LB-GOLD-0012 — CONTRATO_AMBIGUO
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'document_number' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0017 — CONTRATO_AMBIGUO
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'document_number' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0023 — CONTRATO_AMBIGUO
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'ruc' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0018 — CONTRATO_AMBIGUO
- `R10_COALESCE` **CONTRATO_AMBIGUO** (CONTRATO): COALESCE en 'sales_payments_total' sin regla que lo exija ni lo prohíba. Corrección: Definir result_rules.null_by_metric (v1.1); si no es 'zero_when_no_rows', quitar COALESCE. Justificación: Sin filas relacionadas cambia NULL por 0; la política de nulos no está definida [P-NULL-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'voucher_type' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'issued_at' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0019 — CONTRATO_AMBIGUO
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'voucher_type' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'issued_at' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0028 — CONTRATO_AMBIGUO
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'voucher_type' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'issued_at' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0029 — CONTRATO_AMBIGUO
- `R02_ORDER_NO_COINCIDE` **CONTRATO_AMBIGUO** (CONTRATO): Orden por la dimensión 'supply': el contrato no define la columna de orden. Corrección: Definir la columna canónica de orden por dimensión. Justificación: La columna elegida pertenece a la identidad de la dimensión [P-ORD-1]

### LB-GOLD-0036 — CONTRATO_AMBIGUO
- `R02_ORDER_NO_COINCIDE` **CONTRATO_AMBIGUO** (CONTRATO): Orden por la dimensión 'supply': el contrato no define la columna de orden. Corrección: Definir la columna canónica de orden por dimensión. Justificación: La columna elegida pertenece a la identidad de la dimensión [P-ORD-1]

### LB-GOLD-0044 — CONTRATO_AMBIGUO
- `R04_ORDER_DESEMPATE` **CONTRATO_AMBIGUO** (CONTRATO): 2 clave(s) de desempate no solicitadas. Corrección: Definir política P-ORD-2; si es 'sin desempates', eliminarlas. Justificación: El contrato v1.0 no regula desempates [P-ORD-2]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'voucher_type' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'issued_at' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'total_amount' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'journal_entry_code' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0045 — CONTRATO_AMBIGUO
- `R04_ORDER_DESEMPATE` **CONTRATO_AMBIGUO** (CONTRATO): 2 clave(s) de desempate no solicitadas. Corrección: Definir política P-ORD-2; si es 'sin desempates', eliminarlas. Justificación: El contrato v1.0 no regula desempates [P-ORD-2]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'voucher_type' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'issued_at' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'total_amount' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'journal_entry_code' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0005 — CONTRATO_AMBIGUO
- `R10_COALESCE` **CONTRATO_AMBIGUO** (CONTRATO): COALESCE en 'total_debit' sin regla que lo exija ni lo prohíba. Corrección: Definir result_rules.null_by_metric (v1.1); si no es 'zero_when_no_rows', quitar COALESCE. Justificación: Sin filas relacionadas cambia NULL por 0; la política de nulos no está definida [P-NULL-1]
- `R10_COALESCE` **CONTRATO_AMBIGUO** (CONTRATO): COALESCE en 'total_credit' sin regla que lo exija ni lo prohíba. Corrección: Definir result_rules.null_by_metric (v1.1); si no es 'zero_when_no_rows', quitar COALESCE. Justificación: Sin filas relacionadas cambia NULL por 0; la política de nulos no está definida [P-NULL-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'voucher_type' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'issued_at' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0049 — CONTRATO_AMBIGUO
- `R10_COALESCE` **CONTRATO_AMBIGUO** (CONTRATO): COALESCE en 'total_debit' sin regla que lo exija ni lo prohíba. Corrección: Definir result_rules.null_by_metric (v1.1); si no es 'zero_when_no_rows', quitar COALESCE. Justificación: Sin filas relacionadas cambia NULL por 0; la política de nulos no está definida [P-NULL-1]
- `R10_COALESCE` **CONTRATO_AMBIGUO** (CONTRATO): COALESCE en 'total_credit' sin regla que lo exija ni lo prohíba. Corrección: Definir result_rules.null_by_metric (v1.1); si no es 'zero_when_no_rows', quitar COALESCE. Justificación: Sin filas relacionadas cambia NULL por 0; la política de nulos no está definida [P-NULL-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'voucher_type' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'issued_at' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0030 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]

### LB-GOLD-0031 — CONTRATO_AMBIGUO
- `R04_ORDER_DESEMPATE` **CONTRATO_AMBIGUO** (CONTRATO): 1 clave(s) de desempate no solicitadas. Corrección: Definir política P-ORD-2; si es 'sin desempates', eliminarlas. Justificación: El contrato v1.0 no regula desempates [P-ORD-2]

### LB-GOLD-0040 — REQUIERE_REVISION
- `R04_ORDER_DESEMPATE` **CONTRATO_AMBIGUO** (CONTRATO): 2 clave(s) de desempate no solicitadas. Corrección: Definir política P-ORD-2; si es 'sin desempates', eliminarlas. Justificación: El contrato v1.0 no regula desempates [P-ORD-2]
- `R07_METRICA_NO_PROYECTADA` **CONTRATO_AMBIGUO** (CONTRATO): 'total_debit' (agregada en el catálogo) pedida en un listado; el SQL devuelve la columna fila a fila. Corrección: Decidir: renombrar la métrica a una de línea o agregar por entidad. Justificación: intent=list con métrica agregada es contradictorio en el contrato [P-MET-1]
- `R07_METRICA_NO_PROYECTADA` **CONTRATO_AMBIGUO** (CONTRATO): 'total_credit' (agregada en el catálogo) pedida en un listado; el SQL devuelve la columna fila a fila. Corrección: Decidir: renombrar la métrica a una de línea o agregar por entidad. Justificación: intent=list con métrica agregada es contradictorio en el contrato [P-MET-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'journal_entry_code' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **REQUIERE_REVISION** (PROYECCION): Columna 'description' es atributo del sujeto 'accounting_account' (no de una dimensión). Corrección: Decidir si el principio de proyección se extiende al sujeto; si no, eliminarla. Justificación: El principio aprobado cubre dimensiones y métricas, no atributos del sujeto [P-PROJ-1]

### LB-GOLD-0041 — CONTRATO_AMBIGUO
- `R02_ORDER_NO_COINCIDE` **CONTRATO_AMBIGUO** (CONTRATO): Orden por la dimensión 'accounting_account': el contrato no define la columna de orden. Corrección: Definir la columna canónica de orden por dimensión. Justificación: La columna elegida pertenece a la identidad de la dimensión [P-ORD-1]

### LB-GOLD-0050 — CONTRATO_AMBIGUO
- `R04_ORDER_DESEMPATE` **CONTRATO_AMBIGUO** (CONTRATO): 1 clave(s) de desempate no solicitadas. Corrección: Definir política P-ORD-2; si es 'sin desempates', eliminarlas. Justificación: El contrato v1.0 no regula desempates [P-ORD-2]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'voucher_type' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'issued_at' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'subtotal' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'igv' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0051 — CONTRATO_AMBIGUO
- `R02_ORDER_NO_COINCIDE` **CONTRATO_AMBIGUO** (CONTRATO): order_by usa 'total_amount', que no es métrica, dimensión ni campo conocido del contrato. Corrección: Corregir el campo de orden en la solicitud. Justificación: Inconsistencia interna del contrato; el SQL no puede derivarse de forma única [P-ORD-1]
- `R04_ORDER_DESEMPATE` **CONTRATO_AMBIGUO** (CONTRATO): 1 clave(s) de desempate no solicitadas. Corrección: Definir política P-ORD-2; si es 'sin desempates', eliminarlas. Justificación: El contrato v1.0 no regula desempates [P-ORD-2]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'voucher_type' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'issued_at' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0053 — CONTRATO_AMBIGUO
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'document_number' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0054 — CONTRATO_AMBIGUO
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'document_number' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0055 — CONTRATO_AMBIGUO
- `R04_ORDER_DESEMPATE` **CONTRATO_AMBIGUO** (CONTRATO): 1 clave(s) de desempate no solicitadas. Corrección: Definir política P-ORD-2; si es 'sin desempates', eliminarlas. Justificación: El contrato v1.0 no regula desempates [P-ORD-2]

### LB-GOLD-0057 — CONTRATO_AMBIGUO
- `R02_ORDER_NO_COINCIDE` **CONTRATO_AMBIGUO** (CONTRATO): order_by usa 'dish_revenue', que no es métrica, dimensión ni campo conocido del contrato. Corrección: Corregir el campo de orden en la solicitud. Justificación: Inconsistencia interna del contrato; el SQL no puede derivarse de forma única [P-ORD-1]

### LB-GOLD-0059 — CONTRATO_AMBIGUO
- `R04_ORDER_DESEMPATE` **CONTRATO_AMBIGUO** (CONTRATO): 1 clave(s) de desempate no solicitadas. Corrección: Definir política P-ORD-2; si es 'sin desempates', eliminarlas. Justificación: El contrato v1.0 no regula desempates [P-ORD-2]

### LB-GOLD-0061 — CONTRATO_AMBIGUO
- `R18_CONTRATO` **CONTRATO_AMBIGUO** (CONTRATO): intent=comparison con comparison=null. Corrección: Declarar la relación de comparación (v1.1 §3.5). Justificación: No inferir la comparación desde los alias del SQL Gold [P-MET-1]
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'voucher_type' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'issued_at' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0062 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'voucher_type' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'issued_at' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0064 — CONTRATO_AMBIGUO
- `R04_ORDER_DESEMPATE` **CONTRATO_AMBIGUO** (CONTRATO): 1 clave(s) de desempate no solicitadas. Corrección: Definir política P-ORD-2; si es 'sin desempates', eliminarlas. Justificación: El contrato v1.0 no regula desempates [P-ORD-2]
- `R05_NULLS_ORDER` **CONTRATO_AMBIGUO** (CONTRATO): NULLS FIRST/LAST explícito sin regla en contrato/evidencia. Corrección: Definir política de nulos en el orden. Justificación: Solo cambia la posición de filas con NULL [P-ORD-1]

### LB-GOLD-0065 — CONTRATO_AMBIGUO
- `R18_CONTRATO` **CONTRATO_AMBIGUO** (CONTRATO): intent=comparison con comparison=null. Corrección: Declarar la relación de comparación (v1.1 §3.5). Justificación: No inferir la comparación desde los alias del SQL Gold [P-MET-1]
- `R04_ORDER_DESEMPATE` **CONTRATO_AMBIGUO** (CONTRATO): 1 clave(s) de desempate no solicitadas. Corrección: Definir política P-ORD-2; si es 'sin desempates', eliminarlas. Justificación: El contrato v1.0 no regula desempates [P-ORD-2]

### LB-GOLD-0066 — REQUIERE_REVISION
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R09_AGREGACION` **CONTRATO_AMBIGUO** (CONTRATO): 'ordered_quantity' (agregación SUM) devuelta fila a fila en un listado. Corrección: Aclarar si la métrica es de línea o agregada. Justificación: Contrato contradictorio [P-MET-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (CONTRATO): Columna 'purchase_order_item_id' es identidad del sujeto 'purchase_order_item'. Corrección: Decidir si los listados incluyen la identidad del sujeto. Justificación: El principio aprobado solo cubre dimensiones explícitas [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **REQUIERE_REVISION** (PROYECCION): Columna 'received_quantity' es atributo del sujeto 'purchase_order_item' (no de una dimensión). Corrección: Decidir si el principio de proyección se extiende al sujeto; si no, eliminarla. Justificación: El principio aprobado cubre dimensiones y métricas, no atributos del sujeto [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **REQUIERE_REVISION** (PROYECCION): Columna 'unit_price' es atributo del sujeto 'purchase_order_item' (no de una dimensión). Corrección: Decidir si el principio de proyección se extiende al sujeto; si no, eliminarla. Justificación: El principio aprobado cubre dimensiones y métricas, no atributos del sujeto [P-PROJ-1]

### LB-GOLD-0067 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]

### LB-GOLD-0068 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY + LIMIT con order_by=[]: el orden decide qué filas se devuelven. Corrección: Declarar el orden en order_by. Justificación: Sin orden declarado el resultado no es determinista [P-ORD-1]

### LB-GOLD-0069 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'ruc' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0070 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R09_AGREGACION` **CONTRATO_AMBIGUO** (CONTRATO): 'purchase_invoiced_total' (agregación SUM) devuelta fila a fila en un listado. Corrección: Aclarar si la métrica es de línea o agregada. Justificación: Contrato contradictorio [P-MET-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'voucher_type' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'issued_at' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'ruc' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0071 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'ruc' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0072 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]

### LB-GOLD-0073 — CONTRATO_AMBIGUO
- `R18_CONTRATO` **CONTRATO_AMBIGUO** (CONTRATO): intent=comparison con comparison=null. Corrección: Declarar la relación de comparación (v1.1 §3.5). Justificación: No inferir la comparación desde los alias del SQL Gold [P-MET-1]
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'voucher_type' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'issued_at' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0074 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'voucher_type' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'issued_at' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0075 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]

### LB-GOLD-0078 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'type' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0079 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'type' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0080 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'type' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0081 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'type' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0082 — CONTRATO_AMBIGUO
- `R04_ORDER_DESEMPATE` **CONTRATO_AMBIGUO** (CONTRATO): 1 clave(s) de desempate no solicitadas (con LIMIT: afectan qué filas se devuelven en empates). Corrección: Definir política P-ORD-2; si es 'sin desempates', eliminarlas. Justificación: El contrato v1.0 no regula desempates [P-ORD-2]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'type' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0083 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]

### LB-GOLD-0084 — REQUIERE_REVISION
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (CONTRATO): Columna 'id' es identidad del sujeto 'inventory_movement'. Corrección: Decidir si los listados incluyen la identidad del sujeto. Justificación: El principio aprobado solo cubre dimensiones explícitas [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **REQUIERE_REVISION** (PROYECCION): Columna 'unit_cost' es atributo del sujeto 'inventory_movement' (no de una dimensión). Corrección: Decidir si el principio de proyección se extiende al sujeto; si no, eliminarla. Justificación: El principio aprobado cubre dimensiones y métricas, no atributos del sujeto [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **REQUIERE_REVISION** (PROYECCION): Columna 'reason' es atributo del sujeto 'inventory_movement' (no de una dimensión). Corrección: Decidir si el principio de proyección se extiende al sujeto; si no, eliminarla. Justificación: El principio aprobado cubre dimensiones y métricas, no atributos del sujeto [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **REQUIERE_REVISION** (PROYECCION): Columna 'moved_at' es atributo del sujeto 'inventory_movement' (no de una dimensión). Corrección: Decidir si el principio de proyección se extiende al sujeto; si no, eliminarla. Justificación: El principio aprobado cubre dimensiones y métricas, no atributos del sujeto [P-PROJ-1]

### LB-GOLD-0085 — REQUIERE_REVISION
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (CONTRATO): Columna 'id' es identidad del sujeto 'inventory_movement'. Corrección: Decidir si los listados incluyen la identidad del sujeto. Justificación: El principio aprobado solo cubre dimensiones explícitas [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **REQUIERE_REVISION** (PROYECCION): Columna 'unit_cost' es atributo del sujeto 'inventory_movement' (no de una dimensión). Corrección: Decidir si el principio de proyección se extiende al sujeto; si no, eliminarla. Justificación: El principio aprobado cubre dimensiones y métricas, no atributos del sujeto [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **REQUIERE_REVISION** (PROYECCION): Columna 'reason' es atributo del sujeto 'inventory_movement' (no de una dimensión). Corrección: Decidir si el principio de proyección se extiende al sujeto; si no, eliminarla. Justificación: El principio aprobado cubre dimensiones y métricas, no atributos del sujeto [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **REQUIERE_REVISION** (PROYECCION): Columna 'moved_at' es atributo del sujeto 'inventory_movement' (no de una dimensión). Corrección: Decidir si el principio de proyección se extiende al sujeto; si no, eliminarla. Justificación: El principio aprobado cubre dimensiones y métricas, no atributos del sujeto [P-PROJ-1]

### LB-GOLD-0086 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]

### LB-GOLD-0087 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]

### LB-GOLD-0088 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]

### LB-GOLD-0089 — REQUIERE_REVISION
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R07_METRICA_NO_PROYECTADA` **CONTRATO_AMBIGUO** (CONTRATO): 'total_debit' (agregada en el catálogo) pedida en un listado; el SQL devuelve la columna fila a fila. Corrección: Decidir: renombrar la métrica a una de línea o agregar por entidad. Justificación: intent=list con métrica agregada es contradictorio en el contrato [P-MET-1]
- `R07_METRICA_NO_PROYECTADA` **CONTRATO_AMBIGUO** (CONTRATO): 'total_credit' (agregada en el catálogo) pedida en un listado; el SQL devuelve la columna fila a fila. Corrección: Decidir: renombrar la métrica a una de línea o agregar por entidad. Justificación: intent=list con métrica agregada es contradictorio en el contrato [P-MET-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'journal_entry_code' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **REQUIERE_REVISION** (PROYECCION): Columna 'description' es atributo del sujeto 'accounting_account' (no de una dimensión). Corrección: Decidir si el principio de proyección se extiende al sujeto; si no, eliminarla. Justificación: El principio aprobado cubre dimensiones y métricas, no atributos del sujeto [P-PROJ-1]

### LB-GOLD-0090 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]

### LB-GOLD-0091 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]

### LB-GOLD-0092 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]

### LB-GOLD-0093 — REQUIERE_REVISION
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R07_METRICA_NO_PROYECTADA` **CONTRATO_AMBIGUO** (CONTRATO): 'total_debit' (agregada en el catálogo) pedida en un listado; el SQL devuelve la columna fila a fila. Corrección: Decidir: renombrar la métrica a una de línea o agregar por entidad. Justificación: intent=list con métrica agregada es contradictorio en el contrato [P-MET-1]
- `R07_METRICA_NO_PROYECTADA` **CONTRATO_AMBIGUO** (CONTRATO): 'total_credit' (agregada en el catálogo) pedida en un listado; el SQL devuelve la columna fila a fila. Corrección: Decidir: renombrar la métrica a una de línea o agregar por entidad. Justificación: intent=list con métrica agregada es contradictorio en el contrato [P-MET-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'code' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **REQUIERE_REVISION** (PROYECCION): Columna 'detail_id' es atributo del sujeto 'journal_entry_detail' (no de una dimensión). Corrección: Decidir si el principio de proyección se extiende al sujeto; si no, eliminarla. Justificación: El principio aprobado cubre dimensiones y métricas, no atributos del sujeto [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **REQUIERE_REVISION** (PROYECCION): Columna 'description' es atributo del sujeto 'journal_entry_detail' (no de una dimensión). Corrección: Decidir si el principio de proyección se extiende al sujeto; si no, eliminarla. Justificación: El principio aprobado cubre dimensiones y métricas, no atributos del sujeto [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **REQUIERE_REVISION** (PROYECCION): Columna 'account_id' es atributo del sujeto 'journal_entry_detail' (no de una dimensión). Corrección: Decidir si el principio de proyección se extiende al sujeto; si no, eliminarla. Justificación: El principio aprobado cubre dimensiones y métricas, no atributos del sujeto [P-PROJ-1]

### LB-GOLD-0094 — REQUIERE_REVISION
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R07_METRICA_NO_PROYECTADA` **CONTRATO_AMBIGUO** (CONTRATO): 'total_debit' (agregada en el catálogo) pedida en un listado; el SQL devuelve la columna fila a fila. Corrección: Decidir: renombrar la métrica a una de línea o agregar por entidad. Justificación: intent=list con métrica agregada es contradictorio en el contrato [P-MET-1]
- `R07_METRICA_NO_PROYECTADA` **CONTRATO_AMBIGUO** (CONTRATO): 'total_credit' (agregada en el catálogo) pedida en un listado; el SQL devuelve la columna fila a fila. Corrección: Decidir: renombrar la métrica a una de línea o agregar por entidad. Justificación: intent=list con métrica agregada es contradictorio en el contrato [P-MET-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'journal_entry_code' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **REQUIERE_REVISION** (PROYECCION): Columna 'description' es atributo del sujeto 'journal_entry_detail' (no de una dimensión). Corrección: Decidir si el principio de proyección se extiende al sujeto; si no, eliminarla. Justificación: El principio aprobado cubre dimensiones y métricas, no atributos del sujeto [P-PROJ-1]

### LB-GOLD-0095 — REQUIERE_REVISION
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R07_METRICA_NO_PROYECTADA` **CONTRATO_AMBIGUO** (CONTRATO): 'total_debit' (agregada en el catálogo) pedida en un listado; el SQL devuelve la columna fila a fila. Corrección: Decidir: renombrar la métrica a una de línea o agregar por entidad. Justificación: intent=list con métrica agregada es contradictorio en el contrato [P-MET-1]
- `R07_METRICA_NO_PROYECTADA` **CONTRATO_AMBIGUO** (CONTRATO): 'total_credit' (agregada en el catálogo) pedida en un listado; el SQL devuelve la columna fila a fila. Corrección: Decidir: renombrar la métrica a una de línea o agregar por entidad. Justificación: intent=list con métrica agregada es contradictorio en el contrato [P-MET-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'journal_entry_code' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **REQUIERE_REVISION** (PROYECCION): Columna 'description' es atributo del sujeto 'journal_entry_detail' (no de una dimensión). Corrección: Decidir si el principio de proyección se extiende al sujeto; si no, eliminarla. Justificación: El principio aprobado cubre dimensiones y métricas, no atributos del sujeto [P-PROJ-1]

### LB-GOLD-0096 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'type' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0097 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]

### LB-GOLD-0099 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]

### LB-GOLD-0100 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R10_COALESCE` **CONTRATO_AMBIGUO** (CONTRATO): COALESCE en 'sales_payments_total' sin regla que lo exija ni lo prohíba. Corrección: Definir result_rules.null_by_metric (v1.1); si no es 'zero_when_no_rows', quitar COALESCE. Justificación: Sin filas relacionadas cambia NULL por 0; la política de nulos no está definida [P-NULL-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'document_number' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0101 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R10_COALESCE` **CONTRATO_AMBIGUO** (CONTRATO): COALESCE en 'purchase_payments_total' sin regla que lo exija ni lo prohíba. Corrección: Definir result_rules.null_by_metric (v1.1); si no es 'zero_when_no_rows', quitar COALESCE. Justificación: Sin filas relacionadas cambia NULL por 0; la política de nulos no está definida [P-NULL-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'ruc' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0102 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R10_COALESCE` **CONTRATO_AMBIGUO** (CONTRATO): COALESCE en 'sales_payments_total' sin regla que lo exija ni lo prohíba. Corrección: Definir result_rules.null_by_metric (v1.1); si no es 'zero_when_no_rows', quitar COALESCE. Justificación: Sin filas relacionadas cambia NULL por 0; la política de nulos no está definida [P-NULL-1]
- `R10_COALESCE` **CONTRATO_AMBIGUO** (CONTRATO): COALESCE en 'total_debit' sin regla que lo exija ni lo prohíba. Corrección: Definir result_rules.null_by_metric (v1.1); si no es 'zero_when_no_rows', quitar COALESCE. Justificación: Sin filas relacionadas cambia NULL por 0; la política de nulos no está definida [P-NULL-1]
- `R10_COALESCE` **CONTRATO_AMBIGUO** (CONTRATO): COALESCE en 'total_credit' sin regla que lo exija ni lo prohíba. Corrección: Definir result_rules.null_by_metric (v1.1); si no es 'zero_when_no_rows', quitar COALESCE. Justificación: Sin filas relacionadas cambia NULL por 0; la política de nulos no está definida [P-NULL-1]

### LB-GOLD-0103 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R09_AGREGACION` **CONTRATO_AMBIGUO** (CONTRATO): 'purchase_invoiced_total' (agregación SUM) devuelta fila a fila en un listado. Corrección: Aclarar si la métrica es de línea o agregada. Justificación: Contrato contradictorio [P-MET-1]
- `R10_COALESCE` **CONTRATO_AMBIGUO** (CONTRATO): COALESCE en 'purchase_payments_total' sin regla que lo exija ni lo prohíba. Corrección: Definir result_rules.null_by_metric (v1.1); si no es 'zero_when_no_rows', quitar COALESCE. Justificación: Sin filas relacionadas cambia NULL por 0; la política de nulos no está definida [P-NULL-1]
- `R10_COALESCE` **CONTRATO_AMBIGUO** (CONTRATO): COALESCE en 'total_debit' sin regla que lo exija ni lo prohíba. Corrección: Definir result_rules.null_by_metric (v1.1); si no es 'zero_when_no_rows', quitar COALESCE. Justificación: Sin filas relacionadas cambia NULL por 0; la política de nulos no está definida [P-NULL-1]
- `R10_COALESCE` **CONTRATO_AMBIGUO** (CONTRATO): COALESCE en 'total_credit' sin regla que lo exija ni lo prohíba. Corrección: Definir result_rules.null_by_metric (v1.1); si no es 'zero_when_no_rows', quitar COALESCE. Justificación: Sin filas relacionadas cambia NULL por 0; la política de nulos no está definida [P-NULL-1]

### LB-GOLD-0104 — CONTRATO_AMBIGUO
- `R18_CONTRATO` **CONTRATO_AMBIGUO** (CONTRATO): intent=comparison con comparison=null. Corrección: Declarar la relación de comparación (v1.1 §3.5). Justificación: No inferir la comparación desde los alias del SQL Gold [P-MET-1]

### LB-GOLD-0105 — CONTRATO_AMBIGUO
- `R18_CONTRATO` **CONTRATO_AMBIGUO** (CONTRATO): intent=comparison con comparison=null. Corrección: Declarar la relación de comparación (v1.1 §3.5). Justificación: No inferir la comparación desde los alias del SQL Gold [P-MET-1]

### LB-GOLD-0106 — CONTRATO_AMBIGUO
- `R18_CONTRATO` **CONTRATO_AMBIGUO** (CONTRATO): intent=comparison con comparison=null. Corrección: Declarar la relación de comparación (v1.1 §3.5). Justificación: No inferir la comparación desde los alias del SQL Gold [P-MET-1]

### LB-GOLD-0107 — CONTRATO_AMBIGUO
- `R18_CONTRATO` **CONTRATO_AMBIGUO** (CONTRATO): intent=comparison con comparison=null. Corrección: Declarar la relación de comparación (v1.1 §3.5). Justificación: No inferir la comparación desde los alias del SQL Gold [P-MET-1]
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]

### LB-GOLD-0108 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'document_number' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0109 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R08_COLUMNA_NO_JUSTIFICADA` **CONTRATO_AMBIGUO** (PROYECCION): Columna 'ruc' es atributo adicional de una dimensión (fuera de los campos por defecto). Corrección: Eliminarla, o añadirla a los campos por defecto de la dimensión. Justificación: Columnas por dimensión pendientes de revisión de negocio [P-PROJ-1]

### LB-GOLD-0112 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R10_COALESCE` **CONTRATO_AMBIGUO** (CONTRATO): COALESCE en 'sales_payments_total' sin regla que lo exija ni lo prohíba. Corrección: Definir result_rules.null_by_metric (v1.1); si no es 'zero_when_no_rows', quitar COALESCE. Justificación: Sin filas relacionadas cambia NULL por 0; la política de nulos no está definida [P-NULL-1]

### LB-GOLD-0113 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]
- `R09_AGREGACION` **CONTRATO_AMBIGUO** (CONTRATO): 'purchase_invoiced_total' (agregación SUM) devuelta fila a fila en un listado. Corrección: Aclarar si la métrica es de línea o agregada. Justificación: Contrato contradictorio [P-MET-1]
- `R10_COALESCE` **CONTRATO_AMBIGUO** (CONTRATO): COALESCE en 'purchase_payments_total' sin regla que lo exija ni lo prohíba. Corrección: Definir result_rules.null_by_metric (v1.1); si no es 'zero_when_no_rows', quitar COALESCE. Justificación: Sin filas relacionadas cambia NULL por 0; la política de nulos no está definida [P-NULL-1]

### LB-GOLD-0114 — CONTRATO_AMBIGUO
- `R01_ORDER_NO_SOLICITADO` **CONTRATO_AMBIGUO** (CONTRATO): ORDER BY presente con order_by=[]; el contrato v1.0 no define si [] prohíbe ordenar. Corrección: Si se aprueba P-ORD-1 ('[]' = sin ORDER BY): eliminar ORDER BY. Justificación: No cambia el conjunto de filas; sí cambia EM/F1 y enseña a ordenar sin petición [P-ORD-1]

