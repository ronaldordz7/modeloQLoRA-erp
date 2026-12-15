# XiYanSQL v2.1: métricas exploratorias (NO CERTIFICADAS)

**Condiciones comunes**
- Modelo base: XiYanSQL-QwenCoder-7B-2504, con adaptadores QLoRA (r=8, q/v).
- Para todos los modelos: los mismos prompts, la misma decodificación voraz y el mismo evaluador, en PostgreSQL
  local aislado.
- EX: resultado igual al Gold. EX_contrato: además, con los mismos nombres de columna.
- P/R/F1: por cláusulas, micro y normalizado.

## Evaluación adicional (30 casos, 6 familias × 5)

| Sistema | EX | EX_contrato | EM estructural | Precision | Recall | F1 |
|---|---|---|---|---|---|---|
| Base | 14/30 (47 %) | 12/30 | 0/30 | 48,1 % | 51,3 % | 49,6 % |
| QLoRA v1.7 | 11/30 (37 %) | 11/30 | 2/30 | 54,1 % | 63,4 % | 58,4 % |
| QLoRA v2.0x | 16/30 (53 %) | 16/30 | 3/30 | 65,2 % | 72,3 % | 68,6 % |
| **QLoRA v2.1 (modelo)** | **20/30 (67 %)** | 20/30 | 5/30 | 79,2 % | 81,2 % | 80,2 % |
| **v2.1 + planificador r3 (sistema)** | **25/30 (83 %)** | 25/30 | 5/30 | 83,3 % | 84,4 % | 83,9 % |

EX por familia, comparando el modelo v2.1 con el sistema:

| Familia | v2.1 | + planificador |
|---|---|---|
| CTE_DOS_RUTAS | 0/5 | 5/5 |
| EXISTS_METRICA | 5/5 | 5/5 |
| TEMPORAL_DERIVADA | 5/5 | 5/5 |
| PROYECCION_ORDENADA | 5/5 | 5/5 |
| CTE_ESCALAR_COALESCE | 3/5 | 3/5 |
| JERARQUIA_PADRE | 2/5 | 2/5 |

## DEV exploratorio (20 casos)

| Sistema | EX | EX_contrato | F1 normalizado |
|---|---|---|---|
| Base | 3/20 | 2/20 | 55,5 % |
| v1.7 | 7/20 | 2/20 | 72,3 % |
| v2.0x | 8/20 | 5/20 | 89,1 % |
| v2.1 | 10/20 | 5/20 | 88,6 % |
| v2.1 + planificador | 10/20 | 5/20 | 88,6 % (no se activa en ningún caso) |

## Cómo leer estos datos
- **Lo que mejoran.** El modelo v2.1 supera a v2.0x sin regresiones en EX (+2 en el DEV, +4 en la evaluación
  adicional). El planificador corrige la multiplicación de filas en las consultas de dos rutas sin alterar ningún
  otro caso.
- **Lo que no resuelven.** Las jerarquías siguen en 2/5 y el EX_contrato del DEV no mejora.
- **Límites de validez:**
  - Las muestras son pequeñas: 20 y 30 casos.
  - La evaluación adicional y el TRAIN los escribió el mismo autor.
  - Dos correcciones del planificador salieron del diagnóstico de los 5 casos de dos rutas. Sin ellas, el
    resultado era 4/5 (24/30 en total).
  - Nada de esto tiene certificación humana.
- **Pendiente.** Hay un conjunto independiente en preparación: lo redactará y verificará otra persona, y el sistema
  quedó pre-registrado por hash antes de recibir esos casos. Sus resultados serán la evidencia principal.
