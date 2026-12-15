# XiYanSQL Dataset v1.6.3 — Gold Verified

Final promoted expansion after:
1. v1.6 PostgreSQL validation: 65/65 PASS.
2. v1.6.1 semantic review and metric-contract normalization.
3. v1.6.1 patch revalidation: 22/26 PASS; four alias-reference defects found.
4. v1.6.2 alias correction: 4/4 PASS.

## Final split

- Train: 100
- Validation/development: 7 frozen
- Test: 7 frozen
- Total: 114

Validation is a development set because it has already been used for diagnostics
and model-selection decisions. Test remains the final holdout.

## Audit

```bash
python scripts/audit_gold_verified_v1.6.3.py
```

Expected:

```text
Master: 114
Train: 100
Validation: 7
Test: 7
Expansion gold_verified: 65
Split overlap: 0
Unique IDs/source/template: OK
GOLD VERIFIED AUDIT: OK
```

The next pipeline stage is XiYanSQL prompt formatting + tokenizer analysis for
the 100/7 split. Do not open the test set during tuning.
