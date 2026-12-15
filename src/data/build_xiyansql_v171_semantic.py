#!/usr/bin/env python3
"""XiYanSQL v1.7.1: controlled structural variation of TRAIN-only Gold SQL.

Preview (no writes): python src/data/build_xiyansql_v171_semantic.py
Build:               python src/data/build_xiyansql_v171_semantic.py --build
Verify in PostgreSQL:python src/data/build_xiyansql_v171_semantic.py --verify
Prepare SFT + config:python src/data/build_xiyansql_v171_semantic.py --prepare

These are SYNTHETIC structural candidates, never independently certified Gold.
No use of validation for candidate generation; frozen test is never opened.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "data/raw/xiyansql_v1.6.3/splits/train_100.jsonl"
CATALOG = ROOT / "data/raw/xiyansql_v1.6.3/rules/metrics_catalog_v0.3.json"
BASE_SFT = ROOT / "data/processed/v1.7_json_v1.0_balanced/train_xiyansql.jsonl"
BASE_CONFIG = ROOT / "configs/qlora_v17_json_v10_balanced.yaml"
OUT = ROOT / "data/gold/v1.7.1_semantic_candidates"
PROCESSED = ROOT / "data/processed/v1.7.1_json_v1.0_semantic"
NEW_CONFIG = ROOT / "configs/qlora_v171_json_v10_semantic.yaml"
ORIGINAL_SHA = "5481ea1bb5d20d0db8fc00c6618a96549b28bd19c15b66df31244843a32000c1"
BATCH_CONN = 30


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    with path.open("x", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


def top_clause(sql: str, phrase: str):
    """Find a top-level SQL keyword (ignore nested CTE/subqueries and literals)."""
    p = phrase.upper()
    up = sql.upper()
    depth = 0
    single = double = False
    i = 0
    while i < len(sql):
        c = sql[i]
        if single:
            if c == "'":
                if i + 1 < len(sql) and sql[i + 1] == "'":
                    i += 2
                    continue
                single = False
        elif double:
            if c == '"':
                if i + 1 < len(sql) and sql[i + 1] == '"':
                    i += 2
                    continue
                double = False
        elif c == "'":
            single = True
        elif c == '"':
            double = True
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif depth == 0 and up.startswith(p, i):
            before = up[i - 1] if i else " "
            after = up[i + len(p)] if i + len(p) < len(sql) else " "
            if not (before.isalnum() or before == "_") and not (after.isalnum() or after == "_"):
                return (i, i + len(p))
        i += 1
    return None


def base_sql(sql: str) -> str:
    s = sql.strip()
    if s.endswith(";"):
        s = s[:-1].rstrip()
    if not re.match(r"^SELECT\s", s, re.I) or ";" in s or "--" in s or "/*" in s:
        return ""
    return s


def identity(source: dict, mode: str, index: int, sql: str, request: dict, evidence_add: str = "") -> dict:
    clone = copy.deepcopy(source)
    clone["id"] = f"{source['id']}-SEM-{mode}-{index:02d}"
    clone["sql"] = sql.strip().rstrip(";") + ";"
    clone["request"] = request
    if evidence_add:
        clone["evidence"] = source["evidence"].rstrip() + "\n" + evidence_add
    meta = clone["metadata"]
    for field in ("postgres_validation", "previous_postgres_validation", "semantic_revalidation",
                  "semantic_review_status", "semantic_review_version", "validation_status"):
        meta.pop(field, None)
    meta.update({
        "dataset_version": "v1.7.1-semantic-candidates",
        "origin_id": source["id"], "split": "train", "contract_version": "1.0",
        "semantic_family_id": source["metadata"].get("leakage_group") or source["id"],
        "source_case_id": f"{source['id']}:SEM:{mode}:{index}",
        "template_id": f"{source['id']}:SEM:{mode}:{index}",
        "synthetic_method": mode,
        "verification_status": "unverified_structural_candidate",
    })
    return clone


def first_order_change(sql: str, req: dict) -> tuple[str, dict] | None:
    """Reverse only the first sort key. Leave subsequent tie breakers intact."""
    if not req.get("order_by"):
        return None
    position = top_clause(sql, "ORDER BY")
    if position is None:
        return None
    end = top_clause(sql, "LIMIT")
    order_end = end[0] if end else len(sql)
    fragment = sql[position[1]:order_end]
    # Simple first order key only: forbid nested expressions and comma in first key.
    first, comma, rest = fragment.partition(",")
    if "(" in first or ")" in first or not first.strip():
        return None
    current = req["order_by"][0].get("direction", "").lower()
    if current not in ("asc", "desc"):
        return None
    m = re.search(r"\b(ASC|DESC)\b(?=\s*(?:NULLS\s+(?:FIRST|LAST))?\s*$)", first, re.I)
    if m and m.group(1).lower() != current:
        return None
    opposite = "DESC" if current == "asc" else "ASC"
    if m:
        replacement = first[:m.start()] + opposite + first[m.end():]
    else:
        if current != "asc":
            return None  # omitted ASC is PostgreSQL default
        replacement = first.rstrip() + " DESC "
    new_req = copy.deepcopy(req)
    new_req["order_by"][0]["direction"] = opposite.lower()
    return sql[:position[1]] + replacement + (comma + rest if comma else "") + sql[order_end:], new_req


def update_limit(sql: str, req: dict, size: int) -> tuple[str, dict] | None:
    if top_clause(sql, "ORDER BY") is None or not req.get("order_by"):
        return None
    loc = top_clause(sql, "LIMIT")
    if loc:
        tail = sql[loc[1]:].strip()
        if not re.fullmatch(r"\d+\s*", tail):
            return None
        sql = sql[:loc[0]].rstrip()
    if req.get("limit") == size:
        return None
    new_req = copy.deepcopy(req)
    new_req["limit"] = size
    return sql + f" LIMIT {size}", new_req


def split_top_commas(fragment: str) -> list[str]:
    pieces, part, depth, single = [], [], 0, False
    for c in fragment:
        if c == "'":
            single = not single
        if not single:
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
            elif c == "," and depth == 0:
                pieces.append("".join(part).strip())
                part = []
                continue
        part.append(c)
    if part:
        pieces.append("".join(part).strip())
    return pieces


def metric_aggregates(sql: str, req: dict) -> list[tuple[str, str]]:
    frm = top_clause(sql, "FROM")
    if not frm or not re.match(r"^SELECT\s", sql, re.I):
        return []
    selection = sql[len("SELECT "):frm[0]]
    result = []
    for piece in split_top_commas(selection):
        m = re.fullmatch(r"\s*((?:SUM|COUNT|AVG|MIN|MAX)\s*\([^;]*?\))\s+AS\s+(\w+)\s*", piece, re.I)
        if m and m.group(2) in req.get("metrics", []):
            result.append((m.group(2), m.group(1)))
    return result


def adding_having(sql: str, req: dict, metric: str, expr: str, threshold: int) -> tuple[str, dict] | None:
    group = top_clause(sql, "GROUP BY")
    order = top_clause(sql, "ORDER BY")
    if not group or top_clause(sql, "HAVING") or top_clause(sql, "LIMIT") or not req.get("group_by"):
        return None
    insert = order[0] if order else len(sql)
    new_sql = sql[:insert].rstrip() + f" HAVING {expr} >= {threshold} " + sql[insert:].lstrip()
    new_req = copy.deepcopy(req)
    new_req["filters"].append({"field": metric, "operator": "gte", "value": threshold})
    return new_sql.strip(), new_req


def ungroup_metric(sql: str, req: dict, expressions: list[tuple[str, str]]) -> tuple[str, dict] | None:
    group = top_clause(sql, "GROUP BY")
    frm = top_clause(sql, "FROM")
    if not group or not frm or top_clause(sql, "HAVING") or top_clause(sql, "LIMIT") or req.get("conditions"):
        return None
    if len(expressions) != len(req.get("metrics", [])):
        return None
    # Non-window, direct SUM/COUNT/AVG etc. Only if no duplicate metrics.
    if len({name for name, _ in expressions}) != len(expressions):
        return None
    projection = ", ".join(f"{expr} AS {metric}" for metric, expr in expressions)
    new_sql = "SELECT " + projection + " " + sql[frm[0]:group[0]].rstrip()
    new_req = copy.deepcopy(req)
    new_req["intent"] = "aggregate"
    new_req["dimensions"] = []
    new_req["group_by"] = []
    new_req["order_by"] = []
    new_req["limit"] = None
    return new_sql, new_req


def generate():
    if sha(SOURCE) != ORIGINAL_SHA:
        raise ValueError("train_100.jsonl cambió; no continuar")
    originals = read_jsonl(SOURCE)
    if len(originals) != 100 or len({r["id"] for r in originals}) != 100:
        raise ValueError("Train original no coincide con el contrato")
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    enabled = {metric["id"] for metric in catalog if metric.get("status") == "enabled"}
    candidates, skipped = [], Counter()
    seen = {(json.dumps(r["request"], sort_keys=True), re.sub(r"\s+", " ", r["sql"].strip()).lower()) for r in originals}

    def append(parent, mode, index, new_sql, new_req, extra=""):
        canonical = (json.dumps(new_req, sort_keys=True), re.sub(r"\s+", " ", new_sql.strip().rstrip(";")).lower())
        if canonical in seen:
            skipped["duplicates"] += 1
            return
        seen.add(canonical)
        candidates.append(identity(parent, mode, index, new_sql, new_req, extra))

    for row in originals:
        sql, req = base_sql(row["sql"]), row["request"]
        if not sql or not isinstance(req, dict):
            skipped["complex_or_unsafe_source"] += 1
            continue
        # A. Top-K for a real ordered query; changes result-set cardinality.
        for k in (2, 3, 5, 10, 20):
            result = update_limit(sql, req, k)
            if result:
                append(row, "bounded_rank", k, *result)
        # B. Reverse primary key; preserve explicit NULLS FIRST/LAST and tie breakers.
        reversed_order = first_order_change(sql, req)
        if reversed_order:
            append(row, "reverse_rank", 0, *reversed_order)
            for k in (3, 5, 10):
                result = update_limit(*reversed_order, k)
                if result:
                    append(row, "reverse_bounded_rank", k, *result)
        # C. Aggregates with grouped minimum threshold (WHERE != HAVING).
        expressions = metric_aggregates(sql, req)
        for metric, expression in expressions:
            if metric not in enabled:
                skipped["metric_not_enabled"] += 1
                continue
            for threshold in (1, 10, 100):
                result = adding_having(sql, req, metric, expression, threshold)
                if result:
                    append(row, "having_threshold_" + metric, threshold,
                           *result, f"Aggregate filter {metric} >= {threshold} is evaluated with HAVING after GROUP BY.")
        # D. Collapse a grouped metric to a scalar total. This changes aggregation grain.
        if expressions:
            result = ungroup_metric(sql, req, expressions)
            if result:
                append(row, "whole_period_metric", 0, *result,
                       "These requested metrics are aggregated across all matching rows, without grouping by dimension.")
    ids = [r["id"] for r in candidates]
    if len(ids) != len(set(ids)):
        raise RuntimeError("Duplicate synthetic IDs")
    return candidates, {
        "version": "v1.7.1-semantic-candidates", "original_train_sha256": ORIGINAL_SHA,
        "source_examples": len(originals), "synthetic_candidates": len(candidates),
        "source_count": len({r["metadata"]["origin_id"] for r in candidates}),
        "distinct_source_families": len({r["metadata"]["semantic_family_id"] for r in candidates}),
        "by_method": dict(Counter(r["metadata"]["synthetic_method"] for r in candidates)),
        "skipped": dict(skipped),
        "status": "UNVERIFIED STRUCTURAL SYNTHETICS; NOT INDEPENDENT SEMANTIC GOLD",
        "frozen_test_used": False, "validation_used_for_generation": False,
        "note": "Bounded rankings, reversed rankings, grouped HAVING filters and scalar aggregation. No dates-only variants generated.",
    }


def create():
    candidates, report = generate()
    print("=== V1.7.1 STRUCTURAL SEMANTIC EXPANSION ===")
    print("Generated:", len(candidates), "from", report["source_count"], "Gold sources")
    print("By method:", report["by_method"])
    return candidates, report


def build():
    candidates, report = create()
    if OUT.exists():
        raise FileExistsError(f"Output exists: {OUT}; no overwrite")
    OUT.mkdir(parents=True, mode=0o700)
    write_jsonl(OUT / "candidates.jsonl", candidates)
    (OUT / "generation_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("BUILD: OK", OUT.relative_to(ROOT))


def verify(limit: int | None = None):
    # Execution checking only, not semantic approval. Connection renewed every 30 queries.
    import psycopg
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    url = os.getenv("DATABASE_URL_READONLY")
    if not url:
        raise RuntimeError("DATABASE_URL_READONLY missing; never paste credentials")
    source = OUT / "candidates.jsonl"
    report_file = OUT / "postgres_check_report.json"
    ok_file = OUT / "postgres_executable.jsonl"
    rejected_file = OUT / "postgres_rejected.jsonl"
    if not source.exists() or any(p.exists() for p in (report_file, ok_file, rejected_file)):
        raise FileExistsError("Missing candidates or existing check outputs; no overwrite")
    cand = read_jsonl(source)
    # Deterministic regeneration check, no tampering.
    generated, _ = generate()
    if cand != generated:
        raise RuntimeError("Candidate contents differ from deterministic generation")
    sys.path.insert(0, str(ROOT / "src/evaluation"))
    from evaluate_ab_postgres import permitida
    checkpoint = OUT / "postgres_check_checkpoint.jsonl"
    completed = {}
    known_ids = {c["id"] for c in cand}
    if checkpoint.exists():
        for entry in read_jsonl(checkpoint):
            if entry.get("source_hash") != sha(source) or entry.get("id") not in known_ids:
                raise ValueError("Invalid checkpoint; do not resume")
            if entry["id"] in completed:
                raise ValueError("Duplicate checkpoint ID")
            completed[entry["id"]] = entry
    success, errors = [], []
    started = time.monotonic()
    connection = None
    try:
        with checkpoint.open("a", encoding="utf-8") as progress:
            for i, row in enumerate(cand):
                if row["id"] in completed:
                    state = completed[row["id"]]
                    if state["status"] == "ok":
                        success.append(row)
                    else:
                        errors.append(state["error"])
                    continue
                allowed, reason, cleaned = permitida(row["sql"])
                error = None
                if not allowed:
                    error = {"id": row["id"], "error_type": "denied", "reason": reason}
                else:
                    # Rotate connections; prevents the failure observed around query 533.
                    if connection is None or i % BATCH_CONN == 0:
                        if connection is not None:
                            connection.close()
                        connection = psycopg.connect(url, connect_timeout=10, autocommit=True,
                                                     prepare_threshold=None)
                    try:
                        with connection.transaction():
                            connection.execute("SET TRANSACTION READ ONLY")
                            connection.execute("SET LOCAL statement_timeout = '3000ms'")
                            connection.execute("SET LOCAL lock_timeout = '1000ms'")
                            with connection.cursor() as cursor:
                                # EXPLAIN validates syntax, schema and query planning without execution.
                                cursor.execute("EXPLAIN (FORMAT JSON) " + cleaned)
                                cursor.fetchone()
                                cursor.execute(cleaned)
                                cursor.fetchmany(1)  # Never export business rows.
                    except psycopg.OperationalError as exc:
                        raise RuntimeError(
                            f"Connection failure at index {i}; resume with --verify: {type(exc).__name__}"
                        ) from exc
                    except psycopg.Error as exc:
                        if not exc.sqlstate or exc.sqlstate.startswith("08"):
                            raise RuntimeError(
                                f"Database connection/session error at index {i}; "
                                f"resume with --verify: {type(exc).__name__}"
                            ) from exc
                        error = {"id": row["id"], "error_type": type(exc).__name__,
                                 "sqlstate": exc.sqlstate}
                if error is None:
                    success.append(row)
                else:
                    errors.append(error)
                progress.write(json.dumps({"source_hash": sha(source), "id": row["id"],
                                          "status": "ok" if error is None else "error",
                                          "error": error}, ensure_ascii=False) + "\n")
                progress.flush()
                if (i + 1) % 50 == 0:
                    print(f"{i+1}/{len(cand)} checked; executable={len(success)}; errors={len(errors)}", flush=True)
                if limit is not None and len(success) + len(errors) >= limit:
                    break
    finally:
        if connection is not None:
            connection.close()
    if len(success) + len(errors) < len(cand):
        print(f"PARTIAL CHECK: {len(success)+len(errors)}/{len(cand)}. "
              "Checkpoint saved; run --verify to continue. No final reports written.")
        return
    report = {
        "source_hash": sha(source), "checked": len(cand), "executable": len(success),
        "rejected": len(errors), "elapsed_seconds": round(time.monotonic()-started, 2),
        "status": "EXECUTION CHECK ONLY; semantic Gold status not certified",
        "no_exported_rows": True, "read_only": True,
    }
    # Only publish once entire run finishes. No partial success reports.
    write_jsonl(ok_file, success)
    write_jsonl(rejected_file, errors)
    report_file.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    checkpoint.unlink()  # Only our own resumable temporary file.
    print("CHECK DONE:", report)


def prepare():
    source = OUT / "candidates.jsonl"
    accepted = OUT / "postgres_executable.jsonl"
    plan_report = OUT / "postgres_check_report.json"
    if not all(x.is_file() for x in (source, accepted, plan_report, BASE_SFT, BASE_CONFIG)):
        raise FileNotFoundError("Build and verify v1.7.1 before preparing training")
    if PROCESSED.exists() or NEW_CONFIG.exists():
        raise FileExistsError("Processed dataset/config exists; will not overwrite")
    report = json.loads(plan_report.read_text(encoding="utf-8"))
    if report["source_hash"] != sha(source) or report["executable"] != len(read_jsonl(accepted)):
        raise ValueError("PostgreSQL check provenance invalid")
    generated = {r["id"]: r for r in read_jsonl(source)}
    passed = read_jsonl(accepted)
    if len({r["id"] for r in passed}) != len(passed):
        raise ValueError("Duplicate checked IDs")
    if any(r != generated.get(r["id"]) for r in passed):
        raise ValueError("Executable output does not match generated candidate")
    import yaml
    from dotenv import load_dotenv
    from transformers import AutoTokenizer
    sys.path.insert(0, str(ROOT / "src/data"))
    from build_xiyansql_v163_json import build_messages, token_length_and_mask_check
    load_dotenv(ROOT / ".env")
    with BASE_CONFIG.open(encoding="utf-8") as f:
        config = yaml.safe_load(f)
    tokenizer = AutoTokenizer.from_pretrained(config["model"]["id"],
                                             cache_dir=os.getenv("HF_HUB_CACHE") or None,
                                             local_files_only=True)
    originals = read_jsonl(BASE_SFT)
    if len(originals) != 400 or config["dataset"].get("train_examples") != 400:
        raise ValueError("Baseline balanced dataset is not the expected 400-example version")
    if config["paths"].get("validation") != "data/processed/v1.6.3_json_v1.0/validation_xiyansql.jsonl":
        raise ValueError("Unexpected validation routing; refusing to change frozen validation")
    prepared = []
    max_length = config["model"]["max_length"]
    for row in passed:
        example = build_messages(row)
        length = token_length_and_mask_check(example, tokenizer)
        if length > max_length:
            raise ValueError(f"Too many tokens ({length}) in {row['id']}")
        prepared.append(example)
    ids = [r["id"] for r in originals + prepared]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate IDs in training")
    config["experiment"]["id"] = "xiyansql_v171_json_v10_semantic"
    config["dataset"]["id"] = "v1.7.1_json_v1.0_semantic"
    config["dataset"]["train_examples"] = len(ids)
    config["paths"]["train"] = "data/processed/v1.7.1_json_v1.0_semantic/train_xiyansql.jsonl"
    PROCESSED.mkdir(parents=True, mode=0o700)
    try:
        write_jsonl(PROCESSED / "train_xiyansql.jsonl", originals + prepared)
        (PROCESSED / "dataset_manifest.json").write_text(json.dumps({
            "version": "v1.7.1", "original_balanced_sft": len(originals),
            "new_structural_candidates": len(prepared), "total_train": len(ids),
            "semantic_status": "synthetic transforms backed by source Gold; execution checked, not certified independent business Gold",
            "source_hash": sha(source), "postgres_checked_hash": sha(accepted),
            "validation_and_test_not_modified": True,
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        NEW_CONFIG.write_text(yaml.safe_dump(config, sort_keys=False, allow_unicode=True), encoding="utf-8")
    except Exception:
        # Leave work for inspection instead of destructive recursive cleanup.
        raise
    print("PREPARE: OK", len(ids), "examples; config:", NEW_CONFIG.relative_to(ROOT))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group()
    group.add_argument("--build", action="store_true")
    group.add_argument("--verify", action="store_true")
    group.add_argument("--prepare", action="store_true")
    p.add_argument("--limit", type=int, help="For --verify only: stop after N checks, then resume later")
    opts = p.parse_args()
    if opts.limit is not None and (not opts.verify or opts.limit < 1):
        p.error("--limit requires --verify and a positive integer")
    if opts.build:
        build()
    elif opts.verify:
        verify(opts.limit)
    elif opts.prepare:
        prepare()
    else:
        create()
        print("PREVIEW ONLY: no files written, no DB touched")


if __name__ == "__main__":
    main()
