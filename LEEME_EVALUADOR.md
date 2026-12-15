# XiYanSQL — evaluador comparativo reproducible (etapa 1)

Propósito: comparar v1.7, v1.8.3 y v1.9 sin modificar el ERP ni los adaptadores. Los scripts solo van en `~/proyectos/modeloQLoRA/scripts/`.

## Métricas

- **EM textual:** igualdad estricta de SQL luego de quitar espacios exteriores. No es EM oficial Spider.
- **EM AST SQLGlot normalizado:** canoniza sintaxis con SQLGlot. No equivale a EM oficial ni equivalencia semántica.
- **Set proxy:** igualdad de conjuntos de componentes AST definidos por `evaluate_sql_components_v1.py`. No es Spider.
- **Precisión/Recall/F1:** micro y macro por cláusula de los mismos componentes AST. Mantiene posiciones en SELECT/ORDER BY; proyecciones adicionales son errores estructurales, aunque el SQL pueda ser funcional.
- **EX:** se puede medir **aparte** en 4 consultas de saldo de octubre 2026 reutilizando el comparador de PostgreSQL que ya funcionó para v1.7/v1.8.3. Es preliminar, no una EX oficial del modelo.
- **TS (Test Suite Accuracy):** pendiente, requiere múltiples estados o fixtures controlados y resultados esperados por pregunta. Una sola base compartida no equivale a un test suite robusto.
- **VES (Valid Efficiency Score):** pendiente; solo se medirá en consultas correctas, con benchmarks controlados de latencia/eficiencia y réplicas. No se recomienda benchmarking de carga sobre una base Neon compartida.

## Seguridad

- `evaluar_metricas_sql_v1.py`: solo GPU inferencia, NO PostgreSQL, NO ERP, NO test congelado. Reporte nuevo con métricas e identificadores, sin almacenar SQL ni prompts.
- `evaluar_ex_v19_sololectura.py`: carga el script existente y aprobado `scripts/evaluar_ex_saldo_oct2026.py`, que abre transacciones `READ ONLY` con límite por sentencia 5s sobre `DATABASE_URL_READONLY`. Solo evalúa cuatro cuentas de octubre. Si falta el parche de seguridad/compatibilidad `exp.And`, se detiene. No escribe DB.
- No utiliza `test_xiyansql.jsonl`, no sobrescribe resultados existentes. Respeta datos confidenciales.

## Orden de ejecución

Desde `~/proyectos/modeloQLoRA`:

```bash
./venvQLoRA/bin/python scripts/evaluar_metricas_sql_v1.py --mode check
./venvQLoRA/bin/python scripts/evaluar_metricas_sql_v1.py --mode run
```

Se cargará cada adaptador y se generarán 7 SQL por modelo. Se guardará `outputs/metrics/xiyansql_metricas_offline_v1_v17_v183_v19.json`.

Para comparar EX de v1.9 con el estudio de octubre ya realizado:

```bash
./venvQLoRA/bin/python scripts/evaluar_ex_v19_sololectura.py --mode check
./venvQLoRA/bin/python scripts/evaluar_ex_v19_sololectura.py --mode run
```

El segundo `run` consulta solo PostgreSQL en modo lectura. Si la base de octubre cambió, los resultados pueden corresponder a cuentas distintas; reportar esa limitación.

Finalmente:

```bash
./venvQLoRA/bin/python scripts/resumen_metricas_v19.py
```

## Límites de interpretación

No usar los siete casos históricos para una selección ilimitada de hiperparámetros; se produciría sobreajuste de evaluación. Se deben crear casos Gold nuevos con división por familia de origen antes de afirmar una mejora general. Los 60 ejemplos estructurales del entrenamiento v1.9 aún requieren certificación semántica. El informe combinado conserva `N/D` para TS y VES mientras no existan pruebas justificables.
