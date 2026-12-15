# Revisión técnica ciega por IA — XiYanSQL dev_v2, piloto de 20 casos

**Autor de esta revisión:** ChatGPT GPT-6, modelo de IA. **No es una revisión humana independiente.**

**Material examinado:** únicamente `/mnt/data/piloto20.tgz` proporcionado por el usuario; 20 `paquete.json`, las instrucciones y la plantilla de entrega. No se ha consultado ningún SQL Gold original, fixtures de autor, ledger o repositorio ERP.

## Entregables

- `revision_ia_piloto20.jsonl`: 20 SQL PostgreSQL de una sentencia SELECT, interpretación, ambigüedades y **42 escenarios** con filas sintéticas y resultados esperados. Sigue los nombres de campos de la plantilla, pero declara `revisor_humano_independiente=false` y una declaración veraz de revisión por IA.
- `revision_ia_piloto20_solo_sql.jsonl`: identificador y SQL para una comparación estructural independiente sin introducir firmas ni aprobaciones.

## Resumen de cobertura

| IDs | Enfoque principal |
|---|---|
| 0001, 0009 | HAVING estricto y pruebas de umbrales, inicio y fin exclusivo (3 escenarios cada uno) |
| 0002, 0008, 0014 | Rankings con `LIMIT` y desempate por PK |
| 0003, 0015 | Agregación diaria sin rellenar fechas sin registros |
| 0004, 0016 | Desglose por dimensiones y agregación sin duplicaciones |
| 0005, 0018 | `NOT EXISTS` y ausencia de filas relacionadas |
| 0006, 0017 | Totales de fuentes independientes, con fechas diferentes y sin multiplicación por JOIN |
| 0007, 0012 | NULL frente a cero y agregación de costos |
| 0010, 0011 | Reglas de inventario, costos y ordenamiento |
| 0013, 0019, 0020 | Relaciones contables, multiplicidad de asientos, padre-hijo y existencia de referencias |

## Comprobación efectuada

Se ejecutaron los 20 SQL sobre fixtures propios en **SQLite temporal en memoria**, adaptando exclusivamente la extracción `CAST(... AS DATE)` a `date(...)` para esta comprobación de compatibilidad. Los resultados comparados con los esperados redactados en la revisión fueron **42 de 42 coincidentes**, incluidos nombres y orden de columnas, multiplicidad de filas, orden cuando se solicita, fechas y valores numéricos.

**Limitación crítica:** esa comprobación es interna a esta misma revisión por IA y no garantiza semántica de negocio, equivalencia con el Gold del autor, PostgreSQL real, ni ejecución sin ajustes de fixtures en el importador del proyecto. Las aserciones del propio revisor no constituyen una segunda fuente humana.

## Ambigüedades y decisiones aún abiertas

1. **P-DIM:** algunos catálogos tienen `predeterminado_recomendado` (p. ej., `document_number`, `ruc`, `voucher_type`). Las consultas propuestas usan **obligatorio + predeterminado**, sin añadir los recomendados hasta aprobar la política. Impacta especialmente a 0001, 0005, 0006, 0008, 0018, 0019 y 0020.
2. **P-COMP:** 0006, 0011 y 0017 requieren acordar el contrato de comparación. En 0006 y 0017 se agregan las fuentes de manera independiente para evitar multiplicar importes; 0011 compara costos registrados en cada insumo.
3. **0007:** `average_purchase_unit_price` se interpretó como promedio **simple por línea** (`AVG(unit_price)`), no promedio ponderado por cantidad. Requiere confirmar semántica funcional.
4. **0017:** el catálogo de `invoiced_sales_total` no indica explícitamente SUM, pero la evidencia pide el *total del período*. Se propuso `SUM(sales_invoice.total_amount)`.
5. **0001/0009:** se proporcionaron tres escenarios cada uno, incluyendo umbral exacto, apenas superior y límites temporales. Convendrá verificar que los mutantes de HAVING del proyecto se distinguen en PostgreSQL.
6. Las políticas aún no aprobadas no se dan por aprobadas ni quedan satisfechas mediante este archivo.

## Uso recomendado

No importar este archivo como si procediera de un humano ni cambiar el estado de certificación. Entregarlo a Claude Code como **segunda opinión técnica** para comparar SQL y resultados en PostgreSQL aislado, generar un informe de discrepancias y depurar casos, **sin modificar el ledger ni congelar el benchmark**.

Para una certificación humana, una persona que no haya consultado el Gold debe revisar/aceptar o corregir cada caso de acuerdo con el protocolo existente; no basta con sustituir `false` por `true`.
