# Diagnóstico de las 20 predicciones del modelo base (NO CERTIFICADO)

**Entradas** (sin modificar):
- `predictions/dev_v2_exploratorio_base.jsonl` (sha `f091a5b8…`)
- `metrics/dev_v2_exploratorio_eval_base_20261108T033754Z.json` (sha `16317bde…`)

**Gold y ledger:** sin cambios.

**Método:** sin GPU ni inferencia nueva. Las 20 predicciones ya existentes se ejecutaron en PostgreSQL local aislado
sobre los fixtures del autor. Las columnas se emparejaron por nombre o por valores idénticos y se compararon las filas
en las columnas comunes. Además se contaron las convenciones de proyección del TRAIN de la rejilla
(`v1.7_json_v1.0_balanced`).

**Extracción:** funcionó en los 20 casos (todos empiezan por SELECT o WITH), así que no hay errores de formato de
generación.

## Resultado por caso

«Filas OK» significa que las filas coinciden en las columnas comunes con el fixture del autor.

| Caso | EX | EX_c | Filas OK | Error principal | Explicación concreta |
|---|---|---|---|---|---|
| 0001 | ✗ | ✗ | sí | Proyección | Faltan `first_name`, `last_name` (identidad) y `document_number` (P-DIM) |
| 0002 | ✗ | ✗ | sí | Proyección | Proyecta `pt.name AS payment_type` sin `payment_type_id`; agrupa por nombre, no por PK; sin desempate por PK (P-ORD-2b) |
| 0003 | ✓ | ✓ | sí | — | `DATE(paid_at)` equivale a `CAST(... AS DATE)` |
| 0004 | ✗ | ✗ | no (3 filas frente a 2) | Agregación / GROUP BY | Ignora `group_by: ["dish"]`: devuelve líneas sin `SUM` y faltan `dish_id` y `name` |
| 0005 | ✗ | ✗ | sí | Proyección | Faltan `series` y `number` (identidad) y `voucher_type` y `ruc` (P-DIM). La antijunta con LEFT JOIN … IS NULL es correcta |
| 0006 | ✗ | ✗ | no (3 frente a 2) | WHERE / interpretación | Lista todos los proveedores; la evidencia limita a los que tienen actividad («suppliers with activity…»). Falta `ruc` (P-DIM) |
| 0007 | ✗ | ✗ | sí | Proyección | Falta `unit_of_measure`; alias `supply_name` |
| 0008 | ✗ | ✗ | sí | Proyección (P-DIM) | Solo falta `ruc`; sin desempate por PK |
| 0009 | ✗ | ✗ | sí | Proyección | Falta `unit_of_measure`; alias `supply_name` |
| 0010 | ✗ | ✗ | sí | Proyección | Falta `unit_of_measure`; alias `id` |
| 0011 | ✗ | ✗ | sí | Proyección | Falta `unit_of_measure`; alias `id` |
| 0012 | ✗ | ✗ | sí | Proyección | Falta `unit_of_measure`; alias `supply_name` |
| 0013 | ✗ | ✗ | no (4 frente a 2) | Tablas / JOIN | Agrupa por la cuenta, no por su padre: falta la autojunta por `parent_id`, que la evidencia pide expresamente. Además usa LEFT JOIN |
| 0014 | ✗ | ✗ | sí | Proyección | Faltan `code` y `name`; alias `accounting_account`; sin desempate por PK |
| 0015 | ✓ | ✓ | sí | — | — |
| 0016 | ✓ | ✗ | sí | Alias | Solo cambian los nombres (`accounting_account_id/code/name`) |
| 0017 | ✗ | ✗ | — | Sintaxis, e interpretación | `is` como alias es palabra reservada (42601). Además agrupa por día en vez de dar el total del período y usa `quantity * unit_price` en lugar de `subtotal`, que es lo que dice la evidencia |
| 0018 | ✗ | ✗ | sí | Proyección (P-DIM) | Solo falta `ruc`; alias `supplier_name` |
| 0019 | ✗ | ✗ | no (3 frente a 2) | Tablas / JOIN | Con LEFT JOIN incluye facturas sin asiento; la evidencia dice «only invoices with at least one such entry». Faltan `series`, `number` y `voucher_type` |
| 0020 | ✗ | ✗ | sí | Proyección | Faltan `series`, `number`, `first_name` y `last_name` (identidad) y `voucher_type` y `document_number` (P-DIM) |

## Clasificación (error principal)

| Categoría | Casos | Total |
|---|---|---|
| Proyecciones, alias o políticas funcionales | 0001, 0002, 0005, 0007, 0008, 0009, 0010, 0011, 0012, 0014, 0016*, 0018, 0020 | 13 (*0016 acierta EX y falla solo EX_contrato) |
| Selección de tablas y JOIN | 0013, 0019 | 2 |
| WHERE y filtros | 0006 | 1 |
| Agregaciones y GROUP BY | 0004 | 1 |
| Sintaxis SQL | 0017 (incluye además un error de interpretación) | 1 |
| Interpretación de la solicitud | Secundaria en 0004, 0006 y 0017 | — |
| M-Schema o evidencia insuficiente | Ningún error semántico; sí afecta a la proyección (ver abajo) | — |
| Formato de generación | Ninguno | 0 |

**Con la proyección corregida, el techo sería 15/20.** Se suman los 12 casos con filas correctas que fallan EX solo
por columnas a los 3 aciertos actuales. Medido con un único fixture por caso, y en 0002, 0008 y 0014 sin desempate por
PK, que esos fixtures no prueban: coincide con los casos cuyos mutantes no se distinguen.

## ¿Es culpa del modelo o hay que comprobar antes el contrato?

- **Los errores semánticos (0004, 0006, 0013, 0017, 0019) son atribuibles al modelo.** En los cinco, la evidencia del
  prompt enuncia la regla que incumple (agrupar por plato, solo proveedores con actividad, atribuir al padre, usar
  `subtotal` y totales del período, solo facturas con asiento) o la solicitud la declara (`group_by`). El error 42601
  también es del modelo.
- **Los errores de proyección (13 casos) requieren comprobar antes el contrato.**
  - El prompt no dice qué columnas de identidad devolver: el M-Schema solo lista columnas y no hay `output_spec`. El
    modelo base no puede deducir esa convención.
  - El TRAIN sí la sigue con regularidad: `unit_of_measure` en 38 de 38 registros de supply, `code` y `name` en 41 de
    41 de cuentas, `dish_id` y `name` en 31 de 31, `series` en 19 de 21 y 36 de 38. Un adaptador entrenado debería
    aprenderla, pero es una hipótesis sin verificar.
  - Antes de optimizar para esa convención hay que confirmar que producción espera esas columnas: en G3,
    `P.familia.proyeccion` y `P.libre.proyeccion` están NO_VERIFICADO, y solo `saldo_cuenta` (4 columnas) está
    documentado.
  - La parte P-DIM (`ruc`, `document_number`, `voucher_type`, en 5 casos) depende además de la decisión P-DIM.

## Los cinco problemas que más conviene corregir para mejorar EX

1. **Columnas de identidad por defecto** (10 casos: 0001, 0002, 0005, 0007, 0009–0012, 0014, 0020). Primero hay que
   confirmar la proyección que espera producción. Luego, comprobar si el ajuste fino (v1.7/A0) la aprende o si el
   contrato debe declararla.
2. **Decisión P-DIM** (5 casos). Con P-DIM-B, 0008 y 0018 pasarían a acertar EX sin cambiar el modelo; los otros tres
   siguen necesitando las columnas de identidad.
3. **Condiciones de existencia y jerarquía** (0006, 0013, 0019): semijunta o antijunta y autojunta por `parent_id`, que
   la evidencia ya describe. Es un error del modelo.
4. **Respetar `group_by` en solicitudes `detail`** (0004).
5. **Comparaciones entre fuentes y alias reservados** (0017): totales del período, `subtotal` según la evidencia,
   evitar `is` como alias. El caso depende además de P-COMP: el objeto `comparison` no aparece en el TRAIN.

Los alias (`id` frente a `<entidad>_id`) solo afectan a EX_contrato.

## ¿Se puede evaluar exploratoriamente el adaptador histórico v1.7?

- **El adaptador existe.** Está en `outputs/adapters/xiyansql_v17_json_v10_balanced_full/` (r=8, q_proj/v_proj, mismo
  modelo base) y se entrenó con `configs/qlora_v17_json_v10_balanced.yaml` sobre el mismo TRAIN que la rejilla, que es
  el que audita G2: no hay solapamiento con el DEV. A0 es su réplica, así que su resultado sería un indicador
  aproximado y no certificado de A0.
- **Con las herramientas actuales no se puede.** `generate_dev_v2.py --exploratorio` solo admite `--model base`, y el
  camino certificado solo carga adaptadores de la rejilla con un entrenamiento completo autorizado.
- **Haría falta un cambio mínimo**, sin tocar el guard, la compuerta ni el camino certificado: en `main_exploratory`,
  una opción que acepte exclusivamente esa ruta histórica en solo lectura, registre los hashes del adaptador y conserve
  la etiqueta NO_CERTIFICADA. La evaluación sería idéntica (`evaluate_dev_v2.py --exploratorio`). No se ha
  implementado: requiere tu autorización, y la ejecución requiere GPU.
- **No serviría para seleccionar** entre A0, A1, A2 y B ni para G1.
