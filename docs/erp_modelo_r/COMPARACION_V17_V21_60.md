# Modelo R v2.1 — TEST-001..060 (comparación con PostgreSQL directo y v1.7)

- Referencia: `eval/sql/results/report_groq.json` @ `146983e9` (solo `gold_rows`), mismo criterio EX estricto que v1.7.
- Ejecución v2.1: 60/60, 58 en PostgreSQL, estados {'respondida': 53, None: 1, 'sin_datos': 4, 'no_resoluble': 2}, tiempo 820 s.
- Ventanas BD: v1.7 ['2026-11-11 00:16:07.76306+00', '2026-11-11 00:30:05.725908+00'] · v2.1 ['2026-11-11 01:16:55.763102+00', '2026-11-11 01:30:58.083976+00']; WAL v2.1 ['0/283AE380', '0/283B1AA8'].

**EX v1.7 = 53,3 % (32/60) · EX v2.1 = 45,0 % (27/60)**

Transiciones: {'igual_no_correcto': 27, 'igual_correcto': 26, 'empeora': 6, 'mejora': 1}

| Grupo | n | v1.7 | v2.1 |
|---|---|---|---|
| caja | 14 | 8 (57,1 %) | 7 (50,0 %) |
| compras | 14 | 7 (50,0 %) | 6 (42,9 %) |
| contabilidad | 7 | 2 (28,6 %) | 2 (28,6 %) |
| inventario | 11 | 8 (72,7 %) | 8 (72,7 %) |
| ventas | 14 | 7 (50,0 %) | 4 (28,6 %) |
| dificil | 12 | 1 (8,3 %) | 0 (0,0 %) |
| facil | 16 | 12 (75,0 %) | 12 (75,0 %) |
| medio | 32 | 19 (59,4 %) | 15 (46,9 %) |

Categorías de error v1.7: {'cifras_distintas': 2, 'columnas_extra_con_gold_contenido': 15, 'valores_distintos': 2, 'rechazo_validacion': 2, 'columnas_distintas': 2, 'cantidad_filas': 1, 'sin_filas': 2, 'filas_de_mas': 1, 'null_vs_valor': 1}
Categorías de error v2.1: {'cifras_distintas': 1, 'columnas_extra_con_gold_contenido': 16, 'orden': 2, 'valores_distintos': 3, 'columnas_distintas': 4, 'cantidad_filas': 1, 'sin_filas': 2, 'rechazo_validacion': 2, 'filas_de_mas': 1, 'null_vs_valor': 1}

| ID | Mód. | Dif. | v1.7 | v2.1 | Cambio | Explicación v2.1 |
|---|---|---|---|---|---|---|
| TEST-001 | ventas | facil | INCORRECTO | INCORRECTO | igual_no_correcto | mismas claves, cifras distintas |
| TEST-002 | ventas | medio | CORRECTO | CORRECTO | igual_correcto |  |
| TEST-003 | ventas | medio | INCORRECTO | INCORRECTO | igual_no_correcto | columnas distintas (2 vs 4) |
| TEST-004 | ventas | facil | CORRECTO | CORRECTO | igual_correcto |  |
| TEST-005 | ventas | dificil | CORRECTO | INCORRECTO | empeora | columnas distintas (2 vs 3) |
| TEST-006 | ventas | medio | CORRECTO | INCORRECTO | empeora | mismas filas en distinto orden; el Gold define ORDER BY |
| TEST-007 | ventas | dificil | INCORRECTO | INCORRECTO | igual_no_correcto | columnas distintas (2 vs 3) |
| TEST-008 | compras | facil | CORRECTO | CORRECTO | igual_correcto |  |
| TEST-009 | compras | medio | INCORRECTO | INCORRECTO | igual_no_correcto | columnas distintas (2 vs 3) |
| TEST-010 | compras | medio | INCORRECTO | INCORRECTO | igual_no_correcto | valores distintos |
| TEST-011 | compras | medio | CORRECTO | CORRECTO | igual_correcto |  |
| TEST-012 | compras | facil | CORRECTO | CORRECTO | igual_correcto | orden del Gold no determinado (empates en la clave ORDER BY); no se exige |
| TEST-013 | compras | dificil | INCORRECTO | INCORRECTO | igual_no_correcto | valores distintos |
| TEST-014 | compras | dificil | ERROR | INCORRECTO | igual_no_correcto | columnas distintas (4 vs 7) |
| TEST-015 | caja | facil | CORRECTO | CORRECTO | igual_correcto |  |
| TEST-016 | caja | facil | CORRECTO | CORRECTO | igual_correcto |  |
| TEST-017 | caja | medio | INCORRECTO | INCORRECTO | igual_no_correcto | columnas distintas (2 vs 4) |
| TEST-018 | caja | medio | INCORRECTO | INCORRECTO | igual_no_correcto | columnas distintas (3 vs 4) |
| TEST-019 | caja | facil | CORRECTO | CORRECTO | igual_correcto |  |
| TEST-020 | caja | medio | CORRECTO | CORRECTO | igual_correcto |  |
| TEST-021 | caja | dificil | INCORRECTO | INCORRECTO | igual_no_correcto | columnas distintas (2 vs 3) |
| TEST-022 | inventario | medio | CORRECTO | CORRECTO | igual_correcto | orden del Gold no determinado (empates en la clave ORDER BY); no se exige |
| TEST-023 | inventario | medio | CORRECTO | CORRECTO | igual_correcto |  |
| TEST-024 | inventario | medio | CORRECTO | CORRECTO | igual_correcto |  |
| TEST-025 | inventario | medio | CORRECTO | CORRECTO | igual_correcto |  |
| TEST-026 | inventario | facil | CORRECTO | CORRECTO | igual_correcto |  |
| TEST-027 | inventario | medio | INCORRECTO | INCORRECTO | igual_no_correcto | columnas distintas (2 vs 3) |
| TEST-028 | inventario | medio | CORRECTO | CORRECTO | igual_correcto |  |
| TEST-029 | contabilidad | medio | CORRECTO | CORRECTO | igual_correcto |  |
| TEST-030 | contabilidad | dificil | INCORRECTO | INCORRECTO | igual_no_correcto | columnas distintas (3 vs 6) |
| TEST-031 | contabilidad | facil | INCORRECTO | INCORRECTO | igual_no_correcto | cantidad de filas distinta (1 vs 2) |
| TEST-032 | contabilidad | dificil | INCORRECTO | INCORRECTO | igual_no_correcto | columnas distintas (5 vs 7) |
| TEST-033 | contabilidad | medio | INCORRECTO | INCORRECTO | igual_no_correcto | Modelo R sin filas; PostgreSQL devolvió 1 |
| TEST-034 | contabilidad | medio | INCORRECTO | INCORRECTO | igual_no_correcto | columnas distintas (3 vs 6) |
| TEST-035 | contabilidad | medio | CORRECTO | CORRECTO | igual_correcto |  |
| TEST-036 | ventas | facil | INCORRECTO | INCORRECTO | igual_no_correcto | columnas distintas (1 vs 2); cantidad de filas distinta (1 vs 2) |
| TEST-037 | ventas | medio | CORRECTO | CORRECTO | igual_correcto |  |
| TEST-038 | ventas | medio | INCORRECTO | INCORRECTO | igual_no_correcto | columnas distintas (2 vs 4) |
| TEST-039 | ventas | facil | CORRECTO | CORRECTO | igual_correcto |  |
| TEST-040 | ventas | dificil | INCORRECTO | INCORRECTO | igual_no_correcto | columnas distintas (2 vs 3) |
| TEST-041 | ventas | medio | CORRECTO | INCORRECTO | empeora | mismas filas en distinto orden; el Gold define ORDER BY |
| TEST-042 | ventas | dificil | INCORRECTO | INCORRECTO | igual_no_correcto | columnas distintas (2 vs 3) |
| TEST-043 | compras | facil | CORRECTO | CORRECTO | igual_correcto |  |
| TEST-044 | compras | medio | INCORRECTO | INCORRECTO | igual_no_correcto | columnas distintas (2 vs 3) |
| TEST-045 | compras | medio | CORRECTO | INCORRECTO | empeora | valores distintos |
| TEST-046 | compras | medio | CORRECTO | CORRECTO | igual_correcto |  |
| TEST-047 | compras | facil | CORRECTO | CORRECTO | igual_correcto | orden del Gold no determinado (empates en la clave ORDER BY); no se exige |
| TEST-048 | compras | dificil | INCORRECTO | INCORRECTO | igual_no_correcto | columnas distintas (2 vs 4) |
| TEST-049 | compras | dificil | ERROR | ERROR | igual_no_correcto | validación del sistema rechazó el SQL (UNRESOLVED_REFERENCE); no llegó a PostgreSQL |
| TEST-050 | caja | facil | CORRECTO | CORRECTO | igual_correcto |  |
| TEST-051 | caja | facil | CORRECTO | CORRECTO | igual_correcto |  |
| TEST-052 | caja | medio | CORRECTO | CORRECTO | igual_correcto | ambos sin filas |
| TEST-053 | caja | medio | INCORRECTO | INCORRECTO | igual_no_correcto | PostgreSQL sin filas; Modelo R devolvió 1 |
| TEST-054 | caja | facil | INCORRECTO | INCORRECTO | igual_no_correcto | NULL distintos (0 vs 1); mismas claves, cifras distintas |
| TEST-055 | caja | medio | CORRECTO | ERROR | empeora | validación del sistema rechazó el SQL (FILTER_NOOP); no llegó a PostgreSQL |
| TEST-056 | caja | dificil | INCORRECTO | INCORRECTO | igual_no_correcto | Modelo R sin filas; PostgreSQL devolvió 1 |
| TEST-057 | inventario | medio | CORRECTO | CORRECTO | igual_correcto | orden del Gold no determinado (empates en la clave ORDER BY); no se exige |
| TEST-058 | inventario | medio | INCORRECTO | CORRECTO | mejora |  |
| TEST-059 | inventario | medio | INCORRECTO | INCORRECTO | igual_no_correcto | columnas distintas (2 vs 4) |
| TEST-060 | inventario | medio | CORRECTO | INCORRECTO | empeora | columnas distintas (2 vs 3) |
