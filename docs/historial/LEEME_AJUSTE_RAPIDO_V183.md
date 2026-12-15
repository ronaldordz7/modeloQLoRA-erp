# XiYanSQL v1.8.3 — ajuste focalizado desde v1.7

Este paquete es **una alternativa experimental** al entrenamiento completo de v1.8.3. **No se ha ejecutado en la GPU del usuario**, por lo que la compatibilidad final solo se comprobará mediante `smoke`.

- Reutiliza el adaptador ya entrenado `outputs/adapters/xiyansql_v17_json_v10_balanced_full` y los mismos pesos base de XiYanSQL 7B.
- Conjunto de 124 muestras: 100 Gold originales de v1.7 para repaso/rehearsal y 24 ejemplos sintéticos contractuales `saldo_cuenta` de v1.8.3. Estas 24 muestras comparten una sola estructura SQL; no son 24 familias independientes.
- 1 época, LR=3e-5, grad accumulation=4, 31 pasos de optimización (vs. 106 pasos en el entrenamiento completo de 424 registros).
- Se entrena **solo LoRA** mediante `PeftModel.from_pretrained(..., is_trainable=True)`. Sin reentrenar el modelo base, sin modificar v1.7, v1.7.1, v1.8.3 ni el test.
- Evita las 60 variantes estructurales v1.8.1 no certificadas semánticamente.
- Replay de 100 Gold antiguos reduce pero **no elimina** el riesgo de olvido. Métricas con 7 validaciones y 4 sondas NO son evaluación representativa.

## Ejecución WSL

```
cd ~/proyectos/modeloQLoRA
./venvQLoRA/bin/python scripts/train_warmstart_saldo_v183.py --mode check
./venvQLoRA/bin/python scripts/train_warmstart_saldo_v183.py --mode smoke
./venvQLoRA/bin/python scripts/train_warmstart_saldo_v183.py --mode full
./venvQLoRA/bin/python scripts/sonda_saldo_warmstart_v183.py --mode run
```

El modo smoke usa explícitamente 4 Gold antiguos y 4 casos nuevos. Guarda un adaptador separado `_smoke`; no reanuda desde él. El modo full parte directamente del adaptador v1.7.

Comparar la sonda posterior con la línea base v1.7: 0/4 coincidencias por componentes, F1=0.6471; ambas sondas usan exactamente los mismos 4 casos sintéticos del año 2028, con entradas no idénticas a las de entrenamiento, pero pertenecen a la misma familia.

**No comparar scores locales con EM oficial de Spider ni afirmar EX, TS, VES.** Nunca entrenar con los casos 2028 de sonda o con los 7 de validación.
