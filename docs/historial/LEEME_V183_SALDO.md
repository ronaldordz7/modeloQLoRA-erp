# XiYanSQL — v1.8.3, corrección focalizada en saldo_cuenta

## Qué cambia

Se parte de los **400 registros de entrenamiento v1.7** (la mejor referencia histórica), manteniéndolos idénticos. Se agregan **24 ejemplos contractuales** que componen exactamente las operaciones que el ERP exige para `saldo_cuenta`: filtro por código, rango `[start, end_exclusive)`, INNER JOIN de tres tablas, agregados SUM(debit)/SUM(credit) y GROUP BY de la cuenta y tipo. **424 registros**, 24 nuevos, pero **una sola estructura SQL nueva**; no confundir con 24 familias independientes ni con ejemplos contables de producción verificados.

No se incorporan las **60 variantes estructurales no certificadas** de v1.8.1. El ZIP no modifica modelos previos ni el test congelado.

## Contrato real

- `ai-service/src/ai_service/sqlgen/plan_to_request.py`: JSON canónico de 12 claves, `account_code` y `journal_entry_date`.
- `ai-service/src/ai_service/sqlgen/result_adapter.py`: SQL debe partir de `journal_entry_detail`, unir tablas internamente, agrupar por cuenta y devolver 4 columnas (`account_code`, `account_type`, `total_debit`, `total_credit`). Prohíbe CTE, subconsultas y COALESCE en la ruta de saldo.
- `ai-service/src/ai_service/sqlgen/generator.py`: oculta `journal_entry.status` al modelo y añade el filtro P-4 determinísticamente a la consulta generada. **NO incluir `je.status` en los objetivos de entrenamiento**, ya que no forma parte del M-Schema presentado.
- `ai-service/src/ai_service/finance/engine.py` y `result_adapter.py`: saldo firmado calculado posteriormente, según tipo de cuenta, no por SQL.

Hay una descripción antigua en `plan_to_request.py` que dice que P-4 sigue pendiente; **no coincide con la implementación actual** de `generator.py`. No alteramos código del ERP. El M-Schema utilizado aquí se reconstruyó con `TRAINED_COLUMNS`, `mschema.py` y ejemplos históricos; **no se ha confirmado su identidad byte a byte** con el prompt real del entorno desplegado, porque en el ZIP no están la allowlist ni el archivo de metadata.

## Cuidado con el alcance

El ERP también tiene rutas `familia` y `libre`: quitar todas las ventas o compras afectaría funcionalidad. Se conserva el conjunto multidominio de v1.7, mientras se refuerza `saldo_cuenta`.

Las cuentas numéricas distintas de `1011` son parámetros sintéticos: no se afirma que existan realmente. Las 24 muestras siguen una única plantilla variando códigos y fechas. Su propósito es reducir un hueco de combinación fuera de distribución; no prometen mejorar por sí solas EM, EX ni F1.

## Verificar localmente

Desde `/home/ronaldo/proyectos/modeloQLoRA`:

```
./venvQLoRA/bin/python scripts/verificar_v183.py
```

El verificador usa SQLGlot y una base SQLite **artificial en memoria** para comprobar semántica estructural, distinción entre saldos 0 y sin movimientos y un escenario **simulado** con P-4. Esto NO es Execution Accuracy en PostgreSQL ni prueba de equivalencia de las políticas del servicio real. No hay credenciales ni bases de datos reales.

## Antes de entrenar

1. Ejecutar la verificación offline (sin GPU) y, si es factible, los tests del ERP para la política de asientos registrados.
2. Hacer una evaluación de inferencia **sin entrenamiento** de `saldo_cuenta` con un conjunto nuevo apartado del entrenamiento y con el mismo prompt que genera el ERP. Con siete casos históricos no se puede demostrar mejora de producción.
3. La configuración `configs/qlora_v183_saldo_contract.yaml` es CANDIDATA: no ejecutar `--mode full` hasta comprobar el comportamiento de un ejemplo real y planear cómo se medirá después.

## Documentación de auditoría

`audits/v1.8.3_saldo_contract/manifest.json` y `trazabilidad_24.csv`. No se modifica v1.7, v1.7.1, v1.8.1, v1.8.2 ni las pruebas congeladas.
