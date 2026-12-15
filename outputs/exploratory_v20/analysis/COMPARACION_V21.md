# Comparación base / v1.7 / v2.0x / v2.1 (EXPLORATORIA, NO_CERTIFICADA)

## DEV exploratorio (20 casos)

| Métrica | Base | v1.7 | v2.0x | v2.1 |
|---|---|---|---|---|
| EX | 3/20 (15 %) | 7/20 (35 %) | 8/20 (40 %) | 10/20 (50 %) |
| EX_contrato | 2/20 (10 %) | 2/20 (10 %) | 5/20 (25 %) | 5/20 (25 %) |
| EM estructural | 0/20 (0 %) | 0/20 (0 %) | 1/20 (5 %) | 1/20 (5 %) |
| Precision (micro, normalizado) | 62.0 % | 70.0 % | 86.4 % | 87.9 % |
| Recall (micro, normalizado) | 50.2 % | 74.9 % | 92.1 % | 89.4 % |
| F1 (micro, normalizado) | 55.5 % | 72.3 % | 89.1 % | 88.6 % |
| F1 (micro, estricto) | 38.0 % | 67.7 % | 78.0 % | 80.8 % |
| Errores de ejecución | 1 | 3 | 3 | 1 |
| Casos discriminantes | 20 | 20 | 20 | 20 |

### EX por familia (EX_contrato entre paréntesis)

| Familia | n | Base | v1.7 | v2.0x | v2.1 |
|---|---|---|---|---|---|
| FAM-ACC-ACCOUNT-ENTRIES-RANK | 1 | 0 (0) | 1 (1) | 1 (1) | 1 (1) |
| FAM-ACC-BOOK-DAILY-COUNT | 1 | 1 (1) | 1 (0) | 1 (0) | 1 (1) |
| FAM-ACC-ENTRY-ACCOUNT-DETAIL | 1 | 1 (0) | 1 (0) | 1 (0) | 1 (0) |
| FAM-ACC-PARENT-DEBIT | 1 | 0 (0) | 0 (0) | 0 (0) | 1 (0) |
| FAM-INV-ADJUSTMENT-FREQUENCY-HAVING | 1 | 0 (0) | 0 (0) | 1 (1) | 1 (1) |
| FAM-INV-COSTS-COMPARISON | 1 | 0 (0) | 1 (0) | 1 (0) | 1 (0) |
| FAM-INV-OUTOFSTOCK-LASTCOST | 1 | 0 (0) | 1 (0) | 0 (0) | 1 (1) |
| FAM-INV-PURCHASE-MOVCOST | 1 | 0 (0) | 0 (0) | 0 (0) | 0 (0) |
| FAM-PUR-PENDING-RECEPTION | 1 | 0 (0) | 0 (0) | 1 (1) | 1 (1) |
| FAM-PUR-SUPPLIER-INVCOUNT-RANK | 1 | 0 (0) | 0 (0) | 0 (0) | 0 (0) |
| FAM-PUR-SUPPLIER-INVOICED-VS-PAID | 1 | 0 (0) | 0 (0) | 0 (0) | 0 (0) |
| FAM-PUR-UNPAID-INVOICES | 1 | 0 (0) | 0 (0) | 0 (0) | 0 (0) |
| FAM-SAL-CUSTPAY-HAVING | 1 | 0 (0) | 0 (0) | 0 (0) | 0 (0) |
| FAM-SAL-ORDER-DISH-DETAIL | 1 | 0 (0) | 0 (0) | 1 (1) | 1 (0) |
| FAM-SAL-PAYDAY-COUNT | 1 | 1 (1) | 1 (1) | 0 (0) | 0 (0) |
| FAM-SAL-PAYTYPE-RANK | 1 | 0 (0) | 1 (0) | 1 (1) | 1 (0) |
| FAM-X-BOOKED-PURCHASE-INVOICES | 1 | 0 (0) | 0 (0) | 0 (0) | 0 (0) |
| FAM-X-BOOKED-SALES-INVOICES-CUSTOMER | 1 | 0 (0) | 0 (0) | 0 (0) | 0 (0) |
| FAM-X-ORDERED-VS-INVOICED | 1 | 0 (0) | 0 (0) | 0 (0) | 0 (0) |
| FAM-X-UNBOOKED-PURCHASES-BY-SUPPLIER | 1 | 0 (0) | 0 (0) | 0 (0) | 0 (0) |

### Por caso (✔ = EX; v2.0x → v2.1)

| Caso | Familia | Base | v1.7 | v2.0x | v2.1 | v2.0x→v2.1 | Estado v2.1 |
|---|---|---|---|---|---|---|---|
| BDEV2-0001 | FAM-SAL-CUSTPAY-HAVING | · | · | · | · | = | RESULTADO_DISTINTO |
| BDEV2-0002 | FAM-SAL-PAYTYPE-RANK | · | ✔ | ✔ | ✔ | = | EX_OK |
| BDEV2-0003 | FAM-SAL-PAYDAY-COUNT | ✔ | ✔ | · | · | = | SEMANTICO |
| BDEV2-0004 | FAM-SAL-ORDER-DISH-DETAIL | · | · | ✔ | ✔ | = | EX_OK |
| BDEV2-0005 | FAM-PUR-UNPAID-INVOICES | · | · | · | · | = | RESULTADO_DISTINTO |
| BDEV2-0006 | FAM-PUR-SUPPLIER-INVOICED-VS-PAID | · | · | · | · | = | RESULTADO_DISTINTO |
| BDEV2-0007 | FAM-PUR-PENDING-RECEPTION | · | · | ✔ | ✔ | = | EX_OK |
| BDEV2-0008 | FAM-PUR-SUPPLIER-INVCOUNT-RANK | · | · | · | · | = | RESULTADO_DISTINTO |
| BDEV2-0009 | FAM-INV-ADJUSTMENT-FREQUENCY-HAVING | · | · | ✔ | ✔ | = | EX_OK |
| BDEV2-0010 | FAM-INV-OUTOFSTOCK-LASTCOST | · | ✔ | · | ✔ | **mejora** | EX_OK |
| BDEV2-0011 | FAM-INV-COSTS-COMPARISON | · | ✔ | ✔ | ✔ | = | EX_OK |
| BDEV2-0012 | FAM-INV-PURCHASE-MOVCOST | · | · | · | · | = | RESULTADO_DISTINTO |
| BDEV2-0013 | FAM-ACC-PARENT-DEBIT | · | · | · | ✔ | **mejora** | EX_OK |
| BDEV2-0014 | FAM-ACC-ACCOUNT-ENTRIES-RANK | · | ✔ | ✔ | ✔ | = | EX_OK |
| BDEV2-0015 | FAM-ACC-BOOK-DAILY-COUNT | ✔ | ✔ | ✔ | ✔ | = | EX_OK |
| BDEV2-0016 | FAM-ACC-ENTRY-ACCOUNT-DETAIL | ✔ | ✔ | ✔ | ✔ | = | EX_OK |
| BDEV2-0017 | FAM-X-ORDERED-VS-INVOICED | · | · | · | · | = | RESULTADO_DISTINTO |
| BDEV2-0018 | FAM-X-UNBOOKED-PURCHASES-BY-SUPPLIER | · | · | · | · | = | RESULTADO_DISTINTO |
| BDEV2-0019 | FAM-X-BOOKED-PURCHASE-INVOICES | · | · | · | · | = | RESULTADO_DISTINTO |
| BDEV2-0020 | FAM-X-BOOKED-SALES-INVOICES-CUSTOMER | · | · | · | · | = | RESULTADO_DISTINTO |

Mejoras v2.0x→v2.1: 2 ['BDEV2-0010', 'BDEV2-0013']. Regresiones: 0 [].

Métricas: Base=`dev_v2_exploratorio_eval_dev_base_20261108T210939Z.json`, v1.7=`dev_v2_exploratorio_eval_dev_v17_20261108T210942Z.json`, v2.0x=`dev_v2_exploratorio_eval_dev_struct_20261108T210945Z.json`, v2.1=`dev_v2_exploratorio_eval_dev_v21_20261108T210948Z.json`

## Evaluación v2.1 congelada (30 casos)

| Métrica | Base | v1.7 | v2.0x | v2.1 |
|---|---|---|---|---|
| EX | 14/30 (47 %) | 11/30 (37 %) | 16/30 (53 %) | 20/30 (67 %) |
| EX_contrato | 12/30 (40 %) | 11/30 (37 %) | 16/30 (53 %) | 20/30 (67 %) |
| EM estructural | 0/30 (0 %) | 2/30 (7 %) | 3/30 (10 %) | 5/30 (17 %) |
| Precision (micro, normalizado) | 48.1 % | 54.1 % | 65.2 % | 79.2 % |
| Recall (micro, normalizado) | 51.3 % | 63.4 % | 72.3 % | 81.2 % |
| F1 (micro, normalizado) | 49.6 % | 58.4 % | 68.6 % | 80.2 % |
| F1 (micro, estricto) | 24.7 % | 40.8 % | 40.2 % | 40.9 % |
| Errores de ejecución | 0 | 1 | 2 | 2 |
| Casos discriminantes | 30 | 30 | 30 | 30 |

### EX por familia (EX_contrato entre paréntesis)

| Familia | n | Base | v1.7 | v2.0x | v2.1 |
|---|---|---|---|---|---|
| CTE_DOS_RUTAS | 5 | 1 (1) | 0 (0) | 0 (0) | 0 (0) |
| CTE_ESCALAR_COALESCE | 5 | 0 (0) | 0 (0) | 0 (0) | 3 (3) |
| EXISTS_METRICA | 5 | 2 (2) | 2 (2) | 4 (4) | 5 (5) |
| JERARQUIA_PADRE | 5 | 2 (2) | 1 (1) | 2 (2) | 2 (2) |
| PROYECCION_ORDENADA | 5 | 5 (4) | 5 (5) | 5 (5) | 5 (5) |
| TEMPORAL_DERIVADA | 5 | 4 (3) | 3 (3) | 5 (5) | 5 (5) |

### Por caso (✔ = EX; v2.0x → v2.1)

| Caso | Familia | Base | v1.7 | v2.0x | v2.1 | v2.0x→v2.1 | Estado v2.1 |
|---|---|---|---|---|---|---|---|
| EV21-CTE2-01 | CTE_DOS_RUTAS | · | · | · | · | = | RESULTADO_DISTINTO |
| EV21-CTE2-02 | CTE_DOS_RUTAS | · | · | · | · | = | RESULTADO_DISTINTO |
| EV21-CTE2-03 | CTE_DOS_RUTAS | · | · | · | · | = | RESULTADO_DISTINTO |
| EV21-CTE2-04 | CTE_DOS_RUTAS | · | · | · | · | = | RESULTADO_DISTINTO |
| EV21-CTE2-05 | CTE_DOS_RUTAS | ✔ | · | · | · | = | SEMANTICO |
| EV21-ESC-01 | CTE_ESCALAR_COALESCE | · | · | · | ✔ | **mejora** | EX_OK |
| EV21-ESC-02 | CTE_ESCALAR_COALESCE | · | · | · | ✔ | **mejora** | EX_OK |
| EV21-ESC-03 | CTE_ESCALAR_COALESCE | · | · | · | · | = | SEMANTICO |
| EV21-ESC-04 | CTE_ESCALAR_COALESCE | · | · | · | ✔ | **mejora** | EX_OK |
| EV21-ESC-05 | CTE_ESCALAR_COALESCE | · | · | · | · | = | RESULTADO_DISTINTO |
| EV21-EXI-01 | EXISTS_METRICA | · | · | ✔ | ✔ | = | EX_OK |
| EV21-EXI-02 | EXISTS_METRICA | ✔ | ✔ | ✔ | ✔ | = | EX_OK |
| EV21-EXI-03 | EXISTS_METRICA | · | · | ✔ | ✔ | = | EX_OK |
| EV21-EXI-04 | EXISTS_METRICA | ✔ | ✔ | ✔ | ✔ | = | EX_OK |
| EV21-EXI-05 | EXISTS_METRICA | · | · | · | ✔ | **mejora** | EX_OK |
| EV21-JER-01 | JERARQUIA_PADRE | · | · | · | · | = | RESULTADO_DISTINTO |
| EV21-JER-02 | JERARQUIA_PADRE | ✔ | ✔ | ✔ | ✔ | = | EX_OK |
| EV21-JER-03 | JERARQUIA_PADRE | · | · | · | · | = | RESULTADO_DISTINTO |
| EV21-JER-04 | JERARQUIA_PADRE | · | · | · | · | = | RESULTADO_DISTINTO |
| EV21-JER-05 | JERARQUIA_PADRE | ✔ | · | ✔ | ✔ | = | EX_OK |
| EV21-PRO-01 | PROYECCION_ORDENADA | ✔ | ✔ | ✔ | ✔ | = | EX_OK |
| EV21-PRO-02 | PROYECCION_ORDENADA | ✔ | ✔ | ✔ | ✔ | = | EX_OK |
| EV21-PRO-03 | PROYECCION_ORDENADA | ✔ | ✔ | ✔ | ✔ | = | EX_OK |
| EV21-PRO-04 | PROYECCION_ORDENADA | ✔ | ✔ | ✔ | ✔ | = | EX_OK |
| EV21-PRO-05 | PROYECCION_ORDENADA | ✔ | ✔ | ✔ | ✔ | = | EX_OK |
| EV21-TMP-01 | TEMPORAL_DERIVADA | ✔ | ✔ | ✔ | ✔ | = | EX_OK |
| EV21-TMP-02 | TEMPORAL_DERIVADA | ✔ | · | ✔ | ✔ | = | EX_OK |
| EV21-TMP-03 | TEMPORAL_DERIVADA | ✔ | ✔ | ✔ | ✔ | = | EX_OK |
| EV21-TMP-04 | TEMPORAL_DERIVADA | · | · | ✔ | ✔ | = | EX_OK |
| EV21-TMP-05 | TEMPORAL_DERIVADA | ✔ | ✔ | ✔ | ✔ | = | EX_OK |

Mejoras v2.0x→v2.1: 4 ['EV21-ESC-01', 'EV21-ESC-02', 'EV21-ESC-04', 'EV21-EXI-05']. Regresiones: 0 [].

Métricas: Base=`dev_v2_exploratorio_eval_eval30_base_20261108T210940Z.json`, v1.7=`dev_v2_exploratorio_eval_eval30_v17_20261108T210943Z.json`, v2.0x=`dev_v2_exploratorio_eval_eval30_struct_20261108T210946Z.json`, v2.1=`dev_v2_exploratorio_eval_eval30_v21_20261108T210949Z.json`
