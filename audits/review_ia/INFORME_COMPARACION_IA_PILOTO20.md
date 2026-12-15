# Comparación de la revisión técnica por IA con el Gold del piloto dev_v2

**Naturaleza:** segunda opinión técnica de una IA (ChatGPT GPT-6). Las 20 entradas declaran
`revisor_humano_independiente=false`; se conserva así. **No es revisión humana**: no se importó en `reviews/`, no se
añadió nada al ledger (sha `f77b61410b5cf573…`, 26 entradas, sin cambios), no hay adjudicaciones ni manifiesto
congelado. G1 sigue bloqueado.

**Entrada:** `data/candidates/dev_v2_pilot/reviews_ia/revision_ia_piloto20.jsonl` (sha `74bcd884…`; 20 SQL, 42 escenarios).

**Ejecución:** PostgreSQL local (pgserver, socket Unix), esquema y rol temporales, transacción READ ONLY, timeout 5 s,
prevalidación de cada SQL. Gold, fixtures y `cases_phase5.py` sin cambios (hashes comprobados antes y después).

**Datos de detalle:**
- `comparacion_ia_piloto20_20261108T025634Z.json` — vigente: fixtures del autor y escenarios de la IA, con columnas,
  tipos, NULL, orden, emparejamiento de columnas y mutantes HAVING.
- `comparacion_ia_piloto20_20261108T025529Z.json` — primera pasada, sustituida: 15 escenarios de la IA no cargaron.
- `genericos_normalizados_ia_piloto20_20261108T025710Z.json` — escenarios genéricos con nombres normalizados.

## Escenarios

| Origen | Escenarios | Nota |
|---|---|---|
| Fixtures del autor | 20 | Todos cargados |
| Escenarios de la IA | 42 | 27 cargados tal cual. 15 omitían filas padre o FK obligatorias (`payment_type`, `sales_invoice`, `customer`, `supplier`): se completaron solo las filas padre con su PK; las filas del revisor no se tocaron |

En los 62 escenarios **no hay ninguna diferencia de valores, tipos, NULL ni orden** entre el Gold y la IA en las
columnas comparables. Los esperados que redactó la IA coinciden con lo que devuelve el Gold en todos los escenarios
con el mismo número de columnas.

## Clasificación por caso

| Clase | Casos | Diferencia |
|---|---|---|
| Equivalencia funcional exacta, incluidos nombres | 0003, 0015, 0017 | Ninguna |
| Equivalencia funcional; solo cambia el nombre de columnas | 0002, 0004, 0007, 0009, 0010, 0011, 0012, 0013, 0014, 0016 | La IA usa `id` donde el Gold usa `<entidad>_id`. En 0013 el Gold usa `parent_account_id/code/name` y la IA `id/code/name`. Pasa EX (valores y tipos); falla EX_contrato |
| Ambigüedad contractual (P-DIM) | 0001, 0005, 0006, 0008, 0018, 0019, 0020 | El Gold proyecta identificadores recomendados que la IA omite porque P-DIM no está aprobada: `document_number` (0001, 0020), `ruc` (0005, 0006, 0008, 0018) y `voucher_type` (0005, 0019, 0020). El resto de columnas coincide fila a fila. Falla EX por número de columnas |
| Error | ninguno | — |

Escenarios genéricos con nombres normalizados (el Gold se proyecta sobre las columnas comunes):
- **18 casos:** EQUIVALENTE_EN_ESCENARIOS.
- **0001 y 0009:** INCONCLUSO_SIN_FILAS, porque el HAVING no deja filas. En sus escenarios dirigidos coinciden, y los de
  la IA distinguen los mutantes del HAVING: 3/3 en 0001 y 2/2 en 0009.

Sin normalizar, los genéricos salen NO_EQUIVALENTE solo por los nombres o por las columnas que faltan.

## BDEV2-0007

- **SQL:** el de la IA es idéntico al Gold salvo el alias (`id` frente a `supply_id`).
- **Lógica:** los dos filtran `quantity_received IS NULL`, suman `quantity_ordered` y calculan `AVG(unit_price)` simple
  por línea.
- **Resultado:** coinciden en los 3 escenarios, incluidos los de la IA `null_no_es_cero` y `promedio_no_ponderado`.
- **Ambigüedad que sigue abierta:** Gold e IA coinciden, pero si negocio entiende por `average_purchase_unit_price` un
  promedio ponderado por cantidad, ambos estarían mal. Lo debe confirmar el responsable funcional.

## BDEV2-0017

- **Resultado:** equivalencia exacta en 4/4 escenarios, nombres incluidos. Dos escenarios de la IA necesitaron
  completar `sales_invoice.customer_id`, que la consulta no usa.
- **Diferencias de forma, sin efecto en el resultado:**
  - la IA aplica `COALESCE` dentro de cada CTE y el Gold fuera;
  - la IA compara fechas con literales de texto y el Gold con `TIMESTAMP`/`DATE`.
- **Ambigüedad que sigue abierta:** la IA interpretó `invoiced_sales_total` como `SUM(total_amount)`, como el Gold,
  pero el catálogo no lo declara. El caso depende además de P-COMP (alternativa A) y P-NULL (alternativa A).

## Implicaciones

1. La segunda opinión no encuentra errores en el Gold. Las diferencias reales son **convenciones de salida**: alias e
   identificadores P-DIM.
2. **P-DIM afecta a la métrica.** Con el evaluador actual, un modelo que omita `ruc`, `document_number` o
   `voucher_type` falla EX en 7 de 20 casos (35 %). Si se aprueba P-DIM, el Gold es correcto. Si se rechaza, hay que
   corregir esos 7 Gold antes de congelar.
3. Los alias no afectan a EX (compara valores y tipos), pero sí a EX_contrato.
4. **Esto no sustituye la revisión humana.** Para no condicionar al revisor humano, no se le deben entregar ni el SQL
   ni los escenarios de la IA antes de que termine su revisión ciega.
