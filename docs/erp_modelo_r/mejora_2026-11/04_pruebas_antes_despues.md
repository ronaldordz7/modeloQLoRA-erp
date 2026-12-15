# 4. Pruebas antes y después, por etapa

## 4.1 Pruebas unitarias e integración (sin gasto de API)

| Momento | Resultado |
|---|---|
| Línea base (HEAD `250a258` + cambios locales previos) | 597 passed, 6 skipped |
| Versión final, incluida la corrección de `JOIN_FANOUT` | **640 passed**, 6 skipped, 999 subtests |

**Pruebas nuevas:**

| Archivo | Qué cubre |
|---|---|
| `test_metrics_accounting.py` | Paridad con el escenario de referencia del ERP (`SCENARIO_REFERENCE`: 920 / 400 / 520 / 160 / 360 / 500 / 5 / 20 / 15 / 870 / 100 / 770), clasificación por prefijo, naturaleza, resolución de «cuenta 7», «70» y «701», detección de métricas. Comprueba también que las plantillas pasan el validador real. |
| `test_metric_route.py` | Ruta `metrica`: mes, petición de período, historial, año, comparación, división por cero, bandera apagada (comportamiento previo), respaldo determinista, pregunta sin códigos, indicador no disponible. |
| `test_semantic_repair.py` | Fan-out, incluido el caso agrupado por el lado «muchos»; `COALESCE` de totales; filtros no-op; cuerpo de OpenAI idéntico con la bandera apagada. |
| `test_trace_file.py` | Bitácora sin filas ni usuario; período anual con y sin bandera. |
| `test_query_families.py::FocusShareTests` | Participación porcentual del grupo pedido. |

Las pruebas de MCP (`tests/test_mcp_*.py`) siguen pasando dentro de la suite.

## 4.2 Preguntas del docente y variantes (lote real de 10, `etapa1_reproduccion/`)

Las referencias son independientes: SQL propio de solo lectura con las fórmulas del Estado de Resultados del ERP (`referencias_independientes.txt`). Son **ejecuciones nuevas**: las originales no dejaron trazas.

| Caso | Pregunta | Antes (banderas apagadas) | Después (D) | Referencia |
|---|---|---|---|---|
| REP-001 | ¿Cuál es el ingreso total de operaciones? | Total **facturado** por tipo de comprobante (concepto equivocado) | Ingresos operativos (70 − 709 − 74), historial: **S/ 3 896,58** | 3 896,58 |
| REP-002 | ¿Total de ingresos de la cuenta número 7? | Pide período: «cuenta 7» no se reconoce | Elemento 7 (Ingresos), historial: neto **S/ 3 896,58**, con debe y haber | 3 896,58 |
| REP-003 | Ingresos operativos de noviembre de 2026 | Facturado S/ 4 303,80 (incluye IGV, no es ingreso contable) | **S/ 3 652,35** | 3 652,35 |
| REP-004 | Ingresos del elemento 7 en octubre | S/ 444,23 (correcto por coincidencia, sin jerarquía) | **S/ 444,23** con debe y haber | 444,23 |
| REP-005 | Saldo de la cuenta 70 en noviembre | `sin_datos`: busca el código literal «70» | **S/ 3 652,35** (70 y sus subcuentas) | 3 652,35 |
| REP-006 | Haber de la 701 en noviembre | S/ 3 652,35 | S/ 3 652,35 (ruta de saldo, sin cambios) | 3 652,35 |
| REP-007 | Utilidad bruta de octubre | Ventas facturadas − compras (concepto equivocado) | **−S/ 305,34** (444,23 − 749,57) | −305,34 |
| REP-008 | Resultado del ejercicio 2026 | Interpretado como el mes en curso (01/11–25/11) | **−S/ 2 796,78**, año completo | −2 796,78 |
| REP-009 | Costo de ventas de noviembre | `sin_datos` | **S/ 5 643,79**, con nota «estimación del 40 % del ERP» | 5 643,79 |
| REP-010 | Facturado y cobrado en noviembre | S/ 4 303,80 y S/ 4 303,80 | Igual (familia entrenada, sin cambios) | — |

**Resultado:** de los 9 casos con referencia contable, antes acertaban 2 (REP-004 y REP-006); después aciertan los 9. REP-010 no tiene referencia contable y su respuesta no cambia. La latencia de las preguntas contables baja de unos 11 s a unos 6,5 s, porque la ruta de métricas no llama a XiYanSQL.

## 4.3 Ablación sobre el conjunto especializado

Ver `06_evaluacion_especializada.md`. Resumen del reservado sellado (50 preguntas, una sola ejecución por configuración):

| | A (base) | D (final) |
|---|---|---|
| Exactitud de cifra | 52,1 % | **83,3 %** |
| Cálculo derivado | 4/13 | **10/13** |
| Contabilidad | 3/16 | **15/16** |
| Rechazos por error | 9 | 4 |
| p50 | 9 967 ms | 8 185 ms |

McNemar A→D: 16 mejoran, 0 empeoran, p = 3,1·10⁻⁵.

## 4.4 Benchmark de 350 casos

Ver `09_ex_ves_ts_350.md`:

| Métrica | 17-11 | D | Cambio |
|---|---|---|---|
| EX | 48,0 % | 47,4 % | sin cambio significativo (p = 0,89) |
| VES | 49,3 | 48,2 | sin cambio |
| TS | 23,7 % | 32,0 % | +8,3 pp (p < 0,001), por `COALESCE` en totales |
