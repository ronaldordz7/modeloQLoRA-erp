# XiYanSQL v2.0 — Decisiones pendientes de aprobación

Estado: **ninguna decisión aprobada**. Este documento lo completa el responsable funcional. Al aprobar, registre la
decisión en `configs/business_approvals_v2.0.json` (`politica`, `aprobado_por`, `fecha`, `alcance`); el flujo de
certificación solo lee ese archivo. "Producción documentada" se refiere únicamente a lo descrito dentro de modeloQLoRA
(`LEEME_V183_SALDO.md`, `docs/datasets/request_contract_v1.1.md`); ver `MATRIZ_COMPATIBILIDAD_CONTRATO_V20.md`.

## Matriz de aprobación (resumen)

"Registros" = registros de entrenamiento v2.0 afectados. "Piloto" = casos dev_v2 cuya certificación exige la política
(`certification.required_policies`). La rejilla A0/A1/A2/B entrena con v1.7, así que solo bloquean su entrenamiento
las políticas que bloquean el DEV (columna Piloto > 0).

| Política | Recomendación técnica | Efecto en el contrato de producción documentado | Registros | Piloto | ¿Bloquea A0–B? |
|---|---|---|---|---|---|
| P-ATTR | B para costos/FK/métricas por fila; narrativos: A o B (decisión funcional) | Ninguno con A/B (12 claves); C exige `output_spec`, que producción no envía | 37 decisiones (A) / 59 cambian salida (B) | 0 | No |
| P-DIM-OPC | 2a (i), 2b (i), 2c (ii), 2d (ii) | Ninguno: solo claves existentes | 48 (42 exclusivos) | 0 | No |
| P-COMP | B si no se confirma el vocabulario del planificador; A solo con ejemplo real | B: ninguno. A: vocabulario NO VERIFICADO | 30 | 3 | **Sí** |
| P-METRIC | A (`line_debit`/`line_credit`) | Métricas nuevas: vocabulario del planificador NO VERIFICADO | 25 | 0 | No |
| P-NULL | A (COALESCE solo con importe NOT NULL de entidad existente) | Ninguno en saldo (no usa COALESCE); resto NO VERIFICADO | 16 | 2 | **Sí** |
| P-ORD-2b | A (desempate por PK) | Cambia filas solo con empates; orden de rutas no-saldo NO VERIFICADO | 33 | 3 | **Sí** |
| P-DIM (sec. 7) | Sí | Ninguno | 8 | 7 | **Sí** |
| BENCH-S5-S6 (sec. 7) | Sí | Ninguno (criterio del benchmark) | — | 20 | **Sí** |

Las aprobaciones solo cuentan cuando las registra su responsable en `configs/business_approvals_v2.0.json`
(hoy vacío). Ese archivo no lo modifica ninguna herramienta del proyecto.

---

## 1. P-ATTR — campos narrativos y atributos de listados de líneas

**Problema.** Los listados de líneas contables y de movimientos proyectan `description`, `reason`, `unit_cost`,
`unit_price` o ids de FK que la solicitud no pide. El contrato v1.0 no tiene forma de pedirlos.

**Ejemplo** (`LB-GOLD-0094`): `{"intent":"list","subject":"journal_entry_detail","dimensions":["journal_entry","accounting_account"],"filters":[{"field":"debit","operator":"gt","value":0}],...}`

| Alternativa | SQL esperado | Entrenamiento | Producción documentada |
|---|---|---|---|
| A. Narrativos/operativos por defecto en listados de líneas | se conserva `jed.description` | 37 decisiones resueltas sin cambiar SQL | Compatible (sin claves nuevas) |
| B. Solo si se solicitan (proyección mínima) | se elimina `jed.description` (probado: 57/59 equivalentes por proyección, 2 sin filas) | Cambia la salida de 59 registros | Compatible |
| C. Declararlos en `output_spec` (contrato 2.0-exp) | SQL sin cambios | Requiere entrenar con la clave nueva | **Incompatible** hoy: producción no envía `output_spec` |

**Recomendación técnica:** B para costos, ids FK y métricas por fila no pedidas; **A o B para narrativos** es decisión
funcional (¿un listado de líneas debe mostrar su descripción?). C solo si producción adopta `output_spec`.

**Decisión:** [ ] A  [ ] B  [ ] C  [ ] Rechazar  [ ] Más información — Responsable: ______ Fecha: ______ Notas: ______

---

## 2. P-DIM-OPC — atributos opcionales de dimensiones

**Problema.** Columnas fuera de la identidad catalogada: `issued_at` (27 decisiones), `total_amount` como atributo (8),
`subtotal`/`igv` (14), `type` (6).

**Ejemplo** (`LB-GOLD-0082`): ranking de insumos por `current_stock` con `LIMIT 5` que proyecta `s.type` sin pedirlo.

| Sub-decisión | Alternativas y SQL | Recomendación |
|---|---|---|
| 2a `issued_at` en filas-documento | (i) predeterminada cuando cada fila es una factura (se conserva); (ii) solo si se pide (se elimina) | (i): uso observado 8/10 y 6/8; desbloquea 21 registros |
| 2b `total_amount` como atributo | (i) añadir la métrica `invoiced_sales_total`/`purchase_invoiced_total` al contrato (SQL renombra alias); (ii) eliminar la columna | (i) conserva la información y usa claves existentes |
| 2c `subtotal`/`igv` | (i) conservar; (ii) eliminar salvo petición | (ii): no hay métrica catalogada que los pida |
| 2d `type` | (i) conservar; (ii) pedirlo como dimensión `supply_type`/`account_type` (clave existente) y eliminar si no se pide | (ii): 5/20 de uso, mecanismo ya existe |

**Entrenamiento:** afecta hasta 48 registros bloqueados (42 exclusivamente). **Producción:** todas las alternativas usan
las 12 claves existentes; compatibles.

**Decisión 2a:** [ ] i [ ] ii — **2b:** [ ] i [ ] ii — **2c:** [ ] i [ ] ii — **2d:** [ ] i [ ] ii
Responsable: ______ Fecha: ______

---

## 3. P-COMP — objeto `comparison`

**Problema.** 7 familias (30 registros) tienen `intent=comparison` con `comparison=null`. El Gold de entrenamiento nunca
usa el objeto; la validación histórica sí, con otro vocabulario (`metric_comparison`).

**Ejemplo** (`LB-GOLD-0104`): conteo de facturas de venta frente a compra en el mismo período.

| Alternativa | Contrato | SQL | Producción documentada |
|---|---|---|---|
| A. Objeto explícito con vocabulario del catálogo | `{"metrics":["sales_invoice_count","purchase_invoice_count"],"type":"side_by_side_metric_comparison"}` | sin cambios | Clave existente; **vocabulario de producción NO VERIFICADO** |
| B. Mantener `null` y documentar que `intent` basta | sin cambios | sin cambios | Compatible |

**Recomendación técnica:** A solo si el planificador de producción emite ese vocabulario; si no se puede confirmar, B
para evitar un desajuste entrenamiento/servicio.

**Decisión:** [ ] A  [ ] B  [ ] Rechazar — Responsable: ______ Fecha: ______

---

## 4. P-METRIC — métricas por línea frente a totales

**Problema.** 5 familias (25 registros) piden `total_debit`/`total_credit` (agregadas, `SUM`) en listados que devuelven
importes por línea.

**Ejemplo** (`LB-GOLD-0093`): líneas del asiento con un código dado.

| Alternativa | Contrato | SQL | Producción |
|---|---|---|---|
| A. Métricas por fila `line_debit`/`line_credit` | métricas renombradas; sujeto `journal_entry_detail` en 0040/0089 | `jed.debit AS line_debit` (renombrado, 25/25 equivalentes) | Vocabulario NO VERIFICADO |
| B. Mantener `total_*` y agregar por asiento | sin cambios | `SUM(...) GROUP BY` asiento (cambio semántico) | Compatible |
| C. Mantener la contradicción | — | — | — |

**Recomendación técnica:** A (no altera filas ni valores; `total_*` conserva su significado). C no es aceptable.

**Decisión:** [ ] A  [ ] B  [ ] Rechazar — Responsable: ______ Fecha: ______

---

## 5. P-NULL — cero, NULL y ausencia de filas

**Problema.** `COALESCE(SUM(x), 0)` aparece sin regla explícita (16 registros con propuesta).

**Ejemplo** (`LB-GOLD-0018`): facturas del período con su total cobrado; una factura sin pagos.

| Alternativa | SQL | Resultado para factura sin pagos |
|---|---|---|
| A. 0 cuando la entidad existe y el importe sumado es NOT NULL (regla propuesta) | `COALESCE(SUM(sp.amount), 0)` | 0 |
| B. NULL (sin COALESCE) | `SUM(sp.amount)` | NULL (probado: difiere solo NULL↔0) |

**Producción documentada:** la ruta `saldo_cuenta` prohíbe COALESCE; la regla A no la afecta (sus SQL no lo usan).
**Recomendación técnica:** A, acotada a importes NOT NULL de entidades existentes; promedios y razones siguen en NULL.

**Decisión:** [ ] A  [ ] B — Responsable: ______ Fecha: ______

---

## 6. P-ORD-2b — desempate en rankings con LIMIT

**Problema.** Los 9 rankings Gold con LIMIT no son deterministas: con empates, el resultado depende del plan de ejecución.

**Ejemplo** (`LB-GOLD-0082`): 5 insumos con menor stock; desempate actual por `s.name`.

| Alternativa | SQL | Efecto |
|---|---|---|
| A. Desempate por PK de la entidad | `ORDER BY s.current_stock ASC, s.id ASC LIMIT 5` | Determinista (33/33 probados); cambia filas solo en empates |
| B. Desempate por nombre | `..., s.name ASC` | Más legible; no garantiza unicidad |
| C. Sin desempate | actual | No determinista: EX inestable |

**Entrenamiento:** 33 registros. **Producción:** orden de rutas no-saldo NO VERIFICADO.
**Recomendación técnica:** A (único criterio con orden total garantizado).

**Decisión:** [ ] A  [ ] B  [ ] C — Responsable: ______ Fecha: ______

---

## 7. Decisiones secundarias

| ID | Propuesta | Registros | Decisión |
|---|---|---|---|
| P-ORD-1 exc. | Declarar `order_by` en LB-GOLD-0068 (ranking) y 0092 (serie temporal) | 7 | [ ] Sí [ ] No |
| P-ORD-3 | Eliminar `NULLS LAST` sin efecto (0064) | 1 | [ ] Sí [ ] No |
| P-ORD-4 | Orden por dimensión = primer campo predeterminado (supply→name, cuenta→code; *customer→first_name* y *facturas→series* dudosos) | 8 | [ ] Sí [ ] Ajustar |
| P-DIM | Identificadores `voucher_type`, `document_number`, `ruc`, `journal_entry.code` como predeterminados | 8 | [ ] Sí [ ] No |
| CFIX | Corregir `order_by` de 0051 y 0057 (+6 variantes) | 8 | [ ] Sí [ ] No |
| Evidencias | Sustituir 11 evidencias con pistas SQL por las redacciones alternativas | 44 | [ ] Sí [ ] Aceptar tal cual |
| BENCH-S5-S6 | Criterio de test suite = escenarios genéricos + dirigidos, con equivalencias probadas | piloto | [ ] Sí [ ] No |

Responsable: ______ Fecha: ______
