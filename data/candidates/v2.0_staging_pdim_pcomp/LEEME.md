# Propuestas alternativas P-DIM y P-COMP (staging, NO APLICADAS)

**Estado:** propuestas sin aplicar. Los 20 Gold (`dev_v2_pilot/pilot_20.jsonl`, `cases_phase5.py`), los fixtures y el
ledger no se tocaron; sus hashes están en `manifest.json`. Para aplicar cualquiera de ellas hace falta una decisión
funcional expresa. Aplicarla cambia el hash del caso, así que la revisión de ese caso habría que hacerla después.

Los diffs completos están en `diff_propuestas.md`; los datos, en `propuestas.jsonl`.

## P-DIM alternativa B: sin identificadores `predeterminado_recomendado` (7 casos)

**Por qué se propone:**
- El contrato de entrada solo nombra las dimensiones; no tiene `output_spec`.
- El catálogo distingue `obligatorio` y `predeterminado` de `predeterminado_recomendado`, y este último queda pendiente
  de P-DIM.
- El Gold actual exige también los recomendados (`ruc`, `document_number`, `voucher_type`), así que una salida que
  cumple el contrato pero los omite falla EX.
- El TRAIN v1.7 tampoco es uniforme: solo 25 de 51 registros con dimensión `supplier` proyectan `ruc`, y 16 de 24 con
  `customer` proyectan `document_number`.

**Qué cambia:** solo se eliminan esas columnas del SELECT. GROUP BY, filtros y filas no cambian.

| Caso | Columnas eliminadas |
|---|---|
| 0001 | document_number |
| 0005 | voucher_type, ruc |
| 0006 | ruc |
| 0008 | ruc |
| 0018 | ruc |
| 0019 | voucher_type |
| 0020 | voucher_type, document_number |

**Evidencia ya disponible, sin nueva ejecución:**
- La comparación en PostgreSQL de `audits/review_ia/` muestra filas idénticas en las columnas restantes en todos los
  escenarios.
- Las columnas eliminadas coinciden exactamente con las que esa comparación detectó como presentes solo en el Gold.

**Si se aprueba P-DIM tal como está (alternativa A),** esta propuesta se descarta y el Gold actual es correcto.

## P-COMP alternativa B: `comparison = null` (3 casos)

**Por qué se propone:** en el TRAIN de la rejilla (`v1.7_json_v1.0_balanced`, 400 registros) `comparison` vale `null`
en todos los registros, incluidos los 31 con `intent=comparison`. Los casos 0006, 0011 y 0017 llevan un objeto
`comparison` (`side_by_side_metric_comparison`, `grouped_side_by_side_comparison`) que el modelo nunca vio, y su
vocabulario en producción no está verificado.

**Qué cambia:** solo el contrato de entrada, y por tanto el prompt, que lo incluye dos veces. El SQL Gold no cambia;
las métricas siguen listadas en `metrics`. El prompt original se reproduce byte a byte con la plantilla de
entrenamiento antes de generar la variante.

**Si se aprueba P-COMP alternativa A,** esta propuesta se descarta. Esos 3 casos medirán entonces la generalización a
un campo ausente del entrenamiento, y conviene informarlo aparte.
