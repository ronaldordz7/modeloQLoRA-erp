# Redacción independiente de consultas de evaluación (los_betos, PostgreSQL)

Gracias por colaborar. Le pedimos que **redacte y verifique entre 15 y 20 consultas nuevas** sobre la base de datos
`los_betos`, la de un restaurante con compras, ventas, inventario y contabilidad. Con ellas se evaluará un sistema
que traduce solicitudes en SQL. Para que la evaluación sirva, sus casos deben ser **suyos**: no conocemos sus
respuestas y no las usaremos para ajustar nada.

## 1. Qué recibe

| Archivo | Contenido |
|---|---|
| `esquema_los_betos.mschema.txt` | Tablas, columnas, tipos, claves primarias y claves foráneas |
| `vocabulario_contrato.json` | Claves de la solicitud JSON, intenciones, dimensiones, métricas (con su definición de negocio), conceptos de fecha, filtros y condiciones conocidos |
| `plantilla_caso.json` | El formato de un caso, campo por campo |
| `cobertura_requerida.json` | Cuántos casos de cada categoría y qué escenarios hacen falta |

Use **solo** estos archivos y su propio criterio. Si tiene acceso al repositorio del proyecto, **no abra** nada bajo
`data/`, `outputs/` ni `src/`. Allí están los casos anteriores y las respuestas del sistema, y verlos invalidaría su
independencia. No use como modelo consultas que haya visto del proyecto.

## 2. Qué debe entregar

Un archivo `casos_<su_nombre>.jsonl` con un caso por línea y una última línea de declaración (formato en
`plantilla_caso.json`). Cada caso incluye:

1. **`pregunta`**: la pregunta de negocio en español, tal como la haría un usuario.
2. **`request`**: la solicitud JSON con las 12 claves del vocabulario. Puede usar métricas o dimensiones que no
   estén en el vocabulario si las define con claridad en `evidence`.
3. **`evidence`**: en inglés y en prosa, las definiciones de negocio necesarias: qué tabla y columna es cada importe,
   qué fecha se aplica a cada cosa, cómo se relacionan las entidades y qué pasa con lo que no tiene actividad. No
   escriba SQL ni la lista de columnas de salida: esta se añade automáticamente a partir de `salida`.
4. **`sql_gold`**: su respuesta, una sola sentencia `SELECT` de PostgreSQL.
5. **`salida`**: los nombres de las columnas del resultado, en orden.
6. **`tablas_esperadas`**: las tablas que su respuesta necesita.
7. **`escenarios`**: al menos 2 conjuntos de datos pequeños, cada uno con el **resultado esperado calculado a mano**
   (no copie lo que devuelva su SQL; calcúlelo usted y compárelo después).
8. **`errores_habituales`**: al menos 2 consultas incorrectas pero plausibles, cada una con su `tipo`. Cada error
   debe dar un resultado distinto del correcto en al menos un escenario de ese mismo tipo.

## 3. Categorías

| Categoría | Qué es | Casos |
|---|---|---|
| `DOS_RUTAS` | Dos o más métricas de una misma entidad que proceden de tablas de hechos distintas, cada una con su propia relación hasta la entidad. Ejemplo de necesidad: lo facturado y lo cobrado por cliente en un periodo | 4–6 |
| `JERARQUIA` | Relaciones de una tabla consigo misma, como cuenta padre y subcuenta | 3–5 |
| `AGREGACION` | Totales, conteos o promedios por una o varias dimensiones, con o sin filtros, HAVING u orden | 3–5 |
| `FUERA_ALCANCE` | Necesidades de varias fuentes con alguna complicación adicional: un filtro propio de una de las fuentes, un promedio, tres fuentes, dos dimensiones, una comparación entre periodos, etc. | 3–5 |

Total: entre 15 y 20 casos. Varíe las tablas, los periodos y las preguntas. No repita la misma consulta cambiando
solo un valor.

## 4. Escenarios de datos

Cada escenario lleva una lista `tipos` con lo que pone a prueba:

| Tipo | Qué debe contener el escenario |
|---|---|
| `DUPLICACION_IMPORTES` | Una entidad con varias filas en una fuente y varias en otra, de modo que un JOIN directo multiplicaría los importes o los conteos |
| `ENTIDAD_SIN_ACTIVIDAD` | Entidades con actividad solo en una fuente y entidades sin ninguna actividad en el periodo |
| `LIMITE_FECHAS` | Filas justo en el inicio y justo en el fin del periodo, y filas cuya fecha cae dentro del periodo en una tabla pero fuera en la tabla relacionada |
| `ERROR_JOIN` | Datos en los que unir por la columna equivocada, invertir la relación o usar el tipo de JOIN incorrecto cambia el resultado |

Requisitos:
- Los casos `DOS_RUTAS` deben cubrir los **cuatro** tipos entre sus escenarios.
- En todo el paquete, cada tipo debe aparecer en al menos 5 casos.
- Al menos un escenario de cada caso debe devolver filas.

Formato de los datos: `{"tabla": [{"columna": valor, ...}, ...]}`. Puede omitir las columnas que no importen
(reciben NULL o un valor neutro), pero indique siempre las claves foráneas que use. Las fechas van como
`"2031-03-01"` y las fechas con hora como `"2031-03-01 10:30:00"`. Use años entre 2030 y 2035.

## 5. Verificación

Revise cada caso con estas preguntas:
- ¿Cada resultado esperado está calculado a mano y coincide con lo que pide la pregunta?
- ¿La `evidence` basta para que otra persona llegue a la misma respuesta?
- ¿Cada error habitual falla en algún escenario de su tipo?

El responsable del proyecto ejecutará el validador automático en una base PostgreSQL aislada y le devolverá un
informe con los problemas de cada caso. El informe le indicará si un caso se parece demasiado a material anterior,
pero no le mostrará ese material. Corrija y vuelva a entregar hasta que el informe quede limpio.

## 6. Declaración (última línea del archivo)

```json
{"declaracion": true, "autor": "<nombre>", "verificado_por": "<nombre>", "fecha": "AAAA-MM-DD",
 "texto": "Redacté y verifiqué estos casos de forma independiente, sin ver consultas, respuestas ni resultados anteriores del proyecto."}
```

`verificado_por` puede ser usted o una segunda persona que haya revisado los resultados esperados. Las métricas que
se obtengan seguirán siendo **exploratorias, no certificadas**.
