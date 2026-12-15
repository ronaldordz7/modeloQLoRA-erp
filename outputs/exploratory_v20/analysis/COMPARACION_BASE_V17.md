# Modelo base frente a QLoRA v1.7 en el DEV exploratorio (20 casos, NO CERTIFICADO)

**Mismas condiciones en las dos ejecuciones:**
- prompts y parámetros de generación idénticos (`generation_config` `f6c13725…`), decodificación voraz con
  `max_new_tokens=384` y extracción `extract_sql_v1`;
- la misma huella del piloto;
- el mismo chat template (`cd8e9439…`), que también es el del adaptador.

**Compatibilidad del adaptador v1.7** (sha `5c0c8ad5…`, fijado en el código): r=8, q_proj/v_proj, mismo modelo base.
Se entrenó con el mismo TRAIN que la rejilla, y la plantilla del generador reproduce sus 400 prompts byte a byte.

**Ejecución:** inferencia en GPU (148 s) y evaluación en PostgreSQL local aislado. Las predicciones y métricas del
modelo base, los Gold y el ledger no cambiaron.

| Métrica | Base | v1.7 |
|---|---|---|
| EX | 3/20 (15 %) | **7/20 (35 %)** |
| EX_contrato | 2/20 (10 %) | 2/20 (10 %) |
| EM texto / estructural | 0 / 0 | 0 / 0 |
| F1 micro estricto | 37,96 % | 67,66 % |
| F1 micro normalizado | 55,47 % | **72,34 %** |
| F1 macro normalizado | 55,15 % | 70,79 % |
| F1 WHERE (normalizado) | 25 % | 91 % |
| F1 ORDER BY (normalizado) | 56 % | 35 % (añade ORDER BY no pedidos) |
| Errores de ejecución | 1 (sintaxis) | 3 (1 de sintaxis, 2 semánticos de PostgreSQL) |

## Errores que quedan en v1.7 (13 casos)

| Tipo | Casos | Detalle |
|---|---|---|
| Solo orden de columnas | 0001, 0008, 0012 | Mismas columnas y filas que el Gold, en otro orden. El evaluador compara tuplas por posición |
| Proyección | 0005, 0009 | 0005 devuelve `issued_at` en lugar de `voucher_type` (P-DIM); a 0009 le falta `unit_of_measure` |
| Agregación no aplicada | 0004, 0007 | Devuelve líneas sin `SUM`/`AVG` aunque la solicitud pide `group_by` |
| Existencia (EXISTS / NOT EXISTS) | 0019, 0020, 0018 | 0019: el LEFT JOIN incluye facturas sin asiento. 0020: el JOIN multiplica filas cuando debería usar EXISTS. 0018: condición invertida (debe ser NOT EXISTS) y además alias `p` inexistente (42P01) |
| Jerarquía | 0013 | No atribuye el importe a la cuenta padre por `parent_id` |
| Varias fuentes con CTE | 0006, 0017 | 0006: columna `supplier_id` duplicada (42702) y granularidad incorrecta. 0017: alias reservado `is` (42601) y agrupa por fecha y hora |

**Aciertos EX:** 0002, 0003, 0010, 0011, 0014, 0015, 0016. Solo 0003 y 0014 aciertan también EX_contrato; el resto
cambia alias (`id`, `entry_date`, `account_code`, …).

## Distribución estructural de los 400 SQL del TRAIN v1.7

Solo se analizó el TRAIN. Tiene 98 esqueletos SQL distintos; 41 de ellos se repiten 5 o más veces y cubren 293
registros (73 %).

| Estructura | Registros | % |
|---|---|---|
| JOIN ≥1 / ≥2 / ≥3 | 316 / 110 / 2 | 79,0 / 27,5 / 0,5 |
| LEFT JOIN | 69 | 17,2 |
| Antijunta (LEFT … IS NULL) | 14 | 3,5 |
| **EXISTS / NOT EXISTS** | **0 / 0** | **0 / 0** |
| **IN (subconsulta), subconsulta derivada** | **0** | **0** |
| **Autojunta / jerarquía (`parent_id`)** | **1** | **0,2** |
| CTE / ≥2 CTE | 43 / 26 | 10,8 / 6,5 |
| GROUP BY | 242 | 60,5 |
| HAVING | 15 | 3,8 |
| ORDER BY / LIMIT | 319 / 33 | 79,8 / 8,2 |
| DISTINCT o COUNT(DISTINCT) | 16 | 4,0 |
| COALESCE | 90 | 22,5 |
| CASE / ventana / UNION | 2 / 0 / 0 | 0,5 / 0 / 0 |
| Aritmética entre agregados | 1 | 0,2 |

**Intenciones:**

| Intent | Registros |
|---|---|
| aggregate | 217 |
| list | 104 |
| ranking | 33 |
| comparison | 31 |
| timeseries | 14 |
| **detail** | **1** |

**Columnas en el SELECT:** van de 1 a 8 o más; 85 registros tienen 8 o más.
