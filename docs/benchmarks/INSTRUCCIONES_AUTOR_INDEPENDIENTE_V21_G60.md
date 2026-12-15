# Redacción independiente de 60 consultas de evaluación (los_betos, PostgreSQL) — versión 2

Gracias por colaborar. Le pedimos que **redacte y verifique 60 consultas nuevas** sobre la base de datos
`los_betos`, la de un restaurante con compras, ventas, inventario y contabilidad. Con ellas se comparará cuánto
aprendió a escribir SQL un modelo de lenguaje antes y después de su ajuste. Para que la comparación sirva, las
consultas deben ser **suyas**: nadie del proyecto conoce sus respuestas y no se usarán para ajustar nada.

*Versión 2 del paquete. Sustituye al paquete v1 (20 casos complejos); si recibió el v1, no lo use.*

## 1. Qué recibe

| Archivo | Contenido |
|---|---|
| `esquema_los_betos.mschema.txt` | Las 16 tablas, con columnas, tipos, claves primarias y claves foráneas |
| `vocabulario_contrato.json` | Claves de la solicitud JSON, intenciones, dimensiones, métricas (con su definición de negocio), conceptos de fecha, filtros y condiciones conocidos |
| `plantilla_caso.json` | El formato de un caso, campo por campo |
| `cobertura_requerida.json` | Cuántos casos de cada dificultad, qué estructuras y qué escenarios hacen falta |

Use **solo** estos archivos y su propio criterio. Si tiene acceso al repositorio del proyecto, **no abra** nada bajo
`data/`, `outputs/` ni `src/`. Allí están los casos anteriores y las respuestas de los modelos, y verlos invalidaría
su independencia. No use como modelo consultas que haya visto del proyecto.

## 2. Qué debe entregar

Un archivo `casos_<su_nombre>.jsonl` con 60 casos, uno por línea, más una última línea de declaración (§7). Los
identificadores van de `IND60-01` a `IND60-60`. Cada caso incluye:

1. **`categoria`**: `BASICA`, `INTERMEDIA` o `AVANZADA` (§3).
2. **`pregunta`**: la pregunta de negocio en español, tal como la haría un usuario.
3. **`request`**: la solicitud JSON con las 12 claves del vocabulario. Puede usar métricas, dimensiones o filtros
   que no estén en el vocabulario si los define con claridad en `evidence`.
4. **`evidence`**: en inglés y en prosa, las definiciones de negocio necesarias: qué tabla y columna corresponde a
   cada dato, qué fecha se aplica, cómo se relacionan las entidades y qué pasa con lo que no tiene actividad o tiene
   valores nulos. No escriba SQL ni la lista de columnas de salida: esta se añade automáticamente a partir de `salida`.
5. **`sql_gold`**: su respuesta, una sola sentencia `SELECT` de PostgreSQL.
6. **`salida`**: los nombres de las columnas del resultado, en orden.
7. **`tablas_esperadas`**: las tablas que su respuesta necesita.
8. **`escenarios`**: al menos 2 conjuntos de datos pequeños, cada uno con el **resultado esperado calculado a mano**
   (no copie lo que devuelva su SQL; calcúlelo usted y compárelo después).
9. **`errores_habituales`**: al menos 2 consultas incorrectas pero plausibles, cada una con su `tipo`. Cada error
   debe dar un resultado distinto del correcto en al menos un escenario de ese mismo tipo.

## 3. Dificultades (20 casos de cada una)

El validador comprueba la dificultad en su `sql_gold`, no solo en la etiqueta:

| Dificultad | Qué es | Comprobación |
|---|---|---|
| `BASICA` | Selección de filas: columnas, `WHERE`, filtros, orden y JOIN sencillos | Sin agregaciones, GROUP BY, HAVING, CTE, subconsultas, EXISTS ni autouniones; como máximo 2 tablas |
| `INTERMEDIA` | Agregaciones: totales, conteos, promedios, GROUP BY, HAVING, periodos de fechas y métricas | Con agregación o GROUP BY; sin CTE, EXISTS ni autouniones; como máximo 3 tablas |
| `AVANZADA` | CTE, EXISTS / NOT EXISTS, jerarquías (una tabla relacionada consigo misma) y consultas con varias relaciones | Con CTE, EXISTS, autounión o al menos 3 tablas relacionadas |

Mínimos por dificultad, contados sobre las estructuras de su SQL:

| Dificultad | Mínimos |
|---|---|
| BASICA | 12 casos con WHERE y 6 con JOIN |
| INTERMEDIA | 12 con GROUP BY, 6 con filtro de fechas y 2 con HAVING |
| AVANZADA | 4 con CTE, 4 con EXISTS o NOT EXISTS, 3 jerarquías y 4 con al menos 3 tablas |

**Diversidad:**
- Use al menos 12 tablas distintas en total, y al menos 6 dentro de cada dificultad.
- Ninguna tabla debe aparecer en más de 24 casos.
- Reparta las preguntas entre compras, ventas, inventario, contabilidad y carta o pedidos.
- Varíe las entidades, las métricas, los periodos y la forma de las consultas. No repita una consulta cambiando
  solo un valor.

## 4. Escenarios de datos

Cada escenario lleva una lista `tipos` con lo que pone a prueba:

| Tipo | Qué debe contener el escenario | Mínimo de casos |
|---|---|---|
| `LIMITE_FECHAS` | Filas justo en el inicio y justo en el fin del periodo, y fechas con hora | 12 |
| `ERROR_JOIN` | Datos en los que unir por la columna equivocada, invertir la relación o usar el tipo de JOIN incorrecto cambia el resultado | 15 |
| `DUPLICACION_IMPORTES` | Una entidad con varias filas relacionadas, de modo que un JOIN mal planteado multiplicaría importes o conteos | 6 |
| `ENTIDAD_SIN_ACTIVIDAD` | Entidades sin filas relacionadas en el periodo o en una de las fuentes | 6 |
| `VALORES_NULOS` | Columnas con NULL que cambian el resultado (filtros, sumas, conteos o JOIN) | 6 |
| `UMBRAL_FILTRO` | Valores exactamente en el umbral de un filtro o de un HAVING, y justo por encima y por debajo | 10 |

Al menos un escenario de cada caso debe devolver filas.

Formato de los datos: `{"tabla": [{"columna": valor, ...}, ...]}`. Puede omitir las columnas que no importen
(reciben NULL o un valor neutro), pero indique siempre las claves foráneas que use. Las fechas van como
`"2031-03-01"` y las fechas con hora como `"2031-03-01 10:30:00"`. Use años entre 2030 y 2035.

## 5. Verificación

Revise cada caso con estas preguntas:
- ¿Cada resultado esperado está calculado a mano y coincide con lo que pide la pregunta?
- ¿La `evidence` basta para que otra persona llegue a la misma respuesta?
- ¿Cada error habitual falla en algún escenario de su tipo?

Si puede, pida a una segunda persona que recalcule los resultados esperados de una muestra de casos.

## 6. Validación automática

El responsable del proyecto ejecutará el validador en una base PostgreSQL aislada y le devolverá un informe por
caso. El informe comprueba:
- el formato;
- la dificultad;
- los resultados esperados;
- los errores habituales;
- la cobertura;
- que la consulta no coincida exactamente con material anterior del proyecto. Si coincide, el informe se lo dirá,
  pero no le mostrará ese material.

Corrija y vuelva a entregar hasta que el informe quede limpio. El responsable no modifica sus casos: si algo está
mal, se lo devuelve.

## 7. Declaración (última línea del archivo)

```json
{"declaracion": true, "autor": "<nombre>", "verificado_por": "<nombre>", "fecha": "AAAA-MM-DD",
 "texto": "Redacté y verifiqué estos casos de forma independiente, sin ver consultas, respuestas ni resultados anteriores del proyecto."}
```

`verificado_por` puede ser usted o la segunda persona que recalculó los resultados esperados. Las métricas que se
obtengan seguirán siendo **exploratorias, no certificadas**.
