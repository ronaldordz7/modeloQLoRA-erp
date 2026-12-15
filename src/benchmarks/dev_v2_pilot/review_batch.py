#!/usr/bin/env python3
"""Lote de revisión ciega de 5 casos (lote1) a partir de blind_package_v1. Solo prepara y comprueba; nunca certifica.

  ./venvQLoRA/bin/python src/benchmarks/dev_v2_pilot/review_batch.py --step build
      -> data/candidates/dev_v2_pilot/review_batches/lote1/{BDEV2-*/paquete.json, plantilla_envio_lote1.jsonl,
         INSTRUCCIONES_REVISOR_PILOTO.md, manifest_lote1.json, lote1.tgz}
  ./venvQLoRA/bin/python src/benchmarks/dev_v2_pilot/review_batch.py --step entrega --revisor "<nombre>" --medio "<medio>"
      -> anexa la entrega real (quién, cuándo, hash del tgz) a registro_entregas.jsonl. Lo ejecuta el RESPONSABLE.
  ./venvQLoRA/bin/python src/benchmarks/dev_v2_pilot/review_batch.py --step precheck --submission R.jsonl
      -> valida el envío (5 ids, campos, declaración, ≥2 escenarios, ≥3 en 0001/0009) antes de review_import.py.

  Con --lote piloto20 los tres pasos operan sobre los 20 casos (review_batches/piloto20/, piloto20.tgz,
  plantilla_envio_piloto20.jsonl, manifest_piloto20.json). Sin --lote se usa lote1, como antes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tarfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

PILOT = ROOT / "data/candidates/dev_v2_pilot"
BLIND = PILOT / "blind_package_v1"
LOTE = PILOT / "review_batches/lote1"
IDS = ["BDEV2-0001", "BDEV2-0009", "BDEV2-0006", "BDEV2-0014", "BDEV2-0018"]
# Lotes disponibles (--lote). lote1 (5 casos) se conserva tal cual; piloto20 = los 20 casos del piloto en un envío.
LOTES = {"lote1": IDS, "piloto20": [f"BDEV2-{i:04d}" for i in range(1, 21)]}
HAVING_CASES = {"BDEV2-0001", "BDEV2-0009"}


def use_lote(name: str):
    """Fija LOTE/IDS del módulo para el lote pedido (lote1 por defecto, como antes)."""
    global LOTE, IDS
    if name not in LOTES:
        raise SystemExit(f"Lote desconocido: {name}. Opciones: {sorted(LOTES)}")
    LOTE, IDS = PILOT / "review_batches" / name, LOTES[name]
DOC = ROOT / "docs/benchmarks/INSTRUCCIONES_REVISOR_PILOTO.md"


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _strings(obj) -> set[str]:
    if isinstance(obj, dict):
        return set().union(*(_strings(v) for v in obj.values())) if obj else set()
    if isinstance(obj, list):
        return set().union(*(_strings(v) for v in obj)) if obj else set()
    return {obj} if isinstance(obj, str) else set()


def leak_findings(text: str, allowed: str) -> list[str]:
    """Fragmentos del Gold (30 caracteres) o literales de fixtures/resultados del autor (≥6 caracteres) presentes en el
    texto entregable y ausentes de los paquetes ciegos (cuyo texto ya se auditó en la fase 6)."""
    out = []
    for l in (PILOT / "pilot_20.jsonl").read_text(encoding="utf-8").splitlines():
        if not l.strip():
            continue
        g = json.loads(l)
        s_ = g["sql"]
        if any(s_[i:i + 30] in text for i in range(0, max(1, len(s_) - 30), 10)):
            out.append(f"fragmento SQL Gold de {g['id']}")
    secret = _strings(json.loads((PILOT / "pilot_20_fixtures.json").read_text(encoding="utf-8")))
    for tok in sorted(t for t in secret if len(t) >= 6 and t in text and t not in allowed):
        out.append(f"literal de fixture: {tok[:12]}…")
    return out


def build():
    blind_man = json.loads((BLIND / "manifest.json").read_text(encoding="utf-8"))["sha256"]
    if LOTE.exists():
        raise SystemExit(f"{LOTE.relative_to(ROOT)} ya existe; no se sobrescribe")
    LOTE.mkdir(parents=True)
    template = []
    for cid in IDS:
        src = BLIND / cid / "paquete.json"
        if sha(src) != blind_man[f"{cid}/paquete.json"]:
            raise SystemExit(f"{cid}: el paquete ciego no coincide con su manifiesto")
        (LOTE / cid).mkdir()
        shutil.copy2(src, LOTE / cid / "paquete.json")
        pk = json.loads(src.read_text(encoding="utf-8"))
        n_esc = 3 if cid in HAVING_CASES else 2
        template.append({**pk["plantilla_respuesta"], "id": cid, "revisor": "", "revisor_humano_independiente": True,
                         "declaracion_independencia": "No he visto el SQL Gold, fixtures ni resultados del autor",
                         "_minimo_escenarios": n_esc})
    (LOTE / f"plantilla_envio_{LOTE.name}.jsonl").write_text(
        "".join(json.dumps(t, ensure_ascii=False) + "\n" for t in template), encoding="utf-8")
    shutil.copy2(DOC, LOTE / DOC.name)
    deliverable = sorted(p for p in LOTE.rglob("*") if p.is_file())
    allowed = "".join((LOTE / cid / "paquete.json").read_text(encoding="utf-8") for cid in IDS)
    leaks = {str(p.relative_to(LOTE)): f for p in deliverable
             if (f := leak_findings(p.read_text(encoding="utf-8"), allowed))}
    if leaks:
        shutil.rmtree(LOTE)
        raise SystemExit(f"Fuga detectada, lote eliminado: {leaks}")
    files = {str(p.relative_to(LOTE)): sha(p) for p in deliverable}
    tgz = LOTE / f"{LOTE.name}.tgz"
    with tarfile.open(tgz, "w:gz") as tf:
        for rel in sorted(files):
            tf.add(LOTE / rel, arcname=f"{LOTE.name}/{rel}")
    man = {"lote": LOTE.name, "casos": IDS, "creado_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "fuente": "blind_package_v1 (hashes verificados)", "comprobacion_fugas": "0 fragmentos Gold, 0 literales de fixtures",
           "sha256": files, "tgz_sha256": sha(tgz), "revisor": "PENDIENTE (no asignado)",
           "excluye": ["SQL Gold", "fixtures del autor", "resultados esperados del autor"]}
    with (LOTE / f"manifest_{LOTE.name}.json").open("x", encoding="utf-8") as fh:
        json.dump(man, fh, ensure_ascii=False, indent=2)
    print(json.dumps({k: man[k] for k in ("casos", "comprobacion_fugas", "tgz_sha256")}, ensure_ascii=False, indent=1))


def entrega(revisor: str, medio: str):
    man = json.loads((LOTE / f"manifest_{LOTE.name}.json").read_text(encoding="utf-8"))
    if sha(LOTE / f"{LOTE.name}.tgz") != man["tgz_sha256"]:
        raise SystemExit(f"{LOTE.name}.tgz no coincide con el manifiesto")
    rec = {"fecha_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "revisor": revisor, "medio": medio,
           "tgz_sha256": man["tgz_sha256"], "registrado_por": "responsable del proyecto (ejecución manual)"}
    with (LOTE / "registro_entregas.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(rec)


def precheck(path: Path) -> list[str]:
    from benchmarks.dev_v2_pilot.review_import import validate_submission
    from benchmarks.dev_v2_pilot.run_pilot import union_schema
    tables, _ = union_schema()
    subs = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    errs = []
    got = [s.get("id") for s in subs]
    if sorted(got) != sorted(IDS):
        errs.append(f"ids del envío {got} != {LOTE.name} {IDS}")
    for s in subs:
        errs += [f"{s.get('id')}: {e}" for e in validate_submission(s, set(IDS), tables)]
        n_min = 3 if s.get("id") in HAVING_CASES else 2
        esc = s.get("escenarios") or []
        if len(esc) < n_min:
            errs.append(f"{s.get('id')}: {len(esc)} escenarios < {n_min}")
        if not any((e.get("esperado") or {}).get("filas") for e in esc):
            errs.append(f"{s.get('id')}: ningún escenario con filas esperadas")
    return errs


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--step", choices=("build", "entrega", "precheck"), required=True)
    ap.add_argument("--revisor")
    ap.add_argument("--medio")
    ap.add_argument("--submission", type=Path)
    ap.add_argument("--lote", default="lote1", choices=sorted(LOTES))
    a = ap.parse_args()
    use_lote(a.lote)
    if a.step == "build":
        build()
    elif a.step == "entrega":
        if not a.revisor or not a.medio:
            raise SystemExit("--revisor y --medio son obligatorios")
        entrega(a.revisor, a.medio)
    else:
        errs = precheck(a.submission)
        print("\n".join(errs) if errs else "Envío válido para review_import.py")
        sys.exit(1 if errs else 0)


if __name__ == "__main__":
    main()
