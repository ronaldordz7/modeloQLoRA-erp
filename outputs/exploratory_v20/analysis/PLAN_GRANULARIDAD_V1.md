# Planificación por granularidad para CTE_DOS_RUTAS (EXPLORATORIA, NO_CERTIFICADA)

Componente: `src/evaluation/plan_two_routes_v21.py` (post-proceso determinista, sin GPU). Pruebas:
`tests/test_plan_two_routes_v21.py` (18, sintéticas, año 2031). Entradas por caso: solicitud JSON, M-Schema, evidence
y SQL de v2.1. No lee el Gold ni los fixtures. Si algo no se puede determinar, deja el SQL de v2.1 byte a byte.

## Resultados (v2.1 original frente a v2.1 + planificación)

| Conjunto | Métrica | v2.1 | + plan r2 | + plan r3 |
|---|---|---|---|---|
| Evaluación (30 casos) | EX / EX_contrato | 20 / 20 | 24 / 24 | **25 / 25** |
| | CTE_DOS_RUTAS (EX) | 0/5 | 4/5 | **5/5** |
| | Otras familias (EX) | 20/25 | 20/25 | 20/25 (SQL idénticos) |
| | F1 normalizado / estricto | 80,2 / 40,9 % | 83,1 / 37,9 % | 83,9 / 37,0 % |
| DEV (20 casos) | EX / EX_contrato | 10 / 5 | – | 10 / 5 (ningún caso planificado) |

Las métricas de cada conjunto están en carpetas separadas:
- v2.1 original: `eval_v21_extra/` y `comparacion_v21_dev/`.
- Con planificación: `plan_granularidad_v1_eval30/` y `plan_granularidad_v1_dev/`.

## Revisiones del componente

| Revisión | Cambio | Qué la provocó |
|---|---|---|
| r1 | — | Descartó erróneamente las métricas `COUNT(DISTINCT …)` |
| r2 | Corrige el fallo de r1 en la extracción del alias | El diagnóstico de CTE2-03/04/05 |
| r3 | Un alias agregado que no se puede resolver cuenta como SQL roto, no como «ya separado» | El diagnóstico de CTE2-05: v2.1 usaba `je` sin unirlo |

Las dos correcciones salieron del diagnóstico de los casos conocidos. Por eso el 5/5 de r3 es optimista: el resultado que no dependió de ese diagnóstico es el de r2.

## Limitaciones
- Las rutas salen del grafo de FK del M-Schema, no de las plantillas del TRAIN. Pero la regla de NULL (COALESCE 0 y
  omitir entidades sin actividad) y el catálogo de métricas siguen la convención del contrato que comparten el TRAIN
  y los Gold de la evaluación, escritos por el mismo autor. Hace falta confirmarlo con casos nuevos o con revisión humana.
- En los 5 casos, los mutantes genéricos del evaluador no se distinguen: cada caso tiene un solo escenario de 2 filas.
- Fuera de alcance (deja v2.1 sin cambios): filtros o condiciones, más de una dimensión, AVG, tres o más rutas y fechas
  que no estén en la ruta.
