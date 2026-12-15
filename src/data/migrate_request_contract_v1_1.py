"""Migración controlada del contrato request 1.0 -> 1.1 (solo train).

Por defecto: vista previa de solo lectura, sin archivos nuevos.
--build: escribe datos derivados SOLO si todos los casos estan completos
         y ambos catalogos constan como aprobados por el negocio.

No usa 'sql' para deducir ningun campo de entrada y no abre validation/test.
"""

import argparse
import copy
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "data/raw/xiyansql_v1.6.3"
TRAIN = BASE / "splits/train_100.jsonl"
METRICS = BASE / "rules/metrics_catalog_v0.3.json"
CONDITIONS = ROOT / "configs/condition_catalog_v1.1_draft.json"
POLICIES = ROOT / "configs/request_contract_v1.1_policies_draft.json"
DEST = ROOT / "data/processed/v1.1/train_request_v1.1.jsonl"


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def schema_fields(schema):
    """Campos tabla.columna presentes en la definición literal del caso."""
    found = set()
    if not isinstance(schema, str):
        return found
    for match in re.finditer(r"# Table:\s*([a-zA-Z_]\w*)\s*\n\s*\[(.*?)\]", schema, re.S):
        table, body = match.group(1), match.group(2)
        for line in body.splitlines():
            field = re.match(r"\s*\(\s*([a-zA-Z_]\w*)\s*:", line)
            if field:
                found.add(f"{table}.{field.group(1)}")
    return found


def schema_temporal_fields(schema):
    """Extrae columnas DATE/TIMESTAMP del esquema literal sin consultar SQL Gold."""
    fields = set()
    if not isinstance(schema, str):
        return fields
    for match in re.finditer(r"# Table:\s*([a-zA-Z_]\w*)\s*\n\s*\[(.*?)\]", schema, re.S):
        table, body = match.group(1), match.group(2)
        for col, dtype in re.findall(r"\(\s*([a-zA-Z_]\w*)\s*:\s*([^,\)]+)", body):
            if re.match(r"^\s*(?:DATE|TIMESTAMP)(?:\b|\()", dtype, re.I):
                fields.add(f"{table}.{col}")
    return fields


def resolve_time_sources(record, request, policies):
    """Resuelve candidatos temporales, sin aprobar decisiones semanticas.

    No consulta 'sql' ni validation/test. Los perfiles por sujeto son
    declarativos y exigen concordancia de metricas y condiciones.
    """
    when = request.get("time")
    if when is None:
        return [], [], []
    if not isinstance(when, dict):
        return [], ["time_not_object"], []
    concept = when.get("concept")
    available = schema_fields(record.get("db_schema"))
    metrics = set(request.get("metrics") or [])
    conditions = set(request.get("conditions") or [])
    case_id = record["id"]

    case_override = policies.get("time_sources_by_case", {}).get(case_id)
    if case_override is not None:
        if not isinstance(case_override, list):
            return [], ["time_case_override_invalid"], []
        return case_override, [], ["time_override_requires_review"]

    if concept != "date":
        field = policies.get("time_concepts", {}).get(concept)
        if not field:
            return [], [f"time_source_ambiguous:{concept}"], []
        if field not in available:
            return [], [f"time_field_not_in_schema:{field}"], []
        reviews = []
        if len(metrics) > 1 and case_id not in policies.get("approved_time_scope_cases", []):
            reviews.append("time_scope_multimetric_requires_review")
        return [{"scope": "request_period", "concept": concept, "field": field}], [], reviews

    temporal = sorted(schema_temporal_fields(record.get("db_schema")))
    if len(temporal) == 1:
        policy = policies.get("time_resolution_policy", {})
        review = [] if policy.get("single_field_approved") is True else [
            "single_temporal_field_requires_business_approval"
        ]
        return [{"scope": "request_period", "concept": "date", "field": temporal[0]}], [], review
    if not temporal:
        return [], ["time_source_missing:date"], []

    profile = policies.get("time_profiles_by_subject", {}).get(request.get("subject"))
    if not isinstance(profile, dict):
        return [], [f"time_profile_missing:{request.get('subject')}"], []
    allowed_metrics = profile.get("allowed_metrics")
    if allowed_metrics is not None and not metrics.issubset(set(allowed_metrics)):
        return [], ["time_profile_unexpected_metrics"], []
    required_conditions = profile.get("required_conditions", [])
    if not set(required_conditions).issubset(conditions):
        return [], ["time_profile_required_conditions_missing"], []
    sources = profile.get("sources")
    if not isinstance(sources, list) or not sources:
        return [], ["time_profile_sources_missing"], []
    for source in sources:
        if not isinstance(source, dict) or source.get("field") not in temporal:
            return [], ["time_profile_field_missing_or_not_temporal"], []
        if source.get("scope") not in {"entity_population", "linked_payment_period", "metric_group", "metric"}:
            return [], ["time_profile_scope_invalid"], []
        if source.get("scope") == "metric" and source.get("metric") not in metrics:
            return [], ["time_profile_metric_mismatch"], []
        if source.get("scope") == "metric_group" and not metrics.intersection(source.get("metrics", [])):
            return [], ["time_profile_metric_group_mismatch"], []
    reviews = [] if profile.get("status") == "approved" else [
        f"time_profile_pending_business_approval:{request.get('subject')}"
    ]
    return copy.deepcopy(sources), [], reviews


def as_unique_strings(value):
    return isinstance(value, list) and all(isinstance(x, str) and x for x in value) and len(value) == len(set(value))


def resolve_special_dimension(dimension, request, available, policies):
    """Resuelve dimensiones no triviales de un catalogo confiable, sin SQL Gold.

    Retorna (output_fields, semantics, blockers). Las definiciones solo son
    candidatas mientras su status sea pending_business_review.
    """
    profiles = policies.get("projection_defaults", {}).get("special_dimensions", {})
    profile = profiles.get(dimension)
    if not isinstance(profile, dict):
        return [], None, [f"dimension_policy_missing:{dimension}"]
    if request.get("subject") != profile.get("subject"):
        return [], None, [f"special_dimension_subject_mismatch:{dimension}"]
    if request.get("intent") != profile.get("intent"):
        return [], None, [f"special_dimension_intent_mismatch:{dimension}"]
    if profile.get("requires_group_by") and dimension not in (request.get("group_by") or []):
        return [], None, [f"special_dimension_group_by_missing:{dimension}"]
    if profile.get("time_concept") or profile.get("time_grain"):
        when = request.get("time")
        if (not isinstance(when, dict)
                or when.get("concept") != profile.get("time_concept")
                or when.get("grain") != profile.get("time_grain")):
            return [], None, [f"special_dimension_time_mismatch:{dimension}"]

    required = profile.get("required_source_fields")
    outputs = profile.get("output_fields")
    kind = profile.get("kind")
    if (not as_unique_strings(required) or not required
            or not as_unique_strings(outputs) or not outputs):
        return [], None, [f"special_dimension_profile_invalid:{dimension}"]
    missing = sorted(set(required) - available)
    if missing:
        return [], None, [f"special_dimension_source_missing:{dimension}:{','.join(missing)}"]

    if kind == "direct_column":
        valid = all(name in available for name in outputs)
    elif kind == "self_join_role":
        table = profile.get("source_table")
        valid = (profile.get("role") == dimension and isinstance(table, str)
                 and all(name.startswith(dimension + ".")
                         and table + name[len(dimension):] in available
                         for name in outputs))
    elif kind in {"date_bucket", "derived_case", "derived_existence"}:
        valid = outputs == [dimension]
    else:
        valid = False
    if not valid or not isinstance(profile.get("semantics"), dict):
        return [], None, [f"special_dimension_profile_invalid:{dimension}"]

    return outputs[:], {
        "kind": kind,
        "semantics": copy.deepcopy(profile["semantics"]),
        "status": profile.get("status", "pending_business_review"),
    }, []


def projection_from_defaults(request, available, policies):
    """Deriva SOLO de dimensiones solicitadas, métricas y campos de esquema.

    Nunca consulta SQL Gold ni infiere claves por similitud de nombres.
    Una dimensión no autorizada o ambigua bloquea el registro completo.
    """
    principle = policies.get("projection_principle", {})
    if principle.get("decision") != "approved_by_user":
        return [], ["projection_principle_not_approved"]

    dimensions = request.get("dimensions") or []
    group_by = request.get("group_by") or []
    metrics = request.get("metrics") or []
    if not as_unique_strings(dimensions) or not as_unique_strings(group_by):
        return [], ["invalid_dimensions_or_group_by"]
    if not set(group_by).issubset(set(dimensions)):
        return [], ["group_by_not_in_dimensions"]

    # Sólo el caso escalar permite métricas sin proyección de dimensión.
    if not dimensions:
        if (metrics and not group_by
                and request.get("intent") in {"aggregate", "comparison"}
                and not request.get("order_by")):
            return metrics[:], []
        return [], ["output_fields_require_authorized_projection"]

    defaults = policies.get("projection_defaults", {})
    entity_fields = defaults.get("entity_identity_fields", {})
    scalar_fields = defaults.get("scalar_dimension_column", {})
    output_fields = []
    blockers = []
    for dimension in dimensions:
        if dimension in entity_fields:
            configured = entity_fields[dimension]
            if not as_unique_strings(configured) or any("." not in field for field in configured):
                blockers.append(f"invalid_projection_mapping:{dimension}")
                continue
            existing = [field for field in configured if field in available]
            if not existing:
                blockers.append(f"identity_not_in_schema:{dimension}")
            else:
                output_fields.extend(existing)
        elif dimension in scalar_fields:
            column = scalar_fields[dimension]
            if not isinstance(column, str) or not column.isidentifier():
                blockers.append(f"invalid_scalar_dimension_mapping:{dimension}")
                continue
            matches = sorted(field for field in available if field.endswith("." + column))
            if len(matches) == 1:
                output_fields.extend(matches)
            else:
                blockers.append(f"scalar_dimension_not_unique:{dimension}:{len(matches)}")
        elif dimension in defaults.get("special_dimensions", {}):
            special_fields, _, special_errors = resolve_special_dimension(
                dimension, request, available, policies
            )
            if special_errors:
                blockers.extend(special_errors)
            else:
                output_fields.extend(special_fields)
        else:
            blockers.append(f"dimension_policy_missing:{dimension}")

    if blockers:
        return [], blockers
    # Los campos descriptivos conservan el orden de la política; las métricas
    # conservan el orden de la solicitud y no se duplican.
    return list(dict.fromkeys(output_fields + metrics)), []


def migrate(record, metrics, conditions, policies):
    case_id = record["id"]
    condition_approved = conditions.get("status") == "approved"
    policy_approved = policies.get("approval_status") == "approved"
    request = copy.deepcopy(record["request"])
    reasons = []
    review = []
    if not isinstance(request, dict):
        return None, ["request_not_object"], []
    if record.get("metadata", {}).get("contract_version") != "1.0":
        reasons.append("unexpected_contract_version")

    metric_ids = request.get("metrics", [])
    if not as_unique_strings(metric_ids):
        reasons.append("invalid_metrics")
        metric_ids = []
    for metric_id in metric_ids:
        entry = metrics.get(metric_id)
        if not entry:
            reasons.append(f"unknown_metric:{metric_id}")
        elif entry.get("status") == "blocked":
            reasons.append(f"blocked_metric:{metric_id}")
        elif entry.get("status") == "limited":
            if case_id not in policies.get("approved_limited_metric_cases", []):
                review.append(f"limited_metric_requires_usage_review:{metric_id}")
        elif entry.get("status") != "enabled":
            reasons.append(f"unknown_metric_status:{metric_id}")

    subject = request.get("subject", "")
    condition_semantics = {}
    raw_conditions = request.get("conditions") or []
    if not isinstance(raw_conditions, list):
        reasons.append("invalid_conditions")
        raw_conditions = []
    for code in raw_conditions:
        context = (conditions.get("conditions", {}).get(code, {})
                   .get("contexts", {}).get(subject))
        if not context or not isinstance(context.get("meaning"), str):
            reasons.append(f"undefined_condition_context:{code}@{subject}")
        else:
            condition_semantics[code] = context["meaning"]
            if not condition_approved:
                review.append(f"condition_pending_business_approval:{code}@{subject}")
    request["condition_semantics"] = condition_semantics

    output_fields = policies.get("projection_by_case", {}).get(case_id)
    if output_fields is None:
        output_fields, projection_errors = projection_from_defaults(
            request, schema_fields(record.get("db_schema")), policies
        )
        reasons.extend(projection_errors)
    # Roles y dimensiones derivadas requieren descriptor verificable.
    dimension_semantics = {}
    allowed_virtual_fields = set()
    for dimension in request.get("dimensions") or []:
        if dimension not in policies.get("projection_defaults", {}).get("special_dimensions", {}):
            continue
        virtual_fields, semantic_profile, special_errors = resolve_special_dimension(
            dimension, request, schema_fields(record.get("db_schema")), policies
        )
        reasons.extend(special_errors)
        if not special_errors:
            dimension_semantics[dimension] = semantic_profile
            allowed_virtual_fields.update(virtual_fields)
            if semantic_profile["status"] != "approved":
                review.append(f"special_dimension_pending_business_approval:{dimension}")
    request["dimension_semantics"] = dimension_semantics

    if not as_unique_strings(output_fields):
        reasons.append("invalid_output_fields")
        output_fields = []
    for name in output_fields:
        if name in allowed_virtual_fields:
            continue
        if "." not in name and name not in metrics:
            reasons.append(f"output_metric_unknown:{name}")
        elif "." in name and name not in schema_fields(record.get("db_schema")):
            reasons.append(f"output_field_not_in_schema:{name}")
    request["output_fields"] = output_fields

    if request.get("intent") == "comparison":
        proposed_type = policies.get("comparison_by_subject", {}).get(subject)
        if not proposed_type:
            reasons.append("comparison_type_missing")
        elif request.get("comparison") is None:
            request["comparison"] = {"type": proposed_type, "metrics": metric_ids[:]}
            if not policy_approved:
                review.append("comparison_type_pending_business_approval")
        else:
            reasons.append("comparison_already_defined_review_required")

    time_sources, temporal_errors, temporal_reviews = resolve_time_sources(
        record, request, policies
    )
    reasons.extend(temporal_errors)
    review.extend(temporal_reviews)
    if not isinstance(time_sources, list):
        reasons.append("invalid_time_sources")
        time_sources = []
    for item in time_sources:
        if not isinstance(item, dict) or item.get("field") not in schema_fields(record.get("db_schema")):
            reasons.append("time_source_field_invalid_or_missing")
    request["time_sources"] = time_sources

    result_rules = policies.get("result_rules_by_case", {}).get(case_id)
    if result_rules is None:
        result_rules = {}
        evidence = record.get("evidence", "")
        if (isinstance(evidence, str)
                and re.search(r"return 0 when no rows match", evidence, re.I)
                and request.get("intent") == "aggregate"
                and not request.get("group_by") and not request.get("dimensions")):
            result_rules = {"null_by_metric": {m: "zero_when_no_rows" for m in metric_ids}}
            if not policy_approved:
                review.append("null_policy_from_case_evidence_requires_review")
    if not isinstance(result_rules, dict):
        reasons.append("invalid_result_rules")
        result_rules = {}
    request["result_rules"] = result_rules

    # Las reglas originales, evidence, schema y SQL Gold se conservan sin tocar.
    converted = copy.deepcopy(record)
    converted["request"] = request
    converted["metadata"]["contract_version"] = "1.1"
    converted["metadata"]["contract_migration_source"] = "1.0"
    return converted, sorted(set(reasons)), sorted(set(review))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true", help="Crear split derivado solo tras aprobación completa")
    args = parser.parse_args()

    records = read_jsonl(TRAIN)
    metrics = {m["id"]: m for m in load_json(METRICS)}
    conditions = load_json(CONDITIONS)
    policies = load_json(POLICIES)
    ids = [r["id"] for r in records]
    if len(ids) != len(set(ids)) or len(records) != 100:
        raise SystemExit("ERROR: train_100 no tiene 100 IDs unicos; abortado")
    if policies.get("source_scope") != "train_v1.6.3_only":
        raise SystemExit("ERROR: origen no autorizado en politicas")

    outputs = []
    reasons_by_case = {}
    reviews_by_case = {}
    for record in records:
        converted, errors, reviews = migrate(record, metrics, conditions, policies)
        if converted is not None:
            outputs.append(converted)
        if errors:
            reasons_by_case[record["id"]] = errors
        if reviews:
            reviews_by_case[record["id"]] = reviews

    print("=== PREVISUALIZACION CONTRATO JSON v1.1 ===")
    print("Origen:", TRAIN.relative_to(ROOT))
    print("SHA256 fuente:", hashlib.sha256(TRAIN.read_bytes()).hexdigest())
    print("Registros:", len(records))
    print("Con bloqueos de conversion:", len(reasons_by_case))
    print("Con revisiones pendientes:", len(reviews_by_case))
    print("Proyecciones candidatas:", sum(bool(r["request"]["output_fields"]) for r in outputs))
    print("Comparaciones candidatas:", sum(r["request"].get("comparison") is not None for r in outputs))
    print("Fuentes temporales candidatas:", sum(bool(r["request"]["time_sources"]) for r in outputs))
    print("Condiciones enriquecidas:", sum(bool(r["request"]["condition_semantics"]) for r in outputs))
    reasons_counter = Counter(reason for errors in reasons_by_case.values() for reason in errors)
    print("\nBloqueos:")
    for name, count in reasons_counter.most_common():
        print(f"  {count:3} | {name}")
    print("\nPrimeros casos pendientes:")
    for case_id, errors in list(reasons_by_case.items())[:12]:
        print(f"  {case_id}: {', '.join(errors)}")

    approved = (conditions.get("status") == "approved"
                and policies.get("approval_status") == "approved")
    if not args.build:
        print("\nMODO VISTA PREVIA: ningun archivo escrito; no se leyo validation/test ni se uso SQL Gold para entradas")
        return

    if reasons_by_case or reviews_by_case or not approved:
        print("\nBUILD BLOQUEADO: faltan definiciones o aprobacion del negocio.")
        raise SystemExit(2)
    if DEST.exists():
        raise SystemExit(f"ERROR: destino ya existe (no se sobrescribe): {DEST}")
    DEST.parent.mkdir(parents=True, exist_ok=True)
    payload = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in outputs)
    with DEST.open("x", encoding="utf-8") as stream:
        stream.write(payload)
    print("Build completado:", DEST.relative_to(ROOT))


if __name__ == "__main__":
    main()
