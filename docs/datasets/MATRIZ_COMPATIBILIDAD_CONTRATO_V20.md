# Matriz de compatibilidad del contrato — XiYanSQL v2.0

Fuentes: datos de entrenamiento (`data/processed/*`), contrato experimental (`configs/request_contract_v2.0_experimental.json`)
e inferencia documentada **solo en modeloQLoRA** (`LEEME_V183_SALDO.md`, `LEEME_PROMPT_AB_V184.md`,
`scripts/parche_evidencia_saldo_v184.py`, `docs/datasets/request_contract_v1.1.md`). No se accedió al ERP.
VERIFICADO = comprobado en datos del proyecto; DOCUMENTADO = afirmado en la documentación del proyecto, sin acceso al código
del ERP; NO VERIFICADA = sin evidencia suficiente.

| # | Elemento | Entrenamiento (v1.0) | Experimental 2.0-exp | Inferencia documentada | Proyección SQL esperada | Estado |
|---|---|---|---|---|---|---|
| 1 | Claves de la solicitud | 12 claves (VERIFICADO, 400/400) | 12 + `output_spec` opcional | 12 claves canónicas en `plan_to_request` (DOCUMENTADO) | — | v1.0↔inferencia **COMPATIBLE (DOCUMENTADO)**; 2.0-exp **INCOMPATIBLE** |
| 2 | Serialización JSON en el prompt | Compacta, claves ordenadas, aparece 2 veces (VERIFICADO) | igual | No descrita | — | **NO VERIFICADA** |
| 3 | Plantilla del prompt y chat template | Delimitadores `〖〗`, plantilla XiYan, chat template Qwen con system por defecto (VERIFICADO) | igual | "Mismo prompt que genera el ERP" sin confirmar byte a byte | — | **NO VERIFICADA** |
| 4 | M-Schema | Reconstruido con `TRAINED_COLUMNS`/`mschema.py` | igual | Identidad byte a byte no confirmada (LEEME_V183) | — | **NO VERIFICADA** |
| 5 | Evidencia (texto) | 11 Gold con pistas SQL; saldo: "Group debit and credit by account…" | reescrituras propuestas (no aplicadas) | `evidence.py` del ERP; el parche v184 (añade pistas como "Use GROUP BY aa.id…") existe, pero se desconoce si se aplicó | — | **NO VERIFICADA**; riesgo: limpiar evidencias en entrenamiento y no en producción |
| 6 | `journal_entry.status` / P-4 | 0/400 SQL usan `status` (VERIFICADO) | igual | Oculto al modelo; P-4 añadido por `generator.py` (DOCUMENTADO) | sin filtro de status en el SQL del modelo | **COMPATIBLE (DOCUMENTADO)** |
| 7 | Salida de `saldo_cuenta` | 24/24 proyectan exactamente 4 columnas (VERIFICADO, P-DIM-EXC) | igual | `result_adapter`: `account_code, account_type, total_debit, total_credit` (DOCUMENTADO) | 4 columnas, en ese orden | **COMPATIBLE** |
| 8 | Saldo: sin CTE, subconsultas ni COALESCE | SQL de saldo sin ninguno de los tres (VERIFICADO por el auditor) | igual | Prohibidos en `result_adapter` (DOCUMENTADO) | JOIN de 3 tablas + GROUP BY | **COMPATIBLE** |
| 9 | Período `[start, end_exclusive)` | VERIFICADO en 400/400 (R12 sin errores) | igual | `journal_entry_date` en saldo (DOCUMENTADO); otras rutas no descritas | `>= start AND < end` | Saldo **COMPATIBLE**; resto **NO VERIFICADA** |
| 10 | Objeto `comparison` | Siempre `null` en el Gold (VERIFICADO) | vocabulario del catálogo | Clave presente; valores no descritos | sin cambio de SQL | **NO VERIFICADA** (la validación usa otro vocabulario) |
| 11 | Métricas por fila `line_*` | No existen | propuestas | Vocabulario del planificador no descrito | alias `line_debit`/`line_credit` | **NO VERIFICADA** |
| 12 | Desempate por PK con LIMIT (P-ORD-2b) | 9 rankings sin desempate por PK | PK obligatoria | Orden de rutas no-saldo no descrito | `ORDER BY métrica, pk LIMIT n` | **NO VERIFICADA** |
| 13 | Identidad de dimensiones (P-DIM) | Mezcla observada; 4 identificadores frecuentes | catálogo en 3 niveles | Solo saldo descrito (excepción de 4 columnas) | identidad + métricas | Saldo **COMPATIBLE**; resto **NO VERIFICADA** |
| 14 | NULL / COALESCE (P-NULL) | COALESCE en 27 ítems | regla NOT NULL | Prohibido en saldo (DOCUMENTADO) | `COALESCE(SUM(x),0)` solo con x NOT NULL | Saldo **COMPATIBLE**; resto **NO VERIFICADA** |
| 15 | Atributos narrativos / opcionales | Proyectados sin solicitud | `output_spec.narrative_fields` | No existe un mecanismo para pedirlos | según la decisión P-ATTR | Alternativas A/B **COMPATIBLES**; C **INCOMPATIBLE** |
| 16 | Nombres de columna = id de métrica | 400/400 con alias de métrica (salvo los 5 casos P-METRIC) | igual | Exigido en saldo (DOCUMENTADO) | alias = id de métrica | Saldo **COMPATIBLE**; resto **NO VERIFICADA** |

**Conclusión.** Solo la ruta `saldo_cuenta` tiene correspondencia documentada de extremo a extremo. Las filas 2–5 (formato
del prompt, M-Schema y evidencia) son el mayor riesgo de desajuste entre entrenamiento y servicio. Su verificación
requiere obtener del ERP, sin modificarlo, un ejemplo real del prompt generado por cada ruta.
