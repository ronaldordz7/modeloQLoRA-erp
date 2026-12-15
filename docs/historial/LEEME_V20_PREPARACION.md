# XiYanSQL v2.0 — preparación, NO entrenar todavía

Este paquete aprovecha v1.7, el ajuste focalizado v1.8.3 y el intento de curación v1.9. **No modifica el ERP ni consulta PostgreSQL**. No incluye credenciales ni el test congelado.

## Contenido y estado

| Carpeta / archivo | Qué es | Estado |
|---|---|---|
| `data/processed/v2.0_safe_base_400/train_xiyansql.jsonl` | 100 Gold originales + 276 variantes temporales + 24 saldo v1.8.3 | **Staging**, no entrenamiento final |
| `data/candidates/v2.0_structural_review/proposed_20.jsonl` | 12 CTE, 4 JOIN, 4 SELECT/ORDER diseñados con el esquema contable existente | **Fuera de train**, revisión semántica pendiente |
| `audits/v2.0/review_decisions.csv` | Evidencia y aprobación explícita por caso | Pendiente, ninguno preaprobado |
| `audits/v2.0/plan_benchmark_25.csv` | 25 escenarios para futura validación de desarrollo | **Solo plan**; no son ejemplos Gold ni deben puntuar métricas |
| `audits/v2.0/manifest_staging.json` | Datos de procedencia y limitaciones | Generado |
| `audits/v2.0/provenance_400.csv` | Procedencia por registro | Generado |
| `scripts/preparar_v20.py` | Verificador, prueba sintética y compuerta de finalización | Funcional |

**Diferencia frente a v1.9:** se excluyen del staging las 60 variantes estructurales que seguían sin certificación semántica. No se sustituyen por ejemplos supuestamente Gold sin revisar. Se conservan las 43 CTE del dataset anterior, que siguen derivando de 13 casos originales; las 12 CTE nuevas son **propuestas no entrenables** hasta la aprobación.

## Comandos

Desde `~/proyectos/modeloQLoRA`:

```bash
./venvQLoRA/bin/python scripts/preparar_v20.py --mode check
./venvQLoRA/bin/python scripts/preparar_v20.py --mode sqlite
```

`--mode check` requiere `sqlglot` (instalado en el venv del proyecto). Verifica los 400 + 20 SQL en modo PostgreSQL, raíces SELECT, prompts JSON, IDs y coincidencias exactas con la validación histórica (7 casos). **No lee el test congelado**. `--mode sqlite` usa solo una base ficticia en RAM, prueba los 20 casos e incluye ocho aserciones independientes basadas en importes artificiales.

## Antes de entrenar

1. Revisar los 20 casos en `proposed_20.jsonl`: pregunta JSON (dos apariciones en el prompt), M-Schema, SQL esperado, agrupación, desempates, `NULL`, filtros y coherencia del contrato. Algunas métricas y condiciones nuevas pueden no estar soportadas por el planificador actual; revisarlas contra el contrato antes de aprobar.
2. Validar semántica con datos representativos y autorización; si se usa el PostgreSQL compartido, hacerlo **solo mediante SELECT, transacción READ ONLY, `SET LOCAL statement_timeout` y límites estrictos**, sin crear tablas ni ejecutar pruebas de carga. La prueba SQLite no sustituye esta comprobación.
3. Registrar en `audits/v2.0/review_decisions.csv` `estado=APROBADO`, nombre de `revisor` y descripción en `evidencia` para los casos efectivamente aprobados. No cambiar las aprobaciones a ciegas.
4. Preparar y revisar casos **nuevos e independientes** para el benchmark de desarrollo. `plan_benchmark_25.csv` es un guion de cobertura, sin SQL ni resultados. No reutilizar los 20 casos candidatos del entrenamiento como evaluación final ni consultar el test congelado.
5. Solo tras aprobar los 20 casos:

```bash
./venvQLoRA/bin/python scripts/preparar_v20.py --mode finalize
```

El modo `finalize` se detiene si falta una sola aprobación justificada. Una vez aprobado, crea **sin sobrescritura**:

- `data/processed/v2.0_reviewed_400/train_xiyansql.jsonl`: 100 originales + 256 temporales + 24 saldo + 20 estructurales aprobados.
- `configs/qlora_v20_reviewed_400.yaml`: mantiene los hiperparámetros v1.7 para una comparación controlada, con rutas de salida nuevas.

Esto **no significa que v2.0 vaya a mejorar EM/EX/F1**, y la validación histórica de 7 casos es demasiado pequeña para demostrar generalización. Antes del primer entrenamiento v2.0, congelar un benchmark independiente ampliado y decidir el protocolo de métricas.

## Seguridad y limitaciones

- ERP sin cambios. Scripts trabajan en `modeloQLoRA`; no hacen importaciones de `ai-service` ni se conectan a Neon.
- Ningún dato de prueba final se leyó para construir los ejemplos.
- Los ejemplos de saldo se verificaron anteriormente con datos sintéticos, pero son 24 variantes de una misma familia SQL.
- Los 20 nuevos ejemplos se basan en `journal_entry`, `journal_entry_detail` y `accounting_account`; algunos valores de solicitud requieren revisión de compatibilidad con el planificador JSON del ERP. No certificar automáticamente.
- EM oficial, EX oficial, TS y VES **no** se calculan en este paquete.
