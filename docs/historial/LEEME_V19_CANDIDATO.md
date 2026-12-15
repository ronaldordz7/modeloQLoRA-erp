# XiYanSQL v1.9 — Candidato de entrenamiento completo (400)

## Propósito
Comparar **dataset mejorado** versus v1.7, manteniendo modelo base, configuración QLoRA, seed y 1 época idénticos para aislar el efecto del dataset. Este paquete no toca ERP, PostgreSQL ni adaptadores previos. Únicamente agrega datos de entrenamiento, YAML, trazabilidad y verificador.

## Composición: 400
- 100 Gold originales v1.7 (sin modificar)
- 216 variaciones temporales verificadas por derivación del Gold (30 CTE conservadas, elegidas completas; 186 temporal extra equilibradas por origen)
- 24 ejemplos contractuales de `saldo_cuenta` (aprendizaje de v1.8.3; una sola estructura variando fechas/códigos)
- 60 variantes estructurales derivadas de v1.8.1 (20 HAVING, 20 LIMIT 3, 20 orden inverso). Las 15 correcciones deterministas LIMIT 3 están conservadas.

### Advertencias metodológicas importantes
1. **Las 60 estructurales no son Gold certificado de negocio.** Anteriormente pasaron comprobaciones mecánicas, pero la prueba PostgreSQL fue inconclusa por ausencia de tablas `dish`/`supply` y datos originales vacíos; no deben tratarse como validadas funcionalmente. Revisar `audits/v1.9_curated_candidate/revision_60_estructurales.csv` antes de interpretar resultados académicos. Su uso en entrenamiento es EXPERIMENTAL y se recomienda validarlas manualmente antes de `--mode full`.
2. **La variedad CTE no se ha corregido**: 43 secuencias de 13 familias originales. Se requiere crear estructuras CTE nuevas verdaderamente validadas para una próxima mejora.
3. Solo se comprobó que los 7 casos históricos no se copian exactamente. El test congelado no se incluye ni se revisó.
4. El prompt compacto que funcionó para `saldo_cuenta` debe quedar en scripts de inferencia de `modeloQLoRA`, no en ERP, y evaluarse con el mismo formato en los tres adaptadores.
5. v1.8.3 warm-start (124 registros, LR=3e-5) se conserva para una **segunda corrida opcional**. No se incorporan sus pesos en el entrenamiento v1.9; sus 24 ejemplos sí se incorporan al dataset.

## Verificación (no usa GPU)
```bash
cd ~/proyectos/modeloQLoRA
./venvQLoRA/bin/python scripts/verificar_v19_curated.py
```

## Entrenamiento exploratorio (solo tras revisar los 60 casos pendientes)
```bash
./venvQLoRA/bin/python src/training/train_qlora_xiyansql.py --mode smoke --config configs/qlora_v19_curated_candidate.yaml
./venvQLoRA/bin/python src/training/train_qlora_xiyansql.py --mode full --config configs/qlora_v19_curated_candidate.yaml
```

El `smoke` guarda su propio adaptador; `full` inicia desde el modelo base, no reanuda el `smoke` ni el adaptador v1.8.3.

## Evaluación necesaria
- v1.7 (400), v1.8.3 (124 warm-start), v1.9 candidato (400) con misma generación y prompt.
- Validación histórica 7 casos solo diagnóstica; cuatro consultas de saldo en PostgreSQL ambas 4/4 (sin poder distinguir adaptadores).
- Comparar AST micro F1/por componentes, coincidencia local, EM textual/normalizado y EX real bajo un protocolo común.
- No reportar TS o VES hasta implementar sus protocolos formales; no inferir métricas académicas de loss.
- Usar benchmark independiente, con familias de origen separadas y datos autorizados.
