# Estabilidad de Modelo R (benchmark congelado de 350; evaluación histórica y de regresión)

**Configuración evaluada (1-12-2026):** perfil `final` del ERP (`ai-service/scripts/perf/perfiles_modelo_r.json`, commit `9dd6129`, del 30-11), aplicado por `ejecutar_corrida.ps1`. Es la consolidada, más las reglas semánticas del 29-11 (`AI_ROBUST=claves,estados,sin_movimientos,metricas,empates`), más «definiciones» del 30-11 (`pedidos,inventario,jerarquia,periodos,pronosticos`). No es la configuración B del 29-11 (consolidada + `AI_ROBUST` sin definiciones; EX 82,29 % en una corrida). QLoRA v1.7, réplica congelada de PostgreSQL 16 en solo lectura, intérprete OpenAI con `reasoning effort = low`.

| Corrida | EX oficial | EX réplica | VES | R-VES | TS | p50 ms* | p95 ms* | Rechazos | HTTP≠200 | Llamadas | Tokens ent./sal. | Costo US$ |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| corrida_1 | 82.0 | 84.0 | 81.58 | 77.37 | 66.29 | 8924 | 14005 | 17 | 0 | 350 | 1653139/128410 | 0.25247079 |
| corrida_2 | 81.43 | 83.43 | 81.12 | 76.91 | 66.29 | 8491 | 14609 | 19 | 0 | 350 | 1653139/130341 | 0.25353284 |
| corrida_3 | 80.29 | 82.29 | 79.87 | 75.39 | 66.57 | 8104 | 12484 | 12 | 1 | 349 | 1648445/129580 | 0.25259795 |
| corrida_4 | 82.57 | 84.57 | 82.36 | 78.4 | 68.0 | 8077 | 14201 | 14 | 0 | 350 | 1653139/129789 | 0.25322924 |
| corrida_5 | 81.14 | 83.14 | 80.77 | 76.4 | 65.71 | 8123 | 14520 | 15 | 1 | 349 | 1648350/128846 | 0.25218380 |
| corrida_6 | 83.14 | 85.14 | 82.84 | 78.78 | 67.43 | 7943 | 12827 | 13 | 0 | 356 | 1681663/128429 | 0.25561888 |
| corrida_7 | 82.57 | 84.57 | 82.13 | 77.94 | 67.14 | 8165 | 13626 | 15 | 1 | 349 | 1648410/129182 | 0.25237520 |
| control | 82.0 | 84.0 | 81.8 | 77.33 | 66.29 | 4922 | 10344 | 17 | 0 | 0 | 0/0 | 0 |

*Latencia del servidor sin la explicación generativa (sustituida por texto determinista en la evaluación). Latencia de producción APROXIMADA (no medida) = + p50/p95 históricos de la explicación (1 554 / 2 794 ms).

| Métrica (7 corridas principales) | Media | DE muestral | Varianza | Mín | Máx |
|---|---|---|---|---|---|
| EX_oficial | 81.877 | 0.986 | 0.972 | 80.29 | 83.14 |
| EX_replica | 83.877 | 0.986 | 0.972 | 82.29 | 85.14 |
| VES | 81.524 | 1.022 | 1.045 | 79.87 | 82.84 |
| R_VES | 77.313 | 1.185 | 1.404 | 75.39 | 78.78 |
| TS | 66.776 | 0.786 | 0.618 | 65.71 | 68.0 |
| lat_p50_ms | 8261 | 336.739 | 113393 | 7943 | 8924 |
| lat_p95_ms | 13753.143 | 823.529 | 678199.81 | 12484 | 14609 |
| rechazos_validador | 15 | 2.38 | 5.667 | 12 | 19 |

| Por pregunta (7 corridas) | Siempre correctas | Siempre incorrectas | Variables |
|---|---|---|---|
| exr | 253 | 32 | 65 |
| ts | 186 | 87 | 77 |
| exo | 246 | 39 | 65 |

SQL validado idéntico (texto) en las 7 corridas: 52/350.

Control (interpretaciones de la corrida 1 reproducidas; sin OpenAI): cambios frente a la corrida 1 = {'exr': 0, 'ts': 0, 'exo': 0}; SQL distinto = 0.

Costo total OpenAI: US$ 1.77730113 (2465 llamadas, incluida la prueba de humo); corridas 6-7: US$ 0.50799408.

## Notas metodológicas

- Corridas principales: 7 (1–5 y 6–7, con interpretaciones nuevas de OpenAI en cada una). El control se informa aparte y no entra en las estadísticas.
- La corrida 6 repitió sus 6 primeros casos (TEST-001 a TEST-006), que fallaron con `MODEL_LOADING` porque XiYanSQL todavía estaba cargando; los registros originales están en `corrida_6/resultados_350_fallos_carga.jsonl`. Las 356 llamadas de esa corrida incluyen esas 6.
- Los casos sin HTTP 200 de las corridas 3, 5 y 7 (timeouts del intérprete) son fallos reales del sistema: se cuentan como incorrectos y no se repitieron.
- La corrida 8 no se ejecutó, por el límite de 7 corridas principales; el código de salida 5 del registro no indica un corte de presupuesto real.
- El SQL validado se compara como texto: un texto distinto no implica un resultado distinto.

## Conclusión

En siete ejecuciones independientes sobre el benchmark congelado de 350 casos, Modelo R mostró un rendimiento estable a nivel agregado (media ± DE muestral): EX oficial 81,88 % ± 0,99; EX sobre la réplica 83,88 % ± 0,99 (IC 95 %: ± 0,91); VES 81,52 ± 1,02; R-VES 77,31 ± 1,19; TS 66,78 % ± 0,79. El rango entre corridas va de 2,3 puntos (TS) a 3,4 puntos (R-VES).

Por pregunta, la estabilidad es menor: en EX sobre la réplica, 253 casos (72,3 %) fueron siempre correctos, 32 (9,1 %) siempre incorrectos y 65 (18,6 %) cambiaron al menos una vez entre corridas. En TS, los casos variables fueron 77 (22,0 %). Por eso conviene informar el rendimiento como media con su dispersión, no como el valor de una sola corrida.

El control, que reprodujo las interpretaciones de la corrida 1, obtuvo los mismos resultados y el mismo SQL en los 350 casos. Esto indica que, en este experimento, la variabilidad observada proviene principalmente del intérprete (OpenAI). No demuestra un determinismo absoluto de la generación SQL: con decodificación voraz pueden persistir diferencias numéricas de la GPU que no se manifestaron aquí.

El benchmark ya se usó para diagnosticar errores, así que estos resultados miden regresión y estabilidad, no generalización.