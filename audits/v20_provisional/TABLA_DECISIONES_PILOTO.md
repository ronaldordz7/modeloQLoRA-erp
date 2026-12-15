# Decisiones funcionales del piloto dev_v2 (20 casos)

Esta tabla no firma nada. Cada aprobación la escribe su responsable en `configs/business_approvals_v2.0.json` con
`politica`, `aprobado_por`, `fecha` y `alcance` (indicando la alternativa). La compuerta solo comprueba el nombre de
la política, así que la alternativa elegida debe quedar en `alcance`.

**Requisito para congelar:** los 20 casos deben llegar a GOLD_APROBADO. Si una decisión obliga a cambiar un Gold, ese
caso se corrige y se vuelve a revisar antes de congelar.

| # | Decisión | Casos | Lo que hace hoy el Gold | Alternativas y efecto | Recomendación técnica |
|---|---|---|---|---|---|
| 1 | **BENCH-S5-S6**: criterio de certificación del EX (escenarios genéricos y dirigidos, con equivalencias probadas) | los 20 | Validado con él (S5/S6 v1) | **Sí:** se puede certificar. **No:** ningún caso avanza; hay que definir otro criterio | Sí |
| 2 | **P-DIM**: ¿los identificadores `ruc`, `document_number` y `voucher_type` forman parte de la salida por defecto? | 0001, 0005, 0006, 0008, 0018, 0019, 0020 | Los incluye (alternativa A) | **A:** Gold sin cambios; un modelo que no los devuelva falla EX en 7/20. **B:** quitarlos del SELECT (propuesta preparada en `data/candidates/v2.0_staging_pdim_pcomp/`); hay que volver a revisar los 7 | B. La entrada no los pide, el catálogo los marca solo como «recomendados» y el TRAIN es irregular (proyecta `ruc` en 25 de 51 registros con supplier). Es una decisión funcional |
| 3 | **P-ORD-2b**: desempate de rankings con LIMIT | 0002, 0008, 0014 | Por PK (alternativa A) | **A:** sin cambios. **B** (por nombre) o **C** (sin desempate): cambiar 3 Gold; C deja el EX inestable | A |
| 4 | **P-NULL**: COALESCE a 0 cuando una fuente no tiene filas | 0006, 0017 | Sí, COALESCE(…, 0) (alternativa A) | **A:** sin cambios; la propia evidencia de los casos dice «returns 0». **B** (devolver NULL): cambiar 2 Gold y contradice esa evidencia | A |
| 5 | **P-COMP**: objeto `comparison` en el contrato de entrada | 0006, 0011, 0017 | Objeto explícito (alternativa A) | **A:** sin cambios; esos 3 casos miden generalización a un campo que el TRAIN no contiene (0 de 400) y cuyo vocabulario en producción no está verificado. **B:** `comparison = null` (propuesta preparada; el SQL no cambia, cambia el prompt); hay que volver a revisar los 3 | B, salvo que la captura de producción (G3) muestre que el planificador emite ese objeto |
| 6 | **BDEV2-0007**: `average_purchase_unit_price` | 0007 | `AVG(unit_price)` simple por línea, como declara el catálogo (`aggregation: AVG`). La revisión de la IA coincide | **Simple:** sin cambios. **Ponderado** por cantidad (`SUM(cantidad × precio) / SUM(cantidad)`): cambiar el Gold y el catálogo | Simple, salvo que negocio pida el promedio ponderado. La misma pregunta afecta a 0012 (`average_movement_unit_cost`, también `AVG`) |
| 7 | **BDEV2-0017**: `invoiced_sales_total` | 0017 | `SUM(sales_invoice.total_amount)` del período, sin filtrar `status`. La revisión de la IA coincide | El catálogo no declara agregación. Hay que confirmar: (a) SUM; (b) `total_amount` frente a `subtotal` (el esquema tiene `subtotal`, `igv` y `total_amount`; se compara con `order_item.subtotal`); (c) si se incluyen las facturas con cualquier `status` | Confirmar (a), (b) y (c); hoy Gold = a sí, b `total_amount`, c sin filtro |

**Quién decide:** el responsable funcional del contrato (propietario de `business_approvals_v2.0.json`). Ni la IA ni
el equipo técnico pueden registrarlo.
