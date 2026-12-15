#!/usr/bin/env python3
import json
from pathlib import Path

def load(p):
    return [json.loads(x) for x in Path(p).read_text(encoding="utf-8").splitlines() if x.strip()]

train=load("splits/train_100.jsonl")
val=load("splits/validation_7_frozen.jsonl")
test=load("splits/test_7_frozen.jsonl")
master=load("gold/dataset_master_v1.6.3_gold_verified.jsonl")
exp=load("gold/expansion_gold_verified_v1.6.3.jsonl")

assert len(master)==114
assert len(train)==100
assert len(val)==7
assert len(test)==7
assert len(exp)==65
assert all(r["metadata"]["validation_status"]=="gold_verified" for r in exp)

def s(rows): return {r["metadata"]["source_case_id"] for r in rows}
assert s(train).isdisjoint(s(val))
assert s(train).isdisjoint(s(test))
assert s(val).isdisjoint(s(test))

assert len({r["id"] for r in master})==114
assert len({r["metadata"]["source_case_id"] for r in master})==114
assert len({r["metadata"]["template_id"] for r in master})==114

print("Master:", len(master))
print("Train:", len(train))
print("Validation:", len(val))
print("Test:", len(test))
print("Expansion gold_verified:", len(exp))
print("Split overlap: 0")
print("Unique IDs/source/template: OK")
print("GOLD VERIFIED AUDIT: OK")
