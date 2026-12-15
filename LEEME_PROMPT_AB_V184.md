# XiYanSQL — prueba A/B de prompt, preparación v1.8.4

Objetivo: comprobar en 4 preguntas sintéticas de saldo_cuenta si una instrucción de salida estricta corrige las columnas adicionales del modelo **sin entrenar**.

Cambios en la evidencia: se conserva `account_code`, `account_type`, `total_debit`, `total_credit` exactamente en ese orden; se omiten `account_id`, `account_name`, agrupación por `aa.name` y `ORDER BY` cuando la solicitud no lo requiere.

Se utilizan las mismas cuatro sondas de 2028 ya existentes. Son variaciones de una sola familia, **no un benchmark Gold independiente**. La A/B puede sobreajustarse a estas cuatro pruebas: después de una mejora hace falta verificar con otras solicitudes.

## Archivos
- `scripts/probar_prompt_saldo_ab_v184.py`: evalúa A (evidencia original) y B (evidencia ampliada) con el mismo adaptador; no modifica ERP ni modelos.
- `scripts/parche_evidencia_saldo_v184.py`: aplicar/restaurar el cambio en el ERP SOLO si la A/B favorece B y pasan los tests. Crea copia de seguridad.
- `audits/v184_40_gold_replay_candidatos.csv`: 40 Gold originales seleccionados para futura revisión/replay. **No son 40 ejemplos correctivos nuevos**.

## Instalación
Extraer ZIP en `~/proyectos/modeloQLoRA` con modo sin sobrescritura. Ejecutar:

```bash
./venvQLoRA/bin/python scripts/probar_prompt_saldo_ab_v184.py --mode check
./venvQLoRA/bin/python scripts/probar_prompt_saldo_ab_v184.py --mode run --adapter v183
```

El modo run usa una carga de modelo, 8 inferencias y guarda un reporte nuevo en `outputs/metrics/xiyansql_v183_saldo_prompt_ab_4.json` (sin sobrescribir).

**No aplicar el parche al ERP ni entrenar v1.8.4 antes de comparar resultados.** Si B mejora, aplicar luego el parche y ejecutar el conjunto de pruebas de backend, conservando la configuración P-4. No ejecutar SQL sobre producción.

## Pendientes
Los futuros 40–60 ejemplos *correctivos nuevos* requieren revisión independiente del contrato y resultados en BD aislada. No se han generado ni afirmado como Gold.
