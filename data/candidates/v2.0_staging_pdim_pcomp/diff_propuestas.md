### BDEV2-0001 — P-DIM alternativa B (quita document_number)

```diff
--- BDEV2-0001 Gold original
+++ BDEV2-0001 propuesta P-DIM-B
@@ -2,7 +2,6 @@
   c.id AS customer_id,
   c.first_name,
   c.last_name,
-  c.document_number,
   SUM(sp.amount) AS sales_payments_total,
   COUNT(sp.id) AS sales_payment_count
 FROM sales_payment AS sp
```

### BDEV2-0005 — P-DIM alternativa B (quita voucher_type, ruc)

```diff
--- BDEV2-0005 Gold original
+++ BDEV2-0005 propuesta P-DIM-B
@@ -2,10 +2,8 @@
   pi.id AS purchase_invoice_id,
   pi.series,
   pi.number,
-  pi.voucher_type,
   s.id AS supplier_id,
-  s.business_name,
-  s.ruc
+  s.business_name
 FROM purchase_invoice AS pi
 JOIN supplier AS s
   ON s.id = pi.supplier_id
```

### BDEV2-0006 — P-DIM alternativa B (quita ruc)

```diff
--- BDEV2-0006 Gold original
+++ BDEV2-0006 propuesta P-DIM-B
@@ -24,7 +24,6 @@
 SELECT
   s.id AS supplier_id,
   s.business_name,
-  s.ruc,
   COALESCE(i.purchase_invoiced_total, 0) AS purchase_invoiced_total,
   COALESCE(p.purchase_payments_total, 0) AS purchase_payments_total
 FROM supplier AS s
```

### BDEV2-0008 — P-DIM alternativa B (quita ruc)

```diff
--- BDEV2-0008 Gold original
+++ BDEV2-0008 propuesta P-DIM-B
@@ -1,7 +1,6 @@
 SELECT
   s.id AS supplier_id,
   s.business_name,
-  s.ruc,
   COUNT(pi.id) AS purchase_invoice_count
 FROM purchase_invoice AS pi
 JOIN supplier AS s
```

### BDEV2-0018 — P-DIM alternativa B (quita ruc)

```diff
--- BDEV2-0018 Gold original
+++ BDEV2-0018 propuesta P-DIM-B
@@ -1,7 +1,6 @@
 SELECT
   s.id AS supplier_id,
   s.business_name,
-  s.ruc,
   COUNT(pi.id) AS purchase_invoice_count,
   SUM(pi.total_amount) AS purchase_invoiced_total
 FROM purchase_invoice AS pi
```

### BDEV2-0019 — P-DIM alternativa B (quita voucher_type)

```diff
--- BDEV2-0019 Gold original
+++ BDEV2-0019 propuesta P-DIM-B
@@ -2,7 +2,6 @@
   pi.id AS purchase_invoice_id,
   pi.series,
   pi.number,
-  pi.voucher_type,
   COUNT(je.id) AS journal_entry_count
 FROM purchase_invoice AS pi
 JOIN journal_entry AS je
```

### BDEV2-0020 — P-DIM alternativa B (quita voucher_type, document_number)

```diff
--- BDEV2-0020 Gold original
+++ BDEV2-0020 propuesta P-DIM-B
@@ -2,11 +2,9 @@
   si.id AS sales_invoice_id,
   si.series,
   si.number,
-  si.voucher_type,
   c.id AS customer_id,
   c.first_name,
   c.last_name,
-  c.document_number,
   si.total_amount AS invoiced_sales_total
 FROM sales_invoice AS si
 JOIN customer AS c
```

### BDEV2-0006 — P-COMP alternativa B (comparison → null)

```diff
--- BDEV2-0006 contrato original
+++ BDEV2-0006 propuesta P-COMP-B
@@ -1,11 +1,5 @@
 {
- "comparison": {
-  "metrics": [
-   "purchase_invoiced_total",
-   "purchase_payments_total"
-  ],
-  "type": "grouped_side_by_side_comparison"
- },
+ "comparison": null,
  "conditions": [],
  "dimensions": [
   "supplier"
```

### BDEV2-0011 — P-COMP alternativa B (comparison → null)

```diff
--- BDEV2-0011 contrato original
+++ BDEV2-0011 propuesta P-COMP-B
@@ -1,11 +1,5 @@
 {
- "comparison": {
-  "metrics": [
-   "last_cost",
-   "average_cost"
-  ],
-  "type": "side_by_side_metric_comparison"
- },
+ "comparison": null,
  "conditions": [
   "positive_low_stock"
  ],
```

### BDEV2-0017 — P-COMP alternativa B (comparison → null)

```diff
--- BDEV2-0017 contrato original
+++ BDEV2-0017 propuesta P-COMP-B
@@ -1,11 +1,5 @@
 {
- "comparison": {
-  "metrics": [
-   "dish_sales_amount",
-   "invoiced_sales_total"
-  ],
-  "type": "side_by_side_metric_comparison"
- },
+ "comparison": null,
  "conditions": [],
  "dimensions": [],
  "domain": "cross_domain",
```
