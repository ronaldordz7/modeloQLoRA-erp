# XiYanSQL — resumen de métricas para OE2 (exploratorio, NO certificado)

Modelo base XiYanSQL-QwenCoder-7B frente a sus ajustes QLoRA, sin post-proceso. Dos conjuntos exploratorios independientes entre sí: DEV (20 consultas) y evaluación adicional (30).

| | Base | v1.7 | v2.0x | **v2.1** |
|---|---|---|---|---|
| EX, adicional (30) | 14/30 (46.7 %) | 11/30 (36.7 %) | 16/30 (53.3 %) | 20/30 (66.7 %) |
| EX, DEV (20) | 3/20 (15.0 %) | 7/20 (35.0 %) | 8/20 (40.0 %) | 10/20 (50.0 %) |
| Recall/Sensibilidad, adicional | 51.3 % | 63.4 % | 72.3 % | 81.2 % |
| Recall/Sensibilidad, DEV | 50.2 % | 74.9 % | 92.1 % | 89.4 % |
| F1 normalizado, adicional | 49.6 % | 58.4 % | 68.6 % | 80.2 % |
| EM estructural, adicional | 0/30 (0.0 %) | 2/30 (6.7 %) | 3/30 (10.0 %) | 5/30 (16.7 %) |

**Cumplimiento OE2 (QLoRA v2.1):**

| Métrica | Meta | DEV (20) | Adicional (30) |
|---|---|---|---|
| EM | ≥ 75.0 % | 5.0 % — No cumple | 16.7 % — No cumple |
| EX | ≥ 60.0 % | 50.0 % — No cumple | 66.7 % — Cumple (solo estimación puntual; IC95 incluye valores bajo la meta) |
| VES | ≥ 60.0 % | No medido | No medido |
| TS | ≥ 73.0 % | No medido | No medido |

**Aprendizaje por fine-tuning (v2.1 frente a base):** ΔEX = 20.0 % en la evaluación adicional (IC95 [3.3; 36.7], McNemar p = 0.070) y 35.0 % en DEV (IC95 [10.0; 60.0], p = 0.039).

**Recall / Sensibilidad:** proporción de los componentes de la consulta correcta (tablas, uniones, filtros, agrupaciones, orden) que el modelo reproduce: TP / (TP + FN), con componentes comparados por cláusula tras normalizar alias.

**Limitaciones:** 20 y 30 consultas, redactadas por el autor del proyecto sin revisión humana independiente; una semilla; EM local más estricta que la de Spider; TS y VES no medidos (requieren test suites destiladas y bases de volumen realista). Ningún resultado está certificado.