# 1. Diagnóstico técnico de los errores de la revisión

**Fecha:** 2026-11-25
**Rama:** `feature/mcp-modelo-r`, HEAD `250a258` más cambios locales. El respaldo está en `eval/sql/results/respaldo_pre_mejora_20261125/`.

## 1.1 Recuperación de trazas

No existen trazas de las preguntas originales del docente:

- **Respuestas del servicio:** `ai-service` solo escribe a `stderr` una línea JSON sin la pregunta (`routes.log_outcome`). La auditoría es `InMemoryAuditSink` y se pierde al reiniciar.
- **Logs del MCP:** `%LOCALAPPDATA%\erp-mcp\logs\mcp-*.log` solo guardan `id_traza`, el estado y la duración.
- **Repositorio:** ningún JSONL de evaluación contiene «ingresos de operaciones» ni «cuenta 7».

Por eso las preguntas se **reprodujeron**: son **ejecuciones nuevas**, del 2026-11-25 a las 20:31 UTC. El pipeline fue el mismo que en la revisión: XiYanSQL v1.7, intérprete y explicador de OpenAI, Neon en solo lectura, `AI_PERF_OPT=1`.

Evidencia en `eval/sql/results/mejora_2026-11/etapa1_reproduccion/`:

- `linea_base.jsonl`: cada caso trae pregunta, `id_traza`, ruta, SQL generado y validado, filas de PostgreSQL, cifras, texto y etapas.
- `referencias_independientes.txt`: valores calculados con SQL propio de solo lectura, según `income-statement.ts`.

Para evitar que vuelva a ocurrir, se agregó una bitácora local opcional: `AI_TRACE_FILE` (`audit/trace_file.py`).

## 1.2 Casos reproducidos

| ID | Pregunta | Ruta original | SQL / cálculo | Respuesta | Valor según el ERP | Causa concreta |
|---|---|---|---|---|---|---|
| REP-001 | ¿Cuál es el ingreso total de operaciones? | familia entrenada `ventas_por_comprobante` | `SUM(sales_invoice.total_amount)` desde 2000 | S/ 6 360,00 | 3 896,58 (ingresos operativos, todo el historial) | **Interpretación.** No existía el concepto «ingresos operativos»: el intérprete eligió la familia más cercana (facturación). Esa familia incluye el IGV y no es contable. XiYanSQL hizo bien lo que se le pidió. |
| REP-002 | ¿Cuál es el total de ingresos de la cuenta número 7? | saldo de cuenta | ninguno: `MISSING_PERIOD` | pide período | 3 896,58 (elemento 7, neto) | **Planificación y jerarquía.** «7» se trató como cuenta exacta (`code = '7'`), cuando es el elemento PCGE completo. Tampoco había período. Aunque se diera uno, el saldo de la cabecera «7» habría salido «sin datos». |
| REP-003 | Ingresos operativos de noviembre de 2026 | familia de facturación | `SUM(total_amount)` noviembre | 4 303,80 | 3 652,35 | Igual que REP-001: facturación con IGV en lugar de la cuenta 70. |
| REP-004 | Ingresos del elemento 7 en octubre de 2026 | ampliada (XiYanSQL) | `SUM(credit) … code LIKE '7%' AND credit > 0` | 444,23 | 444,23 | Correcto por los datos. Pero ignora las cuentas correctoras deudoras (709, 74): con devoluciones en el período habría dado el bruto. |
| REP-005 | Saldo de la cuenta 70 en noviembre de 2026 | saldo de cuenta | `code = '70'` | sin datos | 3 652,35 | **Jerarquía PCGE.** No se incluyeron las subcuentas (701). El seed cuelga 701 de «7», no de «70». |
| REP-007 | Utilidad bruta de octubre de 2026 | familia `resultado_facturado` | ventas − compras facturadas | −1 557,81 | −305,34 | **Concepto.** «Ventas − compras» no es la utilidad bruta (70 − 709 − 74 − 69). |
| REP-008 | Resultado del ejercicio 2026 | familia `resultado_facturado` | período 01–25/11 | −2 015,10 | −2 796,78 | **Período y concepto.** «2026» no se reconocía como período: se usó el mes en curso. Además, ventas − compras no es la utilidad neta. |
| REP-009 | Costo de ventas de noviembre de 2026 | ampliada | `name LIKE '%costo de ventas%'` (distingue mayúsculas) | sin datos | 5 643,79 | **Generación SQL.** El filtro se aplicó por nombre en lugar de por la cuenta 69. |
| REP-010 | ¿Cuánto se facturó y cuánto se cobró en noviembre de 2026? | ampliada | correcto con CTE (línea base); en otra ejecución, `SUM(si.total_amount) LEFT JOIN sales_payment` | 4 303,80 / 4 303,80 | idem | **Riesgo de fan-out.** 11 facturas tienen más de un pago: el segundo SQL duplicaría importes en otros períodos. |

## 1.3 Conclusión del diagnóstico

Los fallos **no se deben solo a XiYanSQL**. Por orden de impacto:

1. **Conocimiento contable ausente.** No existían «ingresos operativos», «elemento 7», «utilidad bruta» ni «utilidad neta». El intérprete los aproximaba con familias de facturación.
2. **Jerarquía PCGE ignorada.** Se buscaba la cuenta exacta en lugar del prefijo con sus subcuentas, y la cuenta de elemento se confundía con una cuenta imputable.
3. **Período.** El año explícito no se reconocía.
4. **Cálculo.** Nadie calculaba fórmulas compuestas (70 − 709 − 74 − 69…). Dependían de que un único SQL libre las acertara.
5. **Validación semántica.** No detectaba fan-out ni filtros por nombre en lugar de por código.
6. **Explicación.** El explicador no conocía la pregunta. En la ruta libre recibía «Consulta sobre {módulo}».

El RAG en Milvus solo llega a XiYanSQL en la ruta de saldo de cuenta. Su corpus v1 cubre 4 de las 36 necesidades de conocimiento medidas (ver `05_rag.md`).
