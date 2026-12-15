# dev_v2 — Protocolo de certificación independiente (v1)

Estado actual: 20/20 casos del piloto en `VALIDACION_AUTOMATICA`; 0 revisiones humanas independientes; 0 certificados.

## 1. Conjuntos (`configs/splits_v2.0.json`, auditoría `audits/v2.0_phase6/split_audit.json`)

| Conjunto | Uso | Regla |
|---|---|---|
| TRAIN | Entrenamiento (históricos + candidatos v2.0) | Selección final sujeta a aprobaciones pendientes |
| DEV (dev_v2) | Comparar modelos y elegir configuraciones | Nunca para entrenar; no se diseñan casos a partir de errores de modelos |
| TEST | Una única evaluación tras congelar decisiones | Test histórico sellado por su hash precomputado; no abierto. Recomendado: TEST_v2 nuevo |
| DIAGNÓSTICO RETROSPECTIVO | Validación histórica (7) | Sesgo de diseño documentado; no se usa para elegir modelos |

DEV está separado de TRAIN y del diagnóstico en los 6 niveles (SQL exacto/normalizado, esqueleto, firma de solicitud,
firma de plantilla y patrón estructural).

## 2. Estados y puertas (`src/benchmarks/certification.py`, ledger encadenado por hashes)

| Transición | Puerta (evidencia en disco) |
|---|---|
| CANDIDATO → VALIDACION_AUTOMATICA | Validador S5/S6 v1 acepta; aserciones independientes correctas; 0 pistas SQL; sin fugas |
| → REVISION_CIEGA | Revisión importada de un humano independiente, distinto del autor, con declaración de independencia |
| → ADJUDICACION | Toda discrepancia resuelta por un adjudicador distinto del autor |
| → GOLD_APROBADO | Políticas de las que depende el contrato aprobadas en `configs/business_approvals_v2.0.json` |
| → CONGELADO | Todos los casos del lote en GOLD_APROBADO; manifest del lote con hashes y cabeza del ledger |

Las 7 condiciones de GOLD_APROBADO quedan cubiertas: contrato no ambiguo (políticas aprobadas + auditor sin hallazgos),
aserciones independientes, ejecución en PostgreSQL aislado, escenarios discriminantes (S5/S6 v1), revisión independiente
documentada, discrepancias resueltas y ausencia de fugas.

## 3. Revisión ciega

1. Entregar `data/candidates/dev_v2_pilot/blind_package_v1/<caso>/paquete.json` (sin SQL Gold, fixtures ni resultados del
   autor; verificado automáticamente y por una comprobación externa).
2. El revisor devuelve un JSONL con la plantilla incluida: SQL propio, ≥2 escenarios propios con esperados calculados fuera
   de SQL, casos límite, interpretación y ambigüedades.
3. Importar: `XIYAN_LOCAL_PG_DSN=... ./venvQLoRA/bin/python src/benchmarks/dev_v2_pilot/review_import.py --submission R.jsonl`
4. Si hay discrepancias, registrar la adjudicación en `adjudications.jsonl` (caso, discrepancia, adjudicador ≠ autor,
   resolución). Volver a ejecutar `certification.py --step status`.

## 4. Protocolo especial BDEV2-0001 y BDEV2-0009

Su poder discriminante procede solo de fixtures del autor. El revisor, sin ver SQL ni fixtures, debe aportar escenarios
propios que (a) produzcan filas en al menos un escenario nuevo y (b) distingan todos los mutantes del HAVING (umbral `>`
frente a `>=` y eliminación del HAVING). El importador lo comprueba (`mutantes_having`). El SQL Gold no se modifica.
