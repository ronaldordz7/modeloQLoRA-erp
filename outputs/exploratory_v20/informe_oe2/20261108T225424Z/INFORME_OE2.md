# Informe de métricas XiYanSQL — objetivo OE2 (EXPLORATORIO, NO CERTIFICADO) — 2026-11-08

> **Estado.** Todas las cifras proceden de dos conjuntos exploratorios (DEV de 20 casos y evaluación adicional de 30 casos) **sin revisión humana independiente** ni certificación. No son un benchmark certificado y no se deben combinar entre sí. La evaluación principal es **sin post-proceso**.

## 1. Condiciones

- Modelos: XiYanSQL-QwenCoder-7B-2504 base y adaptadores QLoRA v1.7, v2.0x y v2.1 (r=8, q/v).
- Generación idéntica para los cuatro: {"do_sample": false, "num_beams": 1, "max_new_tokens": 384, "repetition_penalty": 1.0}; extracción `extract_sql_v1`; mismos prompts (plantilla de entrenamiento con M-Schema y evidence).
- Evaluador `evaluate_dev_v2.py` en PostgreSQL local aislado (READ ONLY, esquema temporal).
- Escenarios por caso: DEV {1: 19, 2: 1}; adicional {1: 25, 2: 5} (nº de escenarios → nº de casos).
- Dificultad: derivada del SQL Gold con los criterios pre-registrados del paquete independiente v2 (BASICA: sin agregación, ≤2 tablas; INTERMEDIA: agregación/GROUP BY sin CTE/EXISTS/jerarquía; AVANZADA: CTE, EXISTS, jerarquía o ≥3 tablas). No la asignó una persona.

## 2. Tabla de cumplimiento OE2

| Conjunto | Modelo | Métrica | Valor | Meta | Estado | Consultas | IC95 |
|---|---|---|---|---|---|---|---|
| DEV20 | Base | EM | 0.0 % | 75.0 % | No cumple | 20 | [0.0; 16.1] |
| DEV20 | Base | EX | 15.0 % | 60.0 % | No cumple | 20 | [5.2; 36.0] |
| DEV20 | Base | VES | NO DISPONIBLE | 60.0 % | No medido (NO DISPONIBLE) | – | – |
| DEV20 | Base | TS | NO DISPONIBLE | 73.0 % | No medido (NO DISPONIBLE) | – | – |
| DEV20 | QLoRA v1.7 | EM | 0.0 % | 75.0 % | No cumple | 20 | [0.0; 16.1] |
| DEV20 | QLoRA v1.7 | EX | 35.0 % | 60.0 % | No cumple | 20 | [18.1; 56.7] |
| DEV20 | QLoRA v1.7 | VES | NO DISPONIBLE | 60.0 % | No medido (NO DISPONIBLE) | – | – |
| DEV20 | QLoRA v1.7 | TS | NO DISPONIBLE | 73.0 % | No medido (NO DISPONIBLE) | – | – |
| DEV20 | QLoRA v2.0x | EM | 5.0 % | 75.0 % | No cumple | 20 | [0.9; 23.6] |
| DEV20 | QLoRA v2.0x | EX | 40.0 % | 60.0 % | No cumple | 20 | [21.9; 61.3] |
| DEV20 | QLoRA v2.0x | VES | NO DISPONIBLE | 60.0 % | No medido (NO DISPONIBLE) | – | – |
| DEV20 | QLoRA v2.0x | TS | NO DISPONIBLE | 73.0 % | No medido (NO DISPONIBLE) | – | – |
| DEV20 | QLoRA v2.1 | EM | 5.0 % | 75.0 % | No cumple | 20 | [0.9; 23.6] |
| DEV20 | QLoRA v2.1 | EX | 50.0 % | 60.0 % | No cumple | 20 | [29.9; 70.1] |
| DEV20 | QLoRA v2.1 | VES | NO DISPONIBLE | 60.0 % | No medido (NO DISPONIBLE) | – | – |
| DEV20 | QLoRA v2.1 | TS | NO DISPONIBLE | 73.0 % | No medido (NO DISPONIBLE) | – | – |
| EVAL30 | Base | EM | 0.0 % | 75.0 % | No cumple | 30 | [0.0; 11.4] |
| EVAL30 | Base | EX | 46.7 % | 60.0 % | No cumple | 30 | [30.2; 63.9] |
| EVAL30 | Base | VES | NO DISPONIBLE | 60.0 % | No medido (NO DISPONIBLE) | – | – |
| EVAL30 | Base | TS | NO DISPONIBLE | 73.0 % | No medido (NO DISPONIBLE) | – | – |
| EVAL30 | QLoRA v1.7 | EM | 6.7 % | 75.0 % | No cumple | 30 | [1.8; 21.3] |
| EVAL30 | QLoRA v1.7 | EX | 36.7 % | 60.0 % | No cumple | 30 | [21.9; 54.5] |
| EVAL30 | QLoRA v1.7 | VES | NO DISPONIBLE | 60.0 % | No medido (NO DISPONIBLE) | – | – |
| EVAL30 | QLoRA v1.7 | TS | NO DISPONIBLE | 73.0 % | No medido (NO DISPONIBLE) | – | – |
| EVAL30 | QLoRA v2.0x | EM | 10.0 % | 75.0 % | No cumple | 30 | [3.5; 25.6] |
| EVAL30 | QLoRA v2.0x | EX | 53.3 % | 60.0 % | No cumple | 30 | [36.1; 69.8] |
| EVAL30 | QLoRA v2.0x | VES | NO DISPONIBLE | 60.0 % | No medido (NO DISPONIBLE) | – | – |
| EVAL30 | QLoRA v2.0x | TS | NO DISPONIBLE | 73.0 % | No medido (NO DISPONIBLE) | – | – |
| EVAL30 | QLoRA v2.1 | EM | 16.7 % | 75.0 % | No cumple | 30 | [7.3; 33.6] |
| EVAL30 | QLoRA v2.1 | EX | 66.7 % | 60.0 % | Cumple (solo estimación puntual; IC95 incluye valores bajo la meta) | 30 | [48.8; 80.8] |
| EVAL30 | QLoRA v2.1 | VES | NO DISPONIBLE | 60.0 % | No medido (NO DISPONIBLE) | – | – |
| EVAL30 | QLoRA v2.1 | TS | NO DISPONIBLE | 73.0 % | No medido (NO DISPONIBLE) | – | – |

**Definiciones y método:**

- **EM** — Exact Match estructural LOCAL: igualdad del AST de SQLGlot re-renderizado (postgres, identificadores normalizados). No es la Exact Set Match oficial de Spider. Unidad: consulta.
- **EX** — Execution Accuracy: Gold y predicción en PostgreSQL local aislado sobre TODOS los escenarios del caso; acierto si coinciden nº de columnas, clase de tipo y valores (multiconjunto, o secuencia si se pide orden) en todos y la predicción no da error. Unidad: consulta (solo casos discriminantes).
- **VES** — Valid Efficiency Score (BIRD, Li et al. 2023): (1/N)·Σ 1(Vₙ=V̂ₙ)·√(E(Yₙ)/E(Ŷₙ)), E = tiempo de ejecución medido 100 veces por consulta, descartando atípicos (media ± 3σ). No medido.
- **TS** — Test Suite Accuracy (Zhong, Yu y Klein, EMNLP 2020): acierto solo si la predicción coincide con el Gold en TODAS las bases de una test suite destilada (bases aleatorias que distinguen al Gold de consultas vecinas). No medido.

## 3. DEV exploratorio (20 casos): todas las métricas

| Métrica | Base | QLoRA v1.7 | QLoRA v2.0x | QLoRA v2.1 |
|---|---|---|---|---|
| EX (IC95 Wilson) | 3/20 = 15.0 % [5.2; 36.0] | 7/20 = 35.0 % [18.1; 56.7] | 8/20 = 40.0 % [21.9; 61.3] | 10/20 = 50.0 % [29.9; 70.1] |
| EX_contrato | 2/20 = 10.0 % | 2/20 = 10.0 % | 5/20 = 25.0 % | 5/20 = 25.0 % |
| EM estructural local | 0/20 = 0.0 % | 0/20 = 0.0 % | 1/20 = 5.0 % | 1/20 = 5.0 % |
| EM texto normalizado | 0/20 | 0/20 | 1/20 | 1/20 |
| Precision micro (normalizado) | 62.0 % | 70.0 % | 86.4 % | 87.9 % |
| **Recall / Sensibilidad micro (normalizado)** | **50.2 %** | **74.9 %** | **92.1 %** | **89.4 %** |
| F1 micro (normalizado) | 55.5 % | 72.3 % | 89.1 % | 88.6 % |
| Precision / Recall / F1 macro (normalizado) | 61.5 % / 50.6 % / 55.2 % | 69.0 % / 73.1 % / 70.8 % | 84.5 % / 90.0 % / 86.9 % | 86.0 % / 87.8 % / 86.7 % |
| Precision micro (estricto) | 42.4 % | 65.4 % | 75.6 % | 80.1 % |
| **Recall / Sensibilidad micro (estricto)** | **34.4 %** | **70.0 %** | **80.6 %** | **81.5 %** |
| F1 micro (estricto) | 38.0 % | 67.7 % | 78.0 % | 80.8 % |
| Precision / Recall / F1 macro (estricto) | 41.6 % / 33.6 % / 37.0 % | 63.7 % / 67.3 % / 65.3 % | 72.5 % / 77.5 % / 74.7 % | 77.3 % / 78.7 % / 77.8 % |
| TP / FP / FN (normalizado, total) | 114 / 70 / 113 | 170 / 73 / 57 | 209 / 33 / 18 | 203 / 28 / 24 |
| SQL válido (SQLGlot) | 20/20 | 20/20 | 20/20 | 20/20 |
| Consultas ejecutables | 19/20 | 17/20 | 17/20 | 19/20 |
| Errores sintácticos / semánticos | 1 / 0 | 1 / 2 | 1 / 2 | 0 / 1 |
| Longitud media del SQL (caracteres) | 329 | 410 | 373 | 383 |

### Por grupo (DEV exploratorio (20 casos)) — EX, EX_contrato y F1 normalizado

| Grupo | n | Base | QLoRA v1.7 | QLoRA v2.0x | QLoRA v2.1 |
|---|---|---|---|---|---|
| dificultad:BASICA | 2 | 0 (0) · 86.7 % | 2 (0) · 90.9 % | 1 (0) · 91.4 % | 2 (1) · 97.0 % |
| dificultad:INTERMEDIA | 12 | 3 (2) · 59.5 % | 5 (2) · 83.3 % | 7 (5) · 91.0 % | 7 (4) · 94.1 % |
| dificultad:AVANZADA | 6 | 0 (0) · 40.3 % | 0 (0) · 45.8 % | 0 (0) · 84.7 % | 1 (0) · 75.4 % |

### Comparación pareada de EX (DEV exploratorio (20 casos))

| Comparación | Grupo | ΔEX | IC95 bootstrap | Solo B acierta | Solo A acierta | McNemar p exacto |
|---|---|---|---|---|---|---|
| QLoRA v1.7 vs Base | TOTAL | 20.0 % | [5.0; 40.0] | 4 | 0 | 0.1250 |
| QLoRA v1.7 vs Base | dificultad:BASICA | 100.0 % | [100.0; 100.0] | 2 | 0 | 0.5000 |
| QLoRA v1.7 vs Base | dificultad:INTERMEDIA | 16.7 % | [0.0; 41.7] | 2 | 0 | 0.5000 |
| QLoRA v1.7 vs Base | dificultad:AVANZADA | 0.0 % | [0.0; 0.0] | 0 | 0 | 1.0000 |
| QLoRA v2.0x vs Base | TOTAL | 25.0 % | [5.0; 50.0] | 6 | 1 | 0.1250 |
| QLoRA v2.0x vs Base | dificultad:BASICA | 50.0 % | [0.0; 100.0] | 1 | 0 | 1.0000 |
| QLoRA v2.0x vs Base | dificultad:INTERMEDIA | 33.3 % | [0.0; 66.7] | 5 | 1 | 0.2188 |
| QLoRA v2.0x vs Base | dificultad:AVANZADA | 0.0 % | [0.0; 0.0] | 0 | 0 | 1.0000 |
| QLoRA v2.1 vs Base | TOTAL | 35.0 % | [10.0; 60.0] | 8 | 1 | 0.0391 |
| QLoRA v2.1 vs Base | dificultad:BASICA | 100.0 % | [100.0; 100.0] | 2 | 0 | 0.5000 |
| QLoRA v2.1 vs Base | dificultad:INTERMEDIA | 33.3 % | [0.0; 66.7] | 5 | 1 | 0.2188 |
| QLoRA v2.1 vs Base | dificultad:AVANZADA | 16.7 % | [0.0; 50.0] | 1 | 0 | 1.0000 |
| QLoRA v2.0x vs QLoRA v1.7 | TOTAL | 5.0 % | [-15.0; 25.0] | 3 | 2 | 1.0000 |
| QLoRA v2.0x vs QLoRA v1.7 | dificultad:BASICA | -50.0 % | [-100.0; 0.0] | 0 | 1 | 1.0000 |
| QLoRA v2.0x vs QLoRA v1.7 | dificultad:INTERMEDIA | 16.7 % | [-16.7; 50.0] | 3 | 1 | 0.6250 |
| QLoRA v2.0x vs QLoRA v1.7 | dificultad:AVANZADA | 0.0 % | [0.0; 0.0] | 0 | 0 | 1.0000 |
| QLoRA v2.1 vs QLoRA v1.7 | TOTAL | 15.0 % | [-5.0; 35.0] | 4 | 1 | 0.3750 |
| QLoRA v2.1 vs QLoRA v1.7 | dificultad:BASICA | 0.0 % | [0.0; 0.0] | 0 | 0 | 1.0000 |
| QLoRA v2.1 vs QLoRA v1.7 | dificultad:INTERMEDIA | 16.7 % | [-16.7; 50.0] | 3 | 1 | 0.6250 |
| QLoRA v2.1 vs QLoRA v1.7 | dificultad:AVANZADA | 16.7 % | [0.0; 50.0] | 1 | 0 | 1.0000 |
| QLoRA v2.1 vs QLoRA v2.0x | TOTAL | 10.0 % | [0.0; 25.0] | 2 | 0 | 0.5000 |
| QLoRA v2.1 vs QLoRA v2.0x | dificultad:BASICA | 50.0 % | [0.0; 100.0] | 1 | 0 | 1.0000 |
| QLoRA v2.1 vs QLoRA v2.0x | dificultad:INTERMEDIA | 0.0 % | [0.0; 0.0] | 0 | 0 | 1.0000 |
| QLoRA v2.1 vs QLoRA v2.0x | dificultad:AVANZADA | 16.7 % | [0.0; 50.0] | 1 | 0 | 1.0000 |

Seis comparaciones por conjunto: con corrección de Bonferroni, α = 0,05/6 ≈ 0,0083.

### Precision, Recall y F1 por componente SQL — modo normalizado (DEV exploratorio (20 casos))

| Componente | Base P / R / F1 (TP·FP·FN) | QLoRA v1.7 P / R / F1 (TP·FP·FN) | QLoRA v2.0x P / R / F1 (TP·FP·FN) | QLoRA v2.1 P / R / F1 (TP·FP·FN) |
|---|---|---|---|---|
| SELECT | 83.9 % / 57.1 % / 68.0 % (52·10·39) | 74.5 % / 76.9 % / 75.7 % (70·24·21) | 92.5 % / 94.5 % / 93.5 % (86·7·5) | 88.8 % / 86.8 % / 87.8 % (79·10·12) |
| FROM | 70.0 % / 70.0 % / 70.0 % (14·6·6) | 85.0 % / 85.0 % / 85.0 % (17·3·3) | 95.0 % / 95.0 % / 95.0 % (19·1·1) | 90.0 % / 90.0 % / 90.0 % (18·2·2) |
| JOIN | 48.0 % / 52.2 % / 50.0 % (12·13·11) | 68.2 % / 65.2 % / 66.7 % (15·7·8) | 86.4 % / 82.6 % / 84.4 % (19·3·4) | 95.2 % / 87.0 % / 90.9 % (20·1·3) |
| WHERE | 25.6 % / 25.0 % / 25.3 % (10·29·30) | 97.1 % / 85.0 % / 90.7 % (34·1·6) | 100.0 % / 97.5 % / 98.7 % (39·0·1) | 100.0 % / 97.5 % / 98.7 % (39·0·1) |
| GROUP BY | 82.6 % / 50.0 % / 62.3 % (19·4·19) | 75.8 % / 65.8 % / 70.4 % (25·8·13) | 97.3 % / 94.7 % / 96.0 % (36·1·2) | 94.6 % / 92.1 % / 93.3 % (35·2·3) |
| HAVING | 100.0 % / 100.0 % / 100.0 % (2·0·0) | 100.0 % / 100.0 % / 100.0 % (2·0·0) | 100.0 % / 100.0 % / 100.0 % (2·0·0) | 100.0 % / 100.0 % / 100.0 % (2·0·0) |
| ORDER BY | 55.6 % / 55.6 % / 55.6 % (5·4·4) | 22.6 % / 77.8 % / 35.0 % (7·24·2) | 24.0 % / 66.7 % / 35.3 % (6·19·3) | 44.4 % / 88.9 % / 59.3 % (8·10·1) |
| CTE | 0.0 % / 0.0 % / 0.0 % (0·4·4) | 0.0 % / 0.0 % / 0.0 % (0·6·4) | 50.0 % / 50.0 % / 50.0 % (2·2·2) | 40.0 % / 50.0 % / 44.4 % (2·3·2) |
| TOTAL | 62.0 % / 50.2 % / 55.5 % (114·70·113) | 70.0 % / 74.9 % / 72.3 % (170·73·57) | 86.4 % / 92.1 % / 89.1 % (209·33·18) | 87.9 % / 89.4 % / 88.6 % (203·28·24) |

## 3. Evaluación adicional (30 casos): todas las métricas

| Métrica | Base | QLoRA v1.7 | QLoRA v2.0x | QLoRA v2.1 |
|---|---|---|---|---|
| EX (IC95 Wilson) | 14/30 = 46.7 % [30.2; 63.9] | 11/30 = 36.7 % [21.9; 54.5] | 16/30 = 53.3 % [36.1; 69.8] | 20/30 = 66.7 % [48.8; 80.8] |
| EX_contrato | 12/30 = 40.0 % | 11/30 = 36.7 % | 16/30 = 53.3 % | 20/30 = 66.7 % |
| EM estructural local | 0/30 = 0.0 % | 2/30 = 6.7 % | 3/30 = 10.0 % | 5/30 = 16.7 % |
| EM texto normalizado | 0/30 | 0/30 | 1/30 | 3/30 |
| Precision micro (normalizado) | 48.1 % | 54.1 % | 65.2 % | 79.2 % |
| **Recall / Sensibilidad micro (normalizado)** | **51.3 %** | **63.4 %** | **72.3 %** | **81.2 %** |
| F1 micro (normalizado) | 49.6 % | 58.4 % | 68.6 % | 80.2 % |
| Precision / Recall / F1 macro (normalizado) | 44.3 % / 46.1 % / 45.1 % | 53.0 % / 59.3 % / 55.8 % | 62.4 % / 66.2 % / 63.0 % | 78.7 % / 79.3 % / 78.9 % |
| Precision micro (estricto) | 23.9 % | 37.8 % | 38.2 % | 40.4 % |
| **Recall / Sensibilidad micro (estricto)** | **25.5 %** | **44.3 %** | **42.4 %** | **41.4 %** |
| F1 micro (estricto) | 24.7 % | 40.8 % | 40.2 % | 40.9 % |
| Precision / Recall / F1 macro (estricto) | 21.9 % / 23.1 % / 22.4 % | 37.0 % / 42.2 % / 39.4 % | 38.3 % / 41.0 % / 38.8 % | 39.2 % / 40.3 % / 39.7 % |
| TP / FP / FN (normalizado, total) | 161 / 174 / 153 | 199 / 169 / 115 | 227 / 121 / 87 | 255 / 67 / 59 |
| SQL válido (SQLGlot) | 30/30 | 30/30 | 29/30 | 30/30 |
| Consultas ejecutables | 30/30 | 29/30 | 28/30 | 28/30 |
| Errores sintácticos / semánticos | 0 / 0 | 0 / 1 | 1 / 1 | 0 / 2 |
| Longitud media del SQL (caracteres) | 359 | 468 | 404 | 427 |

### Por grupo (Evaluación adicional (30 casos)) — EX, EX_contrato y F1 normalizado

| Grupo | n | Base | QLoRA v1.7 | QLoRA v2.0x | QLoRA v2.1 |
|---|---|---|---|---|---|
| dificultad:INTERMEDIA | 9 | 8 (7) · 55.8 % | 7 (7) · 83.4 % | 9 (9) · 84.6 % | 9 (9) · 93.7 % |
| dificultad:AVANZADA | 21 | 6 (5) · 47.1 % | 4 (4) · 48.0 % | 7 (7) · 61.6 % | 11 (11) · 74.4 % |
| familia:CTE_DOS_RUTAS | 5 | 1 (1) · 32.1 % | 0 (0) · 25.4 % | 0 (0) · 21.1 % | 0 (0) · 22.6 % |
| familia:CTE_ESCALAR_COALESCE | 5 | 0 (0) · 0.0 % | 0 (0) · 0.0 % | 0 (0) · 0.0 % | 3 (3) · 70.8 % |
| familia:EXISTS_METRICA | 5 | 2 (2) · 52.3 % | 2 (2) · 87.5 % | 4 (4) · 96.3 % | 5 (5) · 100.0 % |
| familia:JERARQUIA_PADRE | 5 | 2 (2) · 71.8 % | 1 (1) · 54.7 % | 2 (2) · 90.4 % | 2 (2) · 95.3 % |
| familia:PROYECCION_ORDENADA | 5 | 5 (4) · 71.6 % | 5 (5) · 89.7 % | 5 (5) · 87.8 % | 5 (5) · 97.0 % |
| familia:TEMPORAL_DERIVADA | 5 | 4 (3) · 43.2 % | 3 (3) · 77.3 % | 5 (5) · 81.8 % | 5 (5) · 90.9 % |

### Comparación pareada de EX (Evaluación adicional (30 casos))

| Comparación | Grupo | ΔEX | IC95 bootstrap | Solo B acierta | Solo A acierta | McNemar p exacto |
|---|---|---|---|---|---|---|
| QLoRA v1.7 vs Base | TOTAL | -10.0 % | [-23.3; 0.0] | 0 | 3 | 0.2500 |
| QLoRA v1.7 vs Base | dificultad:INTERMEDIA | -11.1 % | [-33.3; 0.0] | 0 | 1 | 1.0000 |
| QLoRA v1.7 vs Base | dificultad:AVANZADA | -9.5 % | [-23.8; 0.0] | 0 | 2 | 0.5000 |
| QLoRA v2.0x vs Base | TOTAL | 6.7 % | [-6.7; 20.0] | 3 | 1 | 0.6250 |
| QLoRA v2.0x vs Base | dificultad:INTERMEDIA | 11.1 % | [0.0; 33.3] | 1 | 0 | 1.0000 |
| QLoRA v2.0x vs Base | dificultad:AVANZADA | 4.8 % | [-9.5; 19.0] | 2 | 1 | 1.0000 |
| QLoRA v2.1 vs Base | TOTAL | 20.0 % | [3.3; 36.7] | 7 | 1 | 0.0703 |
| QLoRA v2.1 vs Base | dificultad:INTERMEDIA | 11.1 % | [0.0; 33.3] | 1 | 0 | 1.0000 |
| QLoRA v2.1 vs Base | dificultad:AVANZADA | 23.8 % | [0.0; 47.6] | 6 | 1 | 0.1250 |
| QLoRA v2.0x vs QLoRA v1.7 | TOTAL | 16.7 % | [3.3; 30.0] | 5 | 0 | 0.0625 |
| QLoRA v2.0x vs QLoRA v1.7 | dificultad:INTERMEDIA | 22.2 % | [0.0; 55.6] | 2 | 0 | 0.5000 |
| QLoRA v2.0x vs QLoRA v1.7 | dificultad:AVANZADA | 14.3 % | [0.0; 28.6] | 3 | 0 | 0.2500 |
| QLoRA v2.1 vs QLoRA v1.7 | TOTAL | 30.0 % | [13.3; 46.7] | 9 | 0 | 0.0039 |
| QLoRA v2.1 vs QLoRA v1.7 | dificultad:INTERMEDIA | 22.2 % | [0.0; 55.6] | 2 | 0 | 0.5000 |
| QLoRA v2.1 vs QLoRA v1.7 | dificultad:AVANZADA | 33.3 % | [14.3; 52.4] | 7 | 0 | 0.0156 |
| QLoRA v2.1 vs QLoRA v2.0x | TOTAL | 13.3 % | [3.3; 26.7] | 4 | 0 | 0.1250 |
| QLoRA v2.1 vs QLoRA v2.0x | dificultad:INTERMEDIA | 0.0 % | [0.0; 0.0] | 0 | 0 | 1.0000 |
| QLoRA v2.1 vs QLoRA v2.0x | dificultad:AVANZADA | 19.0 % | [4.8; 38.1] | 4 | 0 | 0.1250 |

Seis comparaciones por conjunto: con corrección de Bonferroni, α = 0,05/6 ≈ 0,0083.

### Precision, Recall y F1 por componente SQL — modo normalizado (Evaluación adicional (30 casos))

| Componente | Base P / R / F1 (TP·FP·FN) | QLoRA v1.7 P / R / F1 (TP·FP·FN) | QLoRA v2.0x P / R / F1 (TP·FP·FN) | QLoRA v2.1 P / R / F1 (TP·FP·FN) |
|---|---|---|---|---|
| SELECT | 77.2 % / 77.2 % / 77.2 % (88·26·26) | 67.5 % / 71.1 % / 69.2 % (81·39·33) | 83.8 % / 81.6 % / 82.7 % (93·18·21) | 87.7 % / 87.7 % / 87.7 % (100·14·14) |
| FROM | 43.3 % / 43.3 % / 43.3 % (13·17·17) | 56.2 % / 60.0 % / 58.1 % (18·14·12) | 58.6 % / 56.7 % / 57.6 % (17·12·13) | 75.9 % / 73.3 % / 74.6 % (22·7·8) |
| JOIN | 23.6 % / 26.5 % / 25.0 % (13·42·36) | 40.0 % / 44.9 % / 42.3 % (22·33·27) | 55.1 % / 55.1 % / 55.1 % (27·22·22) | 71.7 % / 67.3 % / 69.5 % (33·13·16) |
| WHERE | 4.4 % / 5.9 % / 5.0 % (3·65·48) | 60.3 % / 74.5 % / 66.7 % (38·25·13) | 68.8 % / 86.3 % / 76.5 % (44·20·7) | 78.9 % / 88.2 % / 83.3 % (45·12·6) |
| GROUP BY | 72.4 % / 93.3 % / 81.6 % (42·16·3) | 73.1 % / 84.4 % / 78.4 % (38·14·7) | 75.9 % / 97.8 % / 85.4 % (44·14·1) | 75.9 % / 97.8 % / 85.4 % (44·14·1) |
| HAVING | – / – / – (0·0·0) | – / – / – (0·0·0) | – / – / – (0·0·0) | – / – / – (0·0·0) |
| ORDER BY | 20.0 % / 50.0 % / 28.6 % (2·8·2) | 5.1 % / 50.0 % / 9.3 % (2·37·2) | 5.4 % / 50.0 % / 9.8 % (2·35·2) | 66.7 % / 100.0 % / 80.0 % (4·2·0) |
| CTE | – / 0.0 % / 0.0 % (0·0·21) | 0.0 % / 0.0 % / 0.0 % (0·7·21) | – / 0.0 % / 0.0 % (0·0·21) | 58.3 % / 33.3 % / 42.4 % (7·5·14) |
| TOTAL | 48.1 % / 51.3 % / 49.6 % (161·174·153) | 54.1 % / 63.4 % / 58.4 % (199·169·115) | 65.2 % / 72.3 % / 68.6 % (227·121·87) | 79.2 % / 81.2 % / 80.2 % (255·67·59) |

## 4. Métricas de entrenamiento, inferencia y eficiencia disponibles

| Modelo | Ejemplos TRAIN | Pasos | Loss media | s/paso | Tiempo total (s) | VRAM pico (GiB) | Tokens máx. entrada |
|---|---|---|---|---|---|---|---|
| QLoRA v1.7 | 400 | 100 | 0.1683 | – | – | 9.48 | – |
| QLoRA v2.0x | 635 | 159 | 0.1326 | 32.3 | 5137 | 9.25 | 931 |
| QLoRA v2.1 | 784 | 196 | 0.1158 | 30.8 | 6032 | 9.29 | 946 |

- Inferencia: decodificación voraz, `max_new_tokens=384`, GPU RTX 5060 Laptop (8 GB), nf4. **Latencia y tokens/s por consulta: NO REGISTRADOS** por el generador; no se estiman a partir de marcas de tiempo de archivos.
- Tiempo de ejecución SQL en PostgreSQL: no registrado; con bases de 1–10 filas no sería una medida de eficiencia fiable.

## 5. TS y VES: por qué NO DISPONIBLE

**TS (Test Suite Accuracy).** La definición oficial (Zhong, Yu y Klein, 2020) exige, por cada consulta Gold, una *test suite destilada*: muchas bases generadas aleatoriamente (fuzzing) a partir del esquema, de las que se conservan las que distinguen al Gold de consultas vecinas, más la comparación de denotaciones en todas ellas. La implementación oficial (`taoyds/test-suite-sql-eval`) trabaja con bases SQLite y test suites publicadas para 11 conjuntos (Spider, CoSQL, SParC, ATIS…), ninguno de los cuales es `los_betos`. Nuestro EX ya compara en todos los escenarios del caso, pero son 1–2 escenarios redactados a mano, no una suite destilada, y los mutantes genéricos del evaluador no se distinguen en todos los casos; **presentarlo como TS sería confundir EX con TS**. Falta: (1) generador de bases aleatorias para el esquema PostgreSQL de los_betos, (2) consultas vecinas por Gold y destilación (conservar bases que las distinguen), (3) evaluación de denotaciones en toda la suite, idealmente adaptando el código oficial a PostgreSQL y validándolo sobre Spider.

**VES (Valid Efficiency Score).** Definición oficial (BIRD, Li et al., 2023; `evaluation_ves.py`): VES = (1/N)·Σ 1(Vₙ = V̂ₙ)·√(E(Yₙ)/E(Ŷₙ)), con E el tiempo de ejecución medido 100 veces por consulta y descarte de atípicos (media ± 3σ); las consultas incorrectas cuentan 0. Requiere bases de **tamaño realista** (BIRD usa bases de gran volumen) y un protocolo de medición estable. Nuestros escenarios tienen pocas filas, así que los tiempos reflejarían sobre todo la latencia de conexión y planificación de PostgreSQL. Falta: (1) una base sintética de los_betos con volumen realista (≥10⁵–10⁶ filas en las tablas de hechos), (2) ejecutar Gold y predicción 100 veces en el mismo entorno, con caché controlada, y (3) aplicar la fórmula oficial solo a las consultas con resultado correcto. Ni siquiera entonces es comparable con la cifra publicada de BIRD (otro motor y otras bases).

## 6. Recall / Sensibilidad aplicada al proyecto

- **Unidad de comparación:** el *componente* SQL, es decir, un fragmento del árbol sintáctico de una cláusula: cada expresión del SELECT, la tabla del FROM, cada JOIN con su condición, cada condición unida por AND en WHERE/HAVING, cada expresión de GROUP BY, cada clave de ORDER BY y cada CTE. Gold y predicción se comparan como multiconjuntos por cláusula y por consulta, y los conteos se suman en todo el conjunto (micro).
- **TP** = componentes de la predicción que también están en el Gold; **FP** = componentes predichos que no están en el Gold; **FN** = componentes del Gold que la predicción omitió.
- **Precision** = TP / (TP + FP): de lo que el modelo escribió, cuánto era correcto.
- **Recall o Sensibilidad** = TP / (TP + FN): de lo que la consulta correcta necesitaba (tablas, uniones, filtros, agrupaciones), cuánto incluyó el modelo. Un Recall bajo en JOIN o WHERE significa que el modelo **omite** uniones o filtros; un Recall alto con Precision baja indica que añade componentes de más.
- **F1** = 2·P·R / (P + R). **Micro** suma TP/FP/FN de todas las consultas; **macro** promedia por consulta.
- **Normalizado** ignora alias, calificación de columnas y el orden de operandos (=, <>, a>b ≡ b<a); **estricto** compara el texto del fragmento tal cual. No detecta equivalencias semánticas (BETWEEN ↔ >= AND <=, IN ↔ OR, subconsulta ↔ JOIN): esas solo las mide EX.
- No es la sensibilidad de un clasificador binario: no hay una clase negativa; mide la cobertura de la estructura correcta. La medida de acierto **por consulta** es EX.

## 7. Limitaciones

- Muestras pequeñas (20 y 30 consultas): los intervalos de confianza son amplios.
- Sin revisión humana independiente: los casos DEV y la evaluación adicional los redactó el autor del proyecto, el mismo que construyó los datos de entrenamiento v2.0x/v2.1 (separación verificada solo por firmas hash).
- Una semilla de entrenamiento por modelo y decodificación voraz; un solo esquema (los_betos).
- EM es local (AST normalizado), no la Exact Set Match oficial de Spider, y es más severa que esta; por eso el EM bajo no implica SQL incorrecto (EX lo mide).
- TS y VES no medidos. Ningún resultado está certificado.
