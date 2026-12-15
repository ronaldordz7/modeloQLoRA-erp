#!/usr/bin/env python3
"""Consolidate versioned XiYanSQL v1.7 TRAIN datasets without querying PostgreSQL.

Preflight by default. With --build: construct two immutable JSON SFT training
files (balanced 100+300, massive 100+1302) and separate YAML configurations.
The seven existing v1.6.3 validation records are referenced, never modified;
the frozen test set is never read. Execution-verified temporal variants are NOT
independently validated semantic Gold and do NOT add 1302 SQL structures.
"""

import argparse
import copy
import hashlib
import json
import os
import shutil
import sys
from collections import Counter, defaultdict, deque
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src" / "data"))
from build_xiyansql_v163_json import (
    EXPECTED_TRAIN_SHA256,
    build_messages,
    token_length_and_mask_check,
)
from generate_xiyansql_v17 import candidate as reproduce_candidate

RAW = ROOT / "data/raw/xiyansql_v1.6.3/splits/train_100.jsonl"
FROZEN_VAL = ROOT / "data/raw/xiyansql_v1.6.3/splits/validation_7_frozen.jsonl"
PROCESSED_VAL = ROOT / "data/processed/v1.6.3_json_v1.0/validation_xiyansql.jsonl"
BASE = ROOT / "data/gold/v1.7_temporal_candidates"
ALL = BASE / "candidates.jsonl"
GEN_REPORT = BASE / "generation_report.json"
ACCEPTED_1 = BASE / "executable_candidates.jsonl"
ACCEPTED_2 = BASE / "recheck_v17_rejections_executable.jsonl"
ACCEPTED_REPORT_1 = BASE / "postgres_verification_report.json"
ACCEPTED_REPORT_2 = BASE / "recheck_v17_rejections_report.json"
OLD_CONFIG = ROOT / "configs/qlora_v163_json_v10.yaml"

TARGETS = {
    "balanced": {
        "size": 300,
        "dataset_id": "v1.7_json_v1.0_balanced",
        "experiment_id": "xiyansql_v17_json_v10_balanced",
        "config": ROOT / "configs/qlora_v17_json_v10_balanced.yaml",
    },
    "massive": {
        "size": 1302,
        "dataset_id": "v1.7_json_v1.0_massive",
        "experiment_id": "xiyansql_v17_json_v10_massive",
        "config": ROOT / "configs/qlora_v17_json_v10_massive.yaml",
    },
}
STAGING = ROOT / "data/processed/.v17_json_v10_build_staging"
REPORT_NAME = "dataset_manifest.json"
MAX_TOKENS = 1024


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_jsonl(path):
    if not path.is_file():
        raise ValueError(f"No se encuentra: {path}")
    with path.open(encoding="utf-8") as stream:
        return [json.loads(s) for s in stream if s.strip()]


def check_unique(rows, where):
    keys = [r["id"] for r in rows]
    if len(keys) != len(set(keys)):
        raise ValueError(f"IDs duplicados en {where}")


def deterministic_order(rows):
    def hash_key(row):
        return hashlib.sha256(("42|" + row["id"]).encode("utf-8")).hexdigest()
    return sorted(rows, key=hash_key)


def select_balanced(candidates, amount):
    """Round robin over semantic families, then source examples, not time order."""
    families = defaultdict(lambda: defaultdict(list))
    for row in candidates:
        meta = row["metadata"]
        families[meta["semantic_family_id"]][meta["origin_id"]].append(row)

    streams = {}
    for family, origins in families.items():
        groups = [deque(deterministic_order(items))
                  for _, items in sorted(origins.items())]
        stream = []
        while any(groups):
            for group in groups:
                if group:
                    stream.append(group.popleft())
        streams[family] = deque(stream)

    selected = []
    family_names = sorted(streams)
    while len(selected) < amount:
        progressed = False
        for family in family_names:
            if len(selected) == amount:
                break
            if streams[family]:
                selected.append(streams[family].popleft())
                progressed = True
        if not progressed:
            raise ValueError("No hay suficientes candidatos para el lote equilibrado")
    return selected


def load_verified_inputs():
    original_hash = digest(RAW)
    if original_hash != EXPECTED_TRAIN_SHA256:
        raise ValueError(f"SHA256 train_100 inesperado: {original_hash}")
    original = read_jsonl(RAW)
    frozen_val = read_jsonl(FROZEN_VAL)
    processed_val = read_jsonl(PROCESSED_VAL)
    generated = read_jsonl(ALL)
    accepted_first = read_jsonl(ACCEPTED_1)
    accepted_second = read_jsonl(ACCEPTED_2)
    if (len(original), len(frozen_val), len(processed_val), len(generated),
            len(accepted_first), len(accepted_second)) != (100, 7, 7, 1302, 533, 769):
        raise ValueError("Conteos de entrada inesperados. No continuar sin revisar.")

    for name, rows in (("train", original), ("validation", frozen_val),
                       ("candidates", generated), ("accepted first", accepted_first),
                       ("accepted second", accepted_second)):
        check_unique(rows, name)
    val_ids = {r["id"] for r in frozen_val}
    orig_ids = {r["id"] for r in original}
    generated_ids = {r["id"] for r in generated}
    accepted_ids = {r["id"] for r in accepted_first} | {r["id"] for r in accepted_second}
    if not {r["id"] for r in accepted_first}.isdisjoint(
            {r["id"] for r in accepted_second}):
        raise ValueError("El mismo candidato fue aceptado dos veces")
    if len(accepted_ids) != 1302 or accepted_ids != generated_ids:
        raise ValueError("La unión de aceptados no cubre exactamente 1302 candidatos")
    if not orig_ids.isdisjoint(val_ids) or not generated_ids.isdisjoint(orig_ids | val_ids):
        raise ValueError("Colisión de identificadores entre particiones")

    # Do not trust an ID-only whitelist if the source content was later changed.
    all_by_id = {r["id"]: r for r in generated}
    for row in accepted_first + accepted_second:
        if row != all_by_id[row["id"]]:
            raise ValueError(f"Contenido aceptado distinto del candidato: {row['id']}")

    generation_report = json.loads(GEN_REPORT.read_text(encoding="utf-8"))
    report_1 = json.loads(ACCEPTED_REPORT_1.read_text(encoding="utf-8"))
    report_2 = json.loads(ACCEPTED_REPORT_2.read_text(encoding="utf-8"))
    if generation_report.get("source_sha256") != original_hash or \
            report_1.get("source_sha256") != original_hash:
        raise ValueError("El manifiesto de origen no coincide con el Gold original")
    if report_1.get("executable_sql") != 533 or report_1.get("rejected") != 769:
        raise ValueError("La primera verificación no coincide con los archivos")
    if report_2.get("new_executable") != 769 or \
            report_2.get("remaining_errors") != 0 or \
            report_2.get("total_executable") != 1302:
        raise ValueError("La segunda verificación no confirma la recuperación total")
    known_hashes = report_2.get("source_hashes", {})
    if known_hashes.get("candidates.jsonl") != digest(ALL) or \
            known_hashes.get("executable_candidates.jsonl") != digest(ACCEPTED_1):
        raise ValueError("Los archivos de candidatos cambiaron después del recheck")

    for row, processed in zip(frozen_val, processed_val):
        if row["id"] != processed["id"] or processed.get("contract_version") != "1.0":
            raise ValueError("Validación procesada no corresponde a validación Gold")
        if build_messages(row) != processed:
            raise ValueError(f"El prompt de validación no corresponde a v1.6.3: {row['id']}")

    # Validation metadata is used only for a split-leakage check; never for selection.
    train_groups = {r["metadata"].get("leakage_group") for r in original} - {None}
    val_groups = {r["metadata"].get("leakage_group") for r in frozen_val} - {None}
    if train_groups & val_groups:
        raise ValueError("Fuga por leakage_group en train/validation")
    orig_by_id = {r["id"]: r for r in original}
    for row in generated:
        meta = row["metadata"]
        parent = orig_by_id.get(meta.get("origin_id"))
        if parent is None or meta.get("split") != "train":
            raise ValueError(f"Origen o split inválido: {row['id']}")
        if meta.get("contract_version") != "1.0":
            raise ValueError(f"Contrato inesperado: {row['id']}")
        if meta.get("semantic_family_id") != parent["metadata"].get(
                "leakage_group", parent["id"]):
            raise ValueError(f"Familia incorrecta: {row['id']}")
        request_time = row["request"].get("time")
        if not isinstance(request_time, dict):
            raise ValueError(f"No es una variante temporal: {row['id']}")
        rebuilt, issue = reproduce_candidate(
            parent, request_time["start"], request_time["end_exclusive"]
        )
        if issue or rebuilt != row:
            raise ValueError(f"Variante temporal no reproducible: {row['id']}")
    if any(r['metadata'].get('semantic_family_id') in val_groups for r in generated):
        raise ValueError("Candidatos con leakage_group de validación")
    return original, generated, original_hash


def build_configs(base_config, count):
    generated = {}
    for name, target in TARGETS.items():
        cfg = copy.deepcopy(base_config)
        cfg["experiment"]["id"] = target["experiment_id"]
        cfg["dataset"]["id"] = target["dataset_id"]
        cfg["dataset"]["train_examples"] = 100 + count[name]
        cfg["dataset"]["validation_examples"] = 7
        cfg["dataset"]["contract_version"] = "1.0"
        cfg["paths"]["train"] = (
            f"data/processed/{target['dataset_id']}/train_xiyansql.jsonl"
        )
        cfg["paths"]["validation"] = (
            "data/processed/v1.6.3_json_v1.0/validation_xiyansql.jsonl"
        )
        generated[name] = cfg
    return generated


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true", help="Generar datos y configs sin sobrescribir")
    args = parser.parse_args()
    originals, candidates, source_hash = load_verified_inputs()
    chosen = {
        "balanced": select_balanced(candidates, TARGETS["balanced"]["size"]),
        "massive": candidates,
    }
    assert len(chosen["balanced"]) == 300
    assert len({r["id"] for r in chosen["balanced"]}) == 300
    assert len(chosen["massive"]) == 1302

    with OLD_CONFIG.open(encoding="utf-8") as f:
        config_base = yaml.safe_load(f)
    if config_base.get('dataset', {}).get('contract_version') != '1.0':
        raise ValueError("La configuración base no usa el contrato JSON 1.0")
    if config_base.get('model', {}).get('max_length') != MAX_TOKENS:
        raise ValueError("El entrenador y este conversor difieren en max_length")
    configs = build_configs(config_base, {name: len(items) for name, items in chosen.items()})

    print("=== XIYANSQL V1.7: CONSOLIDACIÓN VERIFICABLE ===")
    print("Originales verificados:", len(originals))
    print("Variantes temporalmente derivadas, ejecutables:", len(candidates))
    print("Fuentes temporales:", len({r['metadata']['origin_id'] for r in candidates}))
    print("Familias semánticas de variantes:", len({r['metadata']['semantic_family_id'] for r in candidates}))
    for name, items in chosen.items():
        print(f"{name}: {len(originals)} originales + {len(items)} variantes = {len(originals)+len(items)}")
    print("Test congelado: NO LEÍDO | PostgreSQL: NO CONSULTADO")
    print("Advertencia: 1302 variaciones de fecha no representan 1302 patrones nuevos")

    if not args.build:
        print("PREFLIGHT: OK. No se escribieron archivos.")
        return

    target_paths = []
    for target in TARGETS.values():
        target_paths += [ROOT / "data/processed" / target['dataset_id'], target['config']]
    if STAGING.exists() or any(path.exists() for path in target_paths):
        raise FileExistsError("Destinos existentes o staging pendiente: no sobrescribir ni borrar sin revisión")
    if not (ROOT / "data/processed").is_dir() or not (ROOT / "configs").is_dir():
        raise FileNotFoundError("Estructura del proyecto incompleta")

    from dotenv import load_dotenv
    from transformers import AutoTokenizer
    load_dotenv(ROOT / ".env")
    tokenizer = AutoTokenizer.from_pretrained(
        config_base['model']['id'], cache_dir=os.getenv("HF_HUB_CACHE") or None,
        local_files_only=True,
    )
    prepared_original = [build_messages(row) for row in originals]
    lengths = []
    original_lengths = []
    for obj in prepared_original:
        n = token_length_and_mask_check(obj, tokenizer)
        if n > MAX_TOKENS:
            raise ValueError(f"Original excede {MAX_TOKENS}: {obj['id']} ({n})")
        original_lengths.append(n)
    prepared_candidates = {}
    for idx, row in enumerate(candidates, 1):
        obj = build_messages(row)
        n = token_length_and_mask_check(obj, tokenizer)
        if n > MAX_TOKENS:
            raise ValueError(f"Candidato excede {MAX_TOKENS}: {obj['id']} ({n})")
        prepared_candidates[row['id']] = (obj, n)
        lengths.append(n)
        if idx % 300 == 0:
            print(f"Tokenizados: {idx}/{len(candidates)}", flush=True)
    print(f"Longitud (originales): {min(original_lengths)}–{max(original_lengths)} tokens")
    print(f"Longitud (candidatos): {min(lengths)}–{max(lengths)} tokens")

    STAGING.mkdir(mode=0o700)
    manifest = {
        'dataset_version': 'v1.7-temporal-sft',
        'contract_version': '1.0',
        'original_train_sha256': source_hash,
        'candidate_source_sha256': digest(ALL),
        'accepted_first_sha256': digest(ACCEPTED_1),
        'accepted_recheck_sha256': digest(ACCEPTED_2),
        'validation_source': 'v1.6.3 frozen validation (not modified)',
        'frozen_test_used': False,
        'postgres_reexecuted': False,
        'semantic_status': 'Originals previously Gold verified; date variants execution verified, not independently semantically reviewed',
        'max_tokens': MAX_TOKENS,
    }
    try:
        for name, rows in chosen.items():
            target = TARGETS[name]
            folder = STAGING / target['dataset_id']
            folder.mkdir()
            dataset_path = folder / 'train_xiyansql.jsonl'
            selected = prepared_original + [prepared_candidates[r['id']][0] for r in rows]
            check_unique(selected, name)
            with dataset_path.open('x', encoding='utf-8') as f:
                for obj in selected:
                    f.write(json.dumps(obj, ensure_ascii=False, separators=(',', ':')) + '\n')
            details = {
                **manifest,
                'split': 'train', 'selection': name,
                'original_examples': len(originals),
                'synthetic_temporal_examples': len(rows),
                'total_train_examples': len(selected),
                'distinct_synthetic_origin_ids': len({r['metadata']['origin_id'] for r in rows}),
                'distinct_synthetic_families': len({r['metadata']['semantic_family_id'] for r in rows}),
                'training_file_sha256': digest(dataset_path),
            }
            (folder / REPORT_NAME).write_text(
                json.dumps(details, ensure_ascii=False, indent=2) + '\n', encoding='utf-8'
            )
            (STAGING / f'{name}.yaml').write_text(
                yaml.safe_dump(configs[name], allow_unicode=True, sort_keys=False),
                encoding='utf-8',
            )

        # All validation and serialization succeeded before exposing any output.
        for name, target in TARGETS.items():
            (STAGING / target['dataset_id']).rename(ROOT / 'data/processed' / target['dataset_id'])
            (STAGING / f'{name}.yaml').rename(target['config'])
        STAGING.rmdir()
    except Exception:
        # Remove only temporary staging; never delete a completed destination.
        if STAGING.exists():
            shutil.rmtree(STAGING)
        raise

    print("BUILD: OK")
    for name, target in TARGETS.items():
        print(f"  {name}: data/processed/{target['dataset_id']}/train_xiyansql.jsonl")
        print(f"  config: {target['config'].relative_to(ROOT)}")
    print("Gold originales, validación y test: intactos")


if __name__ == '__main__':
    main()
