# Guía de capturas — evolución de XiYanSQL (24 capturas, 8 etapas)

Todas las pantallas son **salidas reales de terminal** generadas por el visor. Este lee resultados guardados
(JSON, JSONL, CSV y logs), muestra la ruta de cada archivo fuente y verifica su SHA-256 contra
`hashes_fuentes.sha256`, registrado el 2026-11-09 02:06 UTC con 49 fuentes. No entrena, no infiere, no ejecuta
PostgreSQL, no usa GPU ni red, y nunca abre el TEST ni la validación congelados. Todos los resultados son
**exploratorios y NO CERTIFICADOS**.

## Cómo abrirlo otro día
```bash
cd ~/proyectos/modeloQLoRA/outputs/exploratory_v20/evidencia_presentacion
./mostrar_evidencias.sh --lista        # índice de las 24 capturas
./mostrar_evidencias.sh --captura 7    # una captura concreta
./mostrar_evidencias.sh --etapa 3      # las 3 capturas de una etapa
./mostrar_evidencias.sh --siguiente    # la siguiente a la última mostrada (empieza en 01)
```
Use una terminal de unas 110 columnas y unas 50 filas, y haga una captura por pantalla. Solo necesita `python3` del
sistema: no hace falta el entorno virtual.

## Cronología verificada
Las fechas proceden de los metadatos de los archivos y de los campos `fecha_utc` de los manifiestos.

| Fecha | Hito |
|---|---|
| 29 de septiembre | Descarga del modelo base |
| 5 de octubre | Datos iniciales |
| 10 de octubre | Primer smoke y v1.6.3 |
| 11–12 de octubre | v1.7 y v1.7.1 |
| 4–5 de noviembre | Serie v1.8 / v1.8.3 |
| 6–7 de noviembre | v1.9 y rejilla v2.0 |
| 8 de noviembre | Benchmark DEV, v2.0x, v2.1, evaluación adicional, TS y VES locales |

Las etapas 1 y 2 (capturas 01–06) muestran lo que ya existía antes del trabajo de mejora. El encargo detallaba las
capturas 07–24, que aquí son las etapas 3–8.

| Nº | Etapa | Qué muestra | Mensaje para la presentación |
|---|---|---|---|
| 01 | 1 · Punto de partida | Modelo base: revisión `681ba8b3…`, 28 capas, pesos fuera del proyecto. Receta QLoRA: nf4, r=8, q/v | El adaptador no contiene los 7B parámetros; necesita este modelo base |
| 02 | 1 | 100 ejemplos iniciales (v1.6.3) y splits congelados, mostrados solo por metadatos | El TEST congelado existe y no se tocó |
| 03 | 1 | Smoke del 10-oct y primer entrenamiento completo v1.6.3: 25 pasos y su loss | Primer adaptador funcional |
| 04 | 2 · Octubre | A/B por ejecución en 7 casos históricos y re-evaluación del 12-oct | Primera medición por resultados en PostgreSQL |
| 05 | 2 | v1.7: 400 ejemplos, 100 pasos, ejecución 4/7 frente a 3/7 del base | Línea base histórica |
| 06 | 2 | Comparativa en 7 casos: EM 0/7 en todos; EX 3/7 → 4/7 | EM no basta; hacen falta métricas por componente |
| 07 | 3 · Primeras modificaciones | v1.7.1: 964 ejemplos, 241 pasos, líneas reales del log | Más datos no mejoraron la ejecución (4/7) |
| 08 | 3 | v1.8.3: 424 y 124 ejemplos, warm-start de 31 pasos, F1 0,725 en 7 casos | Mejora incremental no demostrada |
| 09 | 3 | v1.9: 376 + 24 = 400, 100 pasos y comparación offline v1.7/v1.8.3/v1.9 | Ninguna variante supera claramente a v1.7: hace falta un benchmark mayor |
| 10 | 4 · Diagnóstico | DEV de 20 consultas: intenciones, dominios y escenarios, sin SQL Gold | Benchmark exploratorio propio |
| 11 | 4 | Base frente a v1.7 en el DEV: EX 3/20 → 7/20 | El ajuste aporta, pero no basta |
| 12 | 4 | Estados de fallo y tipos de error de v1.7 | Faltan jerarquías, CTE, EXISTS y proyección: motiva v2.0x |
| 13 | 5 · v2.0x | Dataset de 635 = 400 + 235 por familia | Datos estructurales dirigidos |
| 14 | 5 | 159 pasos, loss, VRAM, tiempo y SHA del adaptador verificado | Entrenamiento reproducible |
| 15 | 5 | v2.0x 8/20 frente a v1.7 7/20; prompt de proyección descartado | Mejora del modelo; el prompt no ayudó |
| 16 | 6 · Corrección | Reparación determinista 8/20 → 9/20 | Resultado del sistema, separado del modelo |
| 17 | 6 | Dataset v2.1: 784 ejemplos, 6 familias, 7 rechazos por longitud | Cupos no rellenados artificialmente |
| 18 | 6 | Evaluación de 30 consultas: congelación SHA-256 y controles de separación | Conjunto separado del TRAIN y del DEV |
| 19 | 7 · v2.1 | 196 pasos, loss 0,116, recursos; comparación con v2.0x | Misma receta; solo cambian los datos |
| 20 | 7 | Base, v1.7, v2.0x y v2.1 en 20 y 30 consultas; ΔEX y McNemar | v2.1 es el mejor modelo, sin post-proceso |
| 21 | 7 | Resultados por familia y planificador | **20/30 = modelo**; **25/30 = sistema con post-proceso** |
| 22 | 8 · OE2 | EM, EX, TS local y VES local frente a sus metas | v2.1 cumple EX y VES local solo en 30 consultas (estimación puntual) |
| 23 | 8 | P, R, F1 y TP/FP/FN por componente SQL | Recall o sensibilidad: parte de la consulta correcta que se reproduce |
| 24 | 8 · Cierre | Hashes 49/49, adaptadores, suite TS, pruebas registradas y respaldo | Integridad comprobada y limitaciones declaradas |

## Lo que se debe decir siempre
- **Muestras:** 20 y 30 consultas exploratorias, redactadas por el autor del proyecto, sin revisión humana
  independiente.
- **TS y VES:** son adaptaciones locales a PostgreSQL. No son la TS oficial de Spider ni el VES de BIRD.
- **Validación histórica:** los «7 casos» de las etapas 1–3 son la validación histórica, no el TEST congelado.
- **Cumplimientos:** son estimaciones puntuales. En la evaluación de 30 consultas, el IC95 de EX va del 48,8 % al
  80,8 %.
