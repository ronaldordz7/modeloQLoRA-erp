# Contrato de solicitud Text-to-SQL — propuesta v1.1

**Proyecto:** modeloQLoRA / Los Betos  
**Estado:** diseño propuesto; **NO** aplicado al dataset  
**Origen de análisis:** `data/raw/xiyansql_v1.6.3/splits/train_100.jsonl` y `rules/metrics_catalog_v0.3.json`.

## 1. Propósito

Mantener la alternativa B: pregunta del usuario → interpretación de intención → solicitud JSON canónica → XiYanSQL (request + db_schema + evidence) → SQL PostgreSQL. El objetivo de v1.1 es hacer explícita la **proyección**, las **condiciones**, el **tratamiento de nulos** y los **períodos multisource** sin alterar los casos Gold.

**No confundir:** el formato JSON es texto tokenizado por XiYanSQL; no implica un intérprete JSON nativo. El modelo tiene que aprender a obedecer sus campos.

## 2. Compatibilidad

Se conservan los campos del contrato v1.0: `domain`, `intent`, `subject`, `metrics`, `dimensions`, `conditions`, `filters`, `time`, `group_by`, `order_by`, `limit`, `comparison`.

Campos **propuestos** (aún no existentes en v1.6.3):

| Campo | Tipo | Regla |
|---|---|---|
| `output_fields` | lista de identificadores | Columnas de origen totalmente calificadas (`tabla.columna`) y/o IDs de métricas habilitadas. Orden significativo; política de proyección por defecto aprobada para dimensiones explícitas, siempre que sus columnas estén disponibles y autorizadas. |
| `condition_semantics` | diccionario `{codigo: significado}` | Significados procedentes de un registro de reglas **confiable**, no del texto libre enviado por el usuario. |
| `result_rules` | objeto | Políticas por **métrica** para `NULL`, presencia de filas sin relaciones y protección contra multiplicación de filas al unir agregados. No aplicar `COALESCE` globalmente. |
| `time_sources` | lista de objetos | Vinculación explícita de una métrica a su columna temporal si diferentes fuentes se filtran en el mismo período. |

`contract_version: "1.1"` debe incorporarse al **envoltorio de la solicitud normalizada**, no interpretarse como una columna SQL.

### Ejemplo A: bajo stock

Ejemplo de contrato enriquecido; la expresión se obtiene de una definición autorizada y el usuario final **no** la escribe:

```json
{
  "contract_version": "1.1",
  "request": {
    "domain": "inventory",
    "intent": "list",
    "subject": "supply",
    "metrics": ["current_stock", "minimum_stock"],
    "dimensions": ["supply"],
    "conditions": ["low_stock"],
    "filters": [],
    "time": null,
    "group_by": [],
    "order_by": [{"field": "current_stock", "direction": "asc"}],
    "limit": null,
    "comparison": null,
    "output_fields": [
      "supply.id",
      "supply.name",
      "supply.unit_of_measure",
      "current_stock",
      "minimum_stock"
    ],
    "condition_semantics": {
      "low_stock": "supply.current_stock <= supply.minimum_stock"
    },
    "result_rules": {},
    "time_sources": []
  }
}
```

### Ejemplo B: comparación de facturación frente a cobros

Ejemplo de **extensiones propuestas** para una solicitud previamente normalizada. Se omiten los campos v1.0 no afectados:

```json
{
  "output_fields": ["invoiced_sales_total", "sales_payments_total"],
  "condition_semantics": {
    "same_calendar_period": "aplicar el intervalo [start, end_exclusive) a cada origen temporal correspondiente"
  },
  "time_sources": [
    {"metric": "invoiced_sales_total", "field": "sales_invoice.issued_at"},
    {"metric": "sales_payments_total", "field": "sales_payment.paid_at"}
  ],
  "result_rules": {
    "null_by_metric": {
      "invoiced_sales_total": "zero_when_no_rows",
      "sales_payments_total": "zero_when_no_rows"
    },
    "aggregate_sources_independently": true
  }
}
```

La indicación de agregación independiente evita la multiplicación de facturas al unir múltiples pagos, pero debe estar sustentada por la regla de negocio de cada caso.

## 3. Decisiones semánticas obligatorias

1. **Campos de salida:** para solicitudes con dimensiones explícitas, utilizar identificadores y campos descriptivos autorizados de cada dimensión **existentes en el `db_schema` del caso** seguidos de métricas solicitadas, sin duplicados. Las dimensiones escalares (`voucher_type`, `book`, etc.) sólo se resuelven cuando existe exactamente una columna cualificada que corresponda. Un agregado/comparación escalar sin dimensiones puede devolver solamente las métricas. Si una dimensión no está catalogada, es ambigua o carece de campos disponibles, **bloquear y revisar**: no copiar columnas desde el SQL Gold.

   **Aprobación registrada:** el usuario aprobó este principio de proyección por defecto. Las tablas/columnas del borrador JSON constituyen una propuesta basada en esquema disponible; no implican aprobación de todas las reglas contables, condiciones, fechas ni del contrato completo. `approval_status` y los bloqueos de `--build` se mantienen sin cambios.
2. **Condiciones codificadas:** resolverlas mediante definiciones de confianza. Por ejemplo: `low_stock` → `supply.current_stock <= supply.minimum_stock`; `quantity_received_recorded` → `purchase_order_item.quantity_received IS NOT NULL`. Requerir una única definición por código o una definición condicionada explícitamente por contexto.
3. **Política de nulos:** no reinterpretar `quantity_received IS NULL` como cero. `COALESCE` solo si la definición de la métrica o las reglas del caso lo exigen.
4. **Fuentes temporales:** un período compartido no significa una única columna fecha. Especificar por métrica el campo de fecha autorizado.
5. **Comparaciones:** `intent="comparison"` requiere una relación explícita de métricas/operación; no inferir automáticamente `comparison` a partir de los alias SQL del Gold.
6. **Autorización:** no permitir métricas `blocked`. Las métricas `limited` únicamente en los usos permitidos; `inventory_movement_quantity` no reconstruye el stock.
7. **Seguridad:** verificar esquemas y métricas contra registros de confianza; parametrizar los valores de los filtros en el backend cuando corresponda; validar y limitar la ejecución de SQL generado, con rol PostgreSQL de solo lectura.

## 4. Proceso de migración sin fuga de información

1. Conservar **intactos** `data/raw/xiyansql_v1.6.3/`, `validation_7_frozen.jsonl` y `test_7_frozen.jsonl`.
2. Auditar **solo train_100** y el catálogo con `src/data/audit_contract_v1_1.py`.
3. Construir una tabla/registro confiable de condiciones, atributos de presentación y políticas por métrica; resolver ambigüedades mediante documentación de negocio o revisión humana.
4. Crear un conversor determinista para producir `data/processed/v1.1/` **solo cuando** los campos nuevos tengan definición comprobada. No utilizar el SQL Gold como fuente de los campos de entrada.
5. Mantener exactamente la misma serialización, plantilla de chat y evidencia en entrenamiento/inferencia. Guardar versión del contrato y hashes del conjunto transformado.
6. Comparar sobre un conjunto de desarrollo nuevo con casos controlados, sin optimizar sobre el test congelado. Medir exactitud semántica/por ejecución, faltantes de columnas, violaciones de condiciones y latencia extremo a extremo.


## 4.1. Resolución temporal del borrador

- `time.concept` específico: se conserva el mapeo ya declarado en `time_concepts` y se valida contra `db_schema`.
- `time.concept == "date"` con **una única columna `DATE`/`TIMESTAMP`**: se propone esa columna y se marca `single_temporal_field_requires_business_approval`. Unicidad en un esquema no equivale a semántica de negocio aprobada.
- `time.concept == "date"` con **dos o más columnas temporales**: se requiere un perfil declarativo en `time_profiles_by_subject`, con fuentes y alcances explícitos (`entity_population`, `metric`, `metric_group`, `linked_payment_period`). La coincidencia de sujeto, métricas y condiciones y la existencia de campos son obligatorias.
- Nunca se asigna automáticamente `paid_at` a todas las métricas: facturación, pagos y existencia de asientos usan calendarios diferentes. Para facturas seleccionadas con pagos vinculados, la fecha de factura puede definir la población sin filtrar `paid_at`; para reglas de doble período se especifican ambos.
- Los perfiles permanecen `pending_business_review`; ninguna selección queda aprobada solo por pasar las pruebas. La vista previa no escribe datos.
- Las fuentes candidatas son interpretaciones de las reglas textuales y los esquemas del conjunto **train**. Exigen revisión contra reglas de negocio oficiales antes de emplearse en entrenamiento o producción.

## 5. Criterio de avance

No iniciar entrenamiento QLoRA v1.1/v1.7 hasta que el conversor produzca entradas completas, se compruebe la compatibilidad de la plantilla de inferencia y exista evaluación funcional reproducible. El experimento base v1.6.3 (A: 5/7, B: 3/7 en una instantánea de PostgreSQL) es **diagnóstico**, no una demostración de superioridad estable.

## 4.2. Dimensiones especiales del borrador

Las dimensiones `supply_type`, `payment_day`, `journal_entry_date`, `child_account`,
`parent_account`, `source_type` y `accounting_status` requieren una política
**tipada** de origen, no la regla genérica «nombre de dimensión = columna SQL».

- `supply_type`: columna física `supply.type`, con conteo de insumos; no sumar existencias entre unidades incompatibles.
- `payment_day`: truncamiento al día calendario de `sales_payment.paid_at` (`grain=day`).
- `journal_entry_date`: agrupación diaria por `journal_entry.entry_date` (DATE).
- `child_account`/`parent_account`: dos roles de `accounting_account` vinculados por `parent_id`; el padre es opcional. Los nombres de rol que aparecen en `output_fields` **no son tablas físicas**.
- `source_type`: clasificación por presencia de `sales_invoice_id` y `purchase_invoice_id`, incluyendo combinaciones de ambas y ninguna, sin usar `journal_entry.status`.
- `accounting_status`: existencia de asiento enlazado a la factura; evitar multiplicar facturas cuando hay varios asientos relacionados.

El catálogo `projection_defaults.special_dimensions` declara campos fuente,
intención y sujeto admitidos, proyecciones y `dimension_semantics`. La migración
valida los campos contra `db_schema` y no consulta SQL Gold. Ninguna dimensión
se habilita para producción por el mero hecho de superar los tests.

**Importante:** algunos nombres de etiquetas y opciones de presentación de los
casos derivados todavía requieren validación documental. Los perfiles mantienen
`status=pending_business_review` y generan una revisión pendiente. No ejecutar
`--build` mientras existan revisiones o la aprobación global esté pendiente.
