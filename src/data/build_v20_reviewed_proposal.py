#!/usr/bin/env python3
"""Fase 2 v2.0: matriz de decisiones, candidatos de contrato, auditoría estructural y propuesta v2.0_reviewed.

NO crea un dataset de entrenamiento: las salidas van a data/candidates/ y audits/ (el entrenador solo
acepta data/processed/). No modifica Gold, staging, validación, test, adaptadores ni reportes previos.
Sin conexión a bases de datos.

  ./venvQLoRA/bin/python src/data/build_v20_reviewed_proposal.py --mode check   # solo resumen
  ./venvQLoRA/bin/python src/data/build_v20_reviewed_proposal.py --mode write   # crea salidas nuevas
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from collections import Counter
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from data.audit_contract_sql_consistency import (  # noqa: E402
    AUDITOR_VERSION, CONDITION_CATALOG, METRICS_CATALOG, POLICIES, PROVENANCE, RAW_GOLD, STAGING, Case,
    load_catalogs, load_gold, load_staging, parse_prompt, read_jsonl,
)
from data.audit_structural_proposals_v20 import audit_proposals  # noqa: E402
from data.canonicalize_v20 import CANONICO, EXCLUIDO, PENDIENTE, Plan, plan_case, sha  # noqa: E402

PROPOSALS = ROOT / "data/candidates/v2.0_structural_review/proposed_20.jsonl"
CANON_CFG = ROOT / "configs/canonical_policies_v2.0.json"
OUT_AUDIT = ROOT / "audits/v2.0_reviewed"
OUT_CONTRACT = ROOT / "data/candidates/v2.0_contract_fixes"
OUT_PROPOSAL = ROOT / "data/candidates/v2.0_reviewed_proposal"
SCRIPTS = [Path(__file__), ROOT / "src/data/canonicalize_v20.py", ROOT / "src/data/audit_contract_sql_consistency.py",
           ROOT / "src/data/audit_structural_proposals_v20.py"]

# Revisión individual P-METRIC (realizada leyendo request, evidence y SQL; no cambia intent ni SUM).
METRIC_REVIEW = {
    "LB-GOLD-0040": "Listado de líneas de una cuenta (dims accounting_account + journal_entry). El SQL devuelve "
                    "debe/haber por línea; la solicitud usa nombres de totales. Opción recomendada: métricas por "
                    "fila catalogadas (p. ej. debe/haber de línea) sin tocar el SQL. Alternativa: agregar por "
                    "asiento (cambio semántico).",
    "LB-GOLD-0089": "Igual que 0040; la evidencia enumera 'debit, credit, date and account identity', lo que "
                    "respalda un listado por línea. Opción recomendada: métricas por fila catalogadas.",
    "LB-GOLD-0093": "Sujeto journal_entry_detail y evidencia 'return all detail line amounts': listado por línea "
                    "inequívoco. Opción recomendada: métricas por fila; el nombre total_* es el defecto.",
    "LB-GOLD-0094": "Evidencia 'List detail lines with debit > 0': listado por línea. Métricas por fila; además "
                    "el filtro usa el nombre físico 'debit'.",
    "LB-GOLD-0095": "Evidencia 'List detail lines with credit > 0': listado por línea. Igual que 0094.",
}


def fhash(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def serialize_request(req: dict) -> str:
    return json.dumps(req, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def rebuild_prompt(prompt: str, old_req: dict, new_req: dict) -> str:
    old = serialize_request(old_req)
    if prompt.count(old) != 2:
        raise RuntimeError("La serialización del request no aparece exactamente dos veces en el prompt")
    return prompt.replace(old, serialize_request(new_req))


VERIFY = {
    "NINGUNO": "No aplica",
    "ESTILO": "AST normalizado idéntico (verificado offline); EX local opcional",
    "ORDEN_PRESENTACION": "AST offline: solo cambia ORDER BY. EX local: multiconjunto idéntico y orden solicitado",
    "ESQUEMA_SALIDA": "AST offline: proyección = subsecuencia. EX local: proyección del original = propuesto",
}


def matrix_row(case: Case, plan: Plan) -> dict:
    pend_business = any(p.negocio for p in plan.pending)
    pdim = any(c.policy == "P-DIM" for c in plan.changes)
    verif = VERIFY[plan.tipo_cambio]
    if plan.pending:
        verif += " | Tras decisión: EX local con escenarios dirigidos (empates, NULL, períodos vacíos, límites)"
    return {
        "id": case.id,
        "estado_auditoria": plan.estado_auditoria,
        "clasificacion_v2": plan.bucket,
        "politicas": ";".join(sorted({c.policy for c in plan.changes} | {p.policy for p in plan.pending})),
        "cambio_propuesto": " | ".join(c.descripcion for c in plan.changes) or "Ninguno",
        "tipo_cambio_aplicado": plan.tipo_cambio,
        "tipo_cambio_pendiente": plan.tipo_potencial,
        "automatico": "SI" if plan.bucket == CANONICO else "NO",
        "depende_aprobacion_catalogo_P-DIM": "SI" if pdim else "NO",
        "requiere_aprobacion_negocio": "SI" if pend_business else "NO",
        "pendientes": " | ".join(f"{p.policy}: {p.motivo} -> {p.opciones}" for p in plan.pending) or "",
        "revision_individual": METRIC_REVIEW.get(case.id, ""),
        "exclusion": plan.exclusion or "",
        "verificacion_equivalencia": verif,
        "invariantes_ast": "OK" if plan.invariantes_ok else f"FALLO:{plan.invariantes_detalle}",
        "sha256_sql_original": sha(plan.sql_original),
        "sha256_sql_propuesto": sha(plan.sql_propuesto),
    }


def contract_order_candidates(cases: list[Case], plans: dict, cat, staging_by_id) -> list[dict]:
    out = []
    import sqlglot
    from data.audit_contract_sql_consistency import arg, top_select
    for c in cases:
        if not plans[c.id].exclusion:
            continue
        ast = sqlglot.parse_one(c.sql, read="postgres")
        sel = top_select(ast)
        keys = arg(sel, "order").expressions
        aliases = {p.alias_or_name: p for p in sel.expressions}
        new_req = json.loads(json.dumps(c.request))
        changes = []
        for i, ob in enumerate(new_req.get("order_by") or []):
            field = ob.get("field")
            if field in (c.request.get("metrics") or []) or field in aliases:
                continue
            key = keys[i].this
            target = None
            for alias, proj in aliases.items():
                inner = proj.this if hasattr(proj, "this") and proj.alias else proj
                if (key.sql() == inner.sql() or (key.name == alias and not getattr(key, "table", None))) \
                        and alias in (c.request.get("metrics") or []):
                    target = alias
            if target is None:
                raise RuntimeError(f"{c.id}: no se pudo derivar el campo de orden de forma única")
            ob["field"] = target
            changes.append({"campo": f"order_by[{i}].field", "antes": field, "despues": target,
                            "justificacion": f"La clave de orden del SQL es la métrica solicitada '{target}'; "
                                             f"'{field}' no existe en metrics/dimensions."})
        st = staging_by_id.get(c.id)
        prompt = st["messages"][0]["content"] if st else None
        fixed = Case(**{**asdict(c), "request": new_req})
        fixed_plan = plan_case(fixed, cat)
        out.append({
            "id_candidato": f"{c.id}-CFIX-01", "id_base": c.id, "estado": "PENDIENTE_REVISION",
            "tipo_cambio": "CONTRATO", "cambios": changes,
            "sha256_request_original": hashlib.sha256(serialize_request(c.request).encode()).hexdigest(),
            "request_candidato": new_req,
            "prompt_candidato": rebuild_prompt(prompt, c.request, new_req) if prompt else None,
            "sql": c.sql, "sha256_sql": sha(c.sql),
            "plan_con_contrato_corregido": {"clasificacion": fixed_plan.bucket,
                                            "pendientes": [p.motivo for p in fixed_plan.pending],
                                            "sql_propuesto": fixed_plan.sql_propuesto},
            "observaciones": ["El SQL no cambia; solo la solicitud.",
                              "Las variantes temporales de la familia requieren la misma corrección."],
        })
    return out


def comparison_drafts(cases, plans, cat, staging_by_id) -> list[dict]:
    pol = json.loads(POLICIES.read_text(encoding="utf-8"))
    by_subject = pol.get("comparison_by_subject", {})
    src_to_metric = {m["source"]: mid for mid, m in cat.metrics.items() if isinstance(m.get("source"), str)}
    out = []
    for c in cases:
        if not any(p.policy == "P-COMP" for p in plans[c.id].pending):
            continue
        metrics = c.request.get("metrics") or []
        computed = [m for m in metrics if (cat.metrics.get(m) or {}).get("aggregation") == "computed"]
        if computed:
            operands = []
            for m in computed:
                srcs = re.findall(r"[a-z_]+\.[a-z_]+", cat.metrics[m]["source"])
                operands += [src_to_metric[s] for s in srcs if src_to_metric.get(s) in metrics]
            operands = list(dict.fromkeys(operands))
        else:
            operands = list(metrics)
        ctype = by_subject.get(c.request.get("subject"))
        new_req = json.loads(json.dumps(c.request))
        new_req["comparison"] = {"metrics": operands, "type": ctype} if ctype and len(operands) >= 2 else None
        st = staging_by_id.get(c.id)
        out.append({
            "id_candidato": f"{c.id}-COMP-01", "id_base": c.id, "estado": "BORRADOR_REVISION_INDIVIDUAL",
            "tipo_cambio": "CONTRATO", "fuente": "comparison_by_subject + metrics_catalog (no SQL Gold, no validación)",
            "tipo_comparacion": ctype, "metricas_comparadas": operands, "metricas_derivadas": computed,
            "resuelto": new_req["comparison"] is not None,
            "request_candidato": new_req,
            "prompt_candidato": rebuild_prompt(st["messages"][0]["content"], c.request, new_req)
            if st and new_req["comparison"] else None,
            "sha256_request_original": hashlib.sha256(serialize_request(c.request).encode()).hexdigest(),
            "decision_abierta": "Vocabulario de 'type': el Gold de entrenamiento nunca usa comparison; lo decide "
                                "el propietario del contrato.",
        })
    return out


def mask_dates(s: str) -> str:
    return re.sub(r"\d{4}-\d{2}-\d{2}", "D", s)


def build(write: bool):
    cat = load_catalogs()
    gold = load_gold()
    staging = load_staging()
    staging_raw = {r["id"]: r for r in read_jsonl(STAGING)}
    gold_plans = {c.id: plan_case(c, cat) for c in gold}
    st_plans = {c.id: plan_case(c, cat) for c in staging}

    # coherencia variante <-> raíz
    variant_issues = []
    for c in staging:
        if c.family != c.id and c.family in gold_plans:
            r, v = gold_plans[c.family], st_plans[c.id]
            same = (r.bucket == v.bucket and [x.policy for x in r.changes] == [x.policy for x in v.changes]
                    and sorted(p.policy for p in r.pending) == sorted(p.policy for p in v.pending)
                    and mask_dates(r.sql_propuesto) == mask_dates(v.sql_propuesto))
            if not same:
                variant_issues.append(c.id)
    for c in staging:  # el Gold dentro del staging debe dar el mismo plan que el crudo
        if c.id in gold_plans and st_plans[c.id].sql_propuesto != gold_plans[c.id].sql_propuesto:
            variant_issues.append(c.id + "(gold_vs_staging)")

    proposals = []
    for r in read_jsonl(PROPOSALS):
        req, ev, sch, _ = parse_prompt(r["messages"][0]["content"])
        proposals.append(Case(r["id"], "proposals_20", r["id"], "propuesta_estructural", req, ev, sch,
                              r["messages"][1]["content"]))
    prop_audit = audit_proposals(proposals, staging, cat)
    contract_c = contract_order_candidates(gold, gold_plans, cat, staging_raw)
    comp_c = comparison_drafts(gold, gold_plans, cat, staging_raw)
    matrix = [matrix_row(c, gold_plans[c.id]) for c in gold]

    gold_buckets = Counter(p.bucket for p in gold_plans.values())
    canon = [p for p in gold_plans.values() if p.bucket == CANONICO]
    summary = {
        "gold_100": {
            "clasificacion": dict(gold_buckets),
            "canonicos_sin_cambio_de_esquema": sum(1 for p in canon if p.tipo_cambio in
                                                   ("NINGUNO", "ESTILO", "ORDEN_PRESENTACION")),
            "canonicos_con_P-DIM (dependen de aprobar el catálogo)": sum(1 for p in canon
                                                                         if p.tipo_cambio == "ESQUEMA_SALIDA"),
            "canonicos_sin_ningun_cambio": sum(1 for p in canon if p.tipo_cambio == "NINGUNO"),
            "pendientes_con_decision_de_negocio": sum(1 for p in gold_plans.values()
                                                      if p.bucket == PENDIENTE and any(x.negocio for x in p.pending)),
            "pendientes_solo_revision_tecnica": sum(1 for p in gold_plans.values()
                                                    if p.bucket == PENDIENTE and not any(x.negocio for x in p.pending)),
            "tipo_cambio_aplicado": dict(Counter(p.tipo_cambio for p in gold_plans.values())),
            "pendientes_por_politica": dict(Counter(x.policy for p in gold_plans.values() for x in p.pending)),
            "invariantes_fallidos": [p.id for p in gold_plans.values() if not p.invariantes_ok],
        },
        "staging_400": {
            "clasificacion": dict(Counter(p.bucket for p in st_plans.values())),
            "por_origen_y_clasificacion": dict(Counter(f"{c.origin}|{st_plans[c.id].bucket}" for c in staging)),
            "variantes_incoherentes_con_raiz": variant_issues,
        },
        "propuestas_20": dict(Counter(r["recomendacion"].split(" ")[0] for r in prop_audit)),
        "candidatos_contrato": [x["id_candidato"] for x in contract_c],
        "borradores_comparacion": {x["id_candidato"]: x["resuelto"] for x in comp_c},
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if variant_issues:
        raise SystemExit("Incoherencias variante/raíz: revisar antes de escribir")
    if not write:
        print("\nModo check: no se escribió nada.")
        return summary

    for d in (OUT_AUDIT, OUT_CONTRACT, OUT_PROPOSAL):
        if d.exists():
            raise SystemExit(f"Ya existe {d.relative_to(ROOT)}: no se sobrescribe")
        d.mkdir(parents=True)

    with (OUT_AUDIT / "decision_matrix_gold100.csv").open("x", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(matrix[0]))
        w.writeheader()
        w.writerows(matrix)
    with (OUT_AUDIT / "structural_proposals_20.json").open("x", encoding="utf-8") as fh:
        json.dump(prop_audit, fh, ensure_ascii=False, indent=2)
    with (OUT_AUDIT / "structural_proposals_20.csv").open("x", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "clasificacion_auditor", "tiene_cte", "pista_cte", "ctes", "recomendacion", "problemas"])
        for r in prop_audit:
            w.writerow([r["id"], r["clasificacion_auditor"], r["tiene_cte"], r["pista_cte"],
                        ";".join(f"{x['cte']}={x['clase']}" for x in r["ctes"]), r["recomendacion"],
                        " | ".join(r["problemas"])])

    def dump(path: Path, rows):
        with path.open("x", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    dump(OUT_CONTRACT / "contract_candidates_0051_0057.jsonl", contract_c)
    dump(OUT_CONTRACT / "comparison_drafts_7.jsonl", comp_c)

    parts = {CANONICO: [], PENDIENTE: [], EXCLUIDO: []}
    eq_plan = []
    for c in staging:
        p = st_plans[c.id]
        raw = staging_raw[c.id]
        final_sql = p.sql_propuesto if p.bucket == CANONICO else p.sql_original
        rec = {"id": c.id, "dialect": raw["dialect"], "contract_version": raw["contract_version"],
               "messages": [raw["messages"][0], {"role": "assistant", "content": final_sql}],
               "trace": {"familia": c.family, "origen": c.origin, "clasificacion": p.bucket,
                         "sha256_sql_original": sha(p.sql_original), "sha256_sql_registro": sha(final_sql),
                         "sql_propuesto_parcial": p.sql_propuesto if p.bucket != CANONICO else None,
                         "cambios": [asdict(x) for x in p.changes], "pendientes": [asdict(x) for x in p.pending],
                         "exclusion": p.exclusion, "certificado": False}}
        parts[p.bucket].append(rec)
        if p.sql_propuesto != p.sql_original and p.invariantes_ok:
            ob = [(o["field"], o.get("direction", "asc")) for o in (c.request.get("order_by") or [])]
            eq_plan.append({"id": c.id, "clasificacion": p.bucket, "tipo_cambio": p.tipo_cambio,
                            "sql_original": p.sql_original, "sql_propuesto": p.sql_propuesto,
                            "order_keys": ob, "schema_text": raw["messages"][0]["content"]})
    structural = []
    for r, a in zip(read_jsonl(PROPOSALS), prop_audit):
        structural.append({**{k: r[k] for k in ("id", "dialect", "contract_version", "messages") if k in r},
                           "trace": {"auditoria": a, "certificado": False,
                                     "sha256_sql": sha(r["messages"][1]["content"])}})
    files = {"canonical_verifiable.jsonl": parts[CANONICO], "pending_approval.jsonl": parts[PENDIENTE],
             "excluded_temporal.jsonl": parts[EXCLUIDO], "structural_pending.jsonl": structural,
             "equivalence_plan.jsonl": eq_plan}
    for name, rows in files.items():
        dump(OUT_PROPOSAL / name, rows)

    manifest = {
        "version": "v2.0_reviewed_PROPUESTA",
        "no_es_dataset_de_entrenamiento": True,
        "motivo": "Ubicado en data/candidates/; el entrenador solo acepta data/processed/. Requiere decisiones "
                  "de negocio y EX en PostgreSQL local antes de materializarse.",
        "auditor_version": AUDITOR_VERSION,
        "entradas_sha256": {str(p.relative_to(ROOT)): fhash(p) for p in
                            (RAW_GOLD, STAGING, PROVENANCE, PROPOSALS, METRICS_CATALOG, CONDITION_CATALOG, POLICIES,
                             CANON_CFG)},
        "scripts_sha256": {str(p.relative_to(ROOT)): fhash(p) for p in SCRIPTS},
        "salidas_sha256": {str(p.relative_to(ROOT)): fhash(p) for d in (OUT_AUDIT, OUT_CONTRACT, OUT_PROPOSAL)
                           for p in sorted(d.iterdir())},
        "conteos": {k: len(v) for k, v in files.items()},
        "resumen": summary,
        "garantias": ["Gold, staging, validación y test sin modificar", "Sin conexión a bases de datos",
                      "Ningún registro marcado como certificado"],
    }
    with (OUT_PROPOSAL / "manifest.json").open("x", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    print("\nSalidas escritas en:", ", ".join(str(d.relative_to(ROOT)) for d in (OUT_AUDIT, OUT_CONTRACT,
                                                                                    OUT_PROPOSAL)))
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--mode", choices=("check", "write"), default="check")
    build(p.parse_args().mode == "write")


if __name__ == "__main__":
    main()
