#!/usr/bin/env python3
"""Comparacion funcional preliminar de saldo_cuenta, octubre 2026.

Lee Neon con el usuario existente, en transacciones READ ONLY y con timeout.
NO escribe/crea/actualiza nada en ERP ni PostgreSQL. No registra SQL, importes,
cuentas, prompts ni credenciales. NO constituye benchmark EX/TS/VES oficial.
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import re
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

SOURCE = ROOT / "data/processed/v1.8.3_saldo_contract/train_xiyansql.jsonl"
REPORT = ROOT / "outputs/metrics/xiyansql_saldo_oct2026_ex_comparacion_4.json"
ADAPTERS = {
    "v17": ROOT / "outputs/adapters/xiyansql_v17_json_v10_balanced_full",
    "v183": ROOT / "outputs/adapters/xiyansql_v183_saldo_warmstart_full",
}
OLD_EVIDENCE = "Group debit and credit by account and account type; do not derive account balance."
NEW_EVIDENCE = (
    OLD_EVIDENCE +
    " Return only account_code, account_type, total_debit, total_credit;"
    " omit ORDER BY unless requested."
)
START, END = "2026-10-01", "2026-11-01"
EXPECTED_TABLES = {"journal_entry_detail", "journal_entry", "accounting_account"}
COLUMNS = {
    "journal_entry_detail": {"id", "entry_id", "account_id", "debit", "credit"},
    "journal_entry": {"id", "entry_date", "status"},
    "accounting_account": {"id", "code", "type", "name"},
}
OUTPUT_COLS = {"account_code", "account_type", "total_debit", "total_credit"}


def check_files():
    assert SOURCE.is_file(), f"Falta dataset: {SOURCE}"
    assert all((p / "adapter_config.json").is_file() for p in ADAPTERS.values()), "Falta un adaptador"
    assert not REPORT.exists(), f"Reporte existente; no se sobrescribira: {REPORT}"
    records = [json.loads(s) for s in SOURCE.read_text(encoding="utf-8").splitlines() if s.strip()]
    original = next(r for r in records if r["id"] == "LB-V183-SALDO-CONTRATO-01-01")
    prompt = next(m["content"] for m in original["messages"] if m["role"] == "user")
    gold = next(m["content"] for m in original["messages"] if m["role"] == "assistant")
    assert prompt.count(OLD_EVIDENCE) == 1
    for value, repeats in [('"value":"1011"', 2), ("2026-01-01", 2), ("2026-02-01", 2)]:
        assert prompt.count(value) == repeats, f"Plantilla de prompt inesperada: {value}"
    for value in ("'1011'", "2026-01-01", "2026-02-01"):
        assert gold.count(value) == 1, f"Plantilla SQL Gold inesperada: {value}"
    return prompt, gold


def make_case(template, gold_template, code, index):
    code = str(code)
    # code procede de la BD, pero se escapa para construir cadenas SQL de manera segura.
    lit = "'" + code.replace("'", "''") + "'"
    prompt = (template.replace('"value":"1011"', '"value":' + json.dumps(code, ensure_ascii=False))
              .replace("2026-01-01", START).replace("2026-02-01", END)
              .replace(OLD_EVIDENCE, NEW_EVIDENCE, 1))
    gold = (gold_template.replace("'1011'", lit)
            .replace("2026-01-01", START).replace("2026-02-01", END))
    return {"id": f"OCT-2026-{index:02d}", "prompt": prompt, "gold": gold, "code": code}


def connect():
    import psycopg
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    url = os.getenv("DATABASE_URL_READONLY")
    if not url:
        raise RuntimeError("Falta DATABASE_URL_READONLY en .env")
    return psycopg.connect(url, connect_timeout=10, autocommit=True)


def ro(cur):
    cur.execute("SET TRANSACTION READ ONLY")
    cur.execute("SET LOCAL statement_timeout = '5s'")
    cur.execute("SHOW transaction_read_only")
    assert cur.fetchone()[0] == "on", "La transaccion no es de solo lectura"


def candidate_accounts():
    # No devuelve numeros ni importes al terminal; solo se usan en memoria.
    with connect() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                ro(cur)
                cur.execute("""
                    SELECT aa.code, aa.type
                    FROM accounting_account aa
                    JOIN journal_entry_detail jed ON jed.account_id = aa.id
                    JOIN journal_entry je ON je.id = jed.entry_id
                    WHERE je.status IS TRUE
                      AND je.entry_date >= DATE '2026-10-01'
                      AND je.entry_date < DATE '2026-11-01'
                      AND aa.code IS NOT NULL AND aa.type IS NOT NULL
                    GROUP BY aa.code, aa.type
                    HAVING COUNT(DISTINCT aa.id) = 1
                    ORDER BY aa.type, aa.code
                """)
                raw = cur.fetchall()
    selected = []
    seen_types = set()
    for code, typ in raw:
        key = str(typ).strip().casefold()
        if key not in seen_types:
            selected.append(str(code))
            seen_types.add(key)
        if len(selected) == 4:
            break
    for code, _ in raw:
        if len(selected) == 4:
            break
        if str(code) not in selected:
            selected.append(str(code))
    if len(selected) < 4:
        raise RuntimeError("No hay cuatro cuentas con movimientos y codigos unicos para octubre")
    return selected


def extract_sql(decoded):
    text = decoded.strip()
    fenced = re.search(r"```(?:sql)?\s*(.*?)```", text, flags=re.I | re.S)
    if fenced:
        text = fenced.group(1).strip()
    else:
        text = re.sub(r"^```sql\s*", "", text, flags=re.I).split("```")[0].strip()
    if text.upper().startswith("SQL:"):
        text = text[4:].strip()
    if ";" in text:
        text = text.split(";")[0].strip() + ";"
    return text


def safe_query(text, code):
    """Bloquea SQL que no cumpla estrictamente el contrato antes de ejecutarlo.
    Aplica P-4 (status true) igualmente al Gold y a la prediccion.
    """
    import sqlglot
    from sqlglot import exp
    try:
        parsed = sqlglot.parse(text, read="postgres", error_level="RAISE")
        if len(parsed) != 1 or not isinstance(parsed[0], exp.Select):
            return None, "sentencia_no_permitida"
        tree = parsed[0]
        if tree.find(exp.CTE, exp.Subquery, exp.Union, exp.Window, exp.Exists, exp.Coalesce):
            return None, "estructura_no_permitida"
        source = tree.args.get("from_")
        if not source or not isinstance(source.this, exp.Table) or source.this.name != "journal_entry_detail":
            return None, "fuente_no_permitida"
        tables = list(tree.find_all(exp.Table))
        if len(tables) != 3 or {t.name for t in tables} != EXPECTED_TABLES:
            return None, "tablas_fuera_contrato"
        aliases = {t.alias_or_name: t.name for t in tables}
        if len(aliases) != 3:
            return None, "alias_duplicado"
        joins = tree.args.get("joins") or []
        if len(joins) != 2 or any(j.side or j.kind not in ("", "INNER") or not j.args.get("on") for j in joins):
            return None, "join_no_permitido"
        for fn in tree.find_all(exp.Func):
            if not isinstance(fn, (exp.Sum, exp.Cast, exp.And)):
                return None, "funcion_no_permitida"
        for col in tree.find_all(exp.Column):
            if col.table:
                if col.table not in aliases or col.name not in COLUMNS[aliases[col.table]]:
                    return None, "columna_fuera_contrato"
            elif col.name not in OUTPUT_COLS:
                return None, "columna_sin_alias"
        projections = {proj.alias_or_name for proj in tree.expressions}
        if not OUTPUT_COLS.issubset(projections):
            return None, "proyeccion_incompleta"
        w = tree.args.get("where")
        if not w:
            return None, "sin_filtros"
        a = next(t.alias_or_name for t in tables if t.name == "accounting_account")
        j = next(t.alias_or_name for t in tables if t.name == "journal_entry")
        eq_account = any(
            isinstance(e.left, exp.Column) and e.left.table == a and e.left.name == "code"
            and isinstance(e.right, exp.Literal) and e.right.is_string and str(e.right.this) == code
            for e in w.find_all(exp.EQ)
        )
        def has_bound(cls, date):
            return any(
                isinstance(x.left, exp.Column) and x.left.table == j and x.left.name == "entry_date"
                and date in x.right.sql(dialect="postgres")
                for x in w.find_all(cls)
            )
        if not (eq_account and has_bound(exp.GTE, START) and has_bound(exp.LT, END)):
            return None, "filtros_fuera_de_periodo"
        if tree.args.get("limit") or tree.args.get("offset"):
            return None, "limit_offset_no_permitido"
        if not tree.args.get("group"):
            return None, "sin_group_by"
        tree = tree.where(exp.Is(this=exp.column("status", table=j), expression=exp.true()))
        return tree.sql(dialect="postgres"), "ok"
    except Exception:
        return None, "parse_o_contrato_invalido"


def normalized_result(cur, statement):
    cur.execute(statement)
    if not cur.description:
        return None
    names = [d.name for d in cur.description]
    if len(names) != len(set(names)) or not OUTPUT_COLS.issubset(names):
        return None
    rows = cur.fetchmany(2)
    if len(rows) != 1:
        return None
    d = dict(zip(names, rows[0]))
    if any(d[key] is None for key in OUTPUT_COLS):
        return None
    return (str(d["account_code"]), str(d["account_type"]).strip().casefold(),
            Decimal(str(d["total_debit"])), Decimal(str(d["total_credit"])))


def load_predict(adapter, cases):
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, BitsAndBytesConfig
    from dotenv import load_dotenv
    from data.prepare_training_data import tokenizer, MODEL_ID

    load_dotenv(ROOT / ".env")
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise RuntimeError("CUDA BF16 no disponible")
    quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                              bnb_4bit_use_double_quant=True, bnb_4bit_compute_dtype=torch.bfloat16)
    args = dict(local_files_only=True, quantization_config=quant,
                device_map={"": 0}, dtype=torch.bfloat16, low_cpu_mem_usage=True)
    if os.getenv("HF_HUB_CACHE"):
        args["cache_dir"] = os.environ["HF_HUB_CACHE"]
    print("Cargando adaptador", adapter, "solo inferencia...", flush=True)
    base = AutoModelForCausalLM.from_pretrained(MODEL_ID, **args)
    model = PeftModel.from_pretrained(base, str(ADAPTERS[adapter]), is_trainable=False)
    model.eval()
    preds = []
    for idx, case in enumerate(cases, 1):
        inputs = tokenizer.apply_chat_template(
            [{"role": "user", "content": case["prompt"]}], tokenize=True,
            add_generation_prompt=True, return_tensors="pt").to("cuda:0")
        with torch.inference_mode():
            generated = model.generate(**inputs, do_sample=False,
                                       max_new_tokens=256, pad_token_id=tokenizer.pad_token_id,
                                       eos_token_id=tokenizer.eos_token_id)
        pred = tokenizer.decode(generated[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True)
        preds.append(extract_sql(pred))
        print(f"  {adapter} caso {idx}/{len(cases)} generado", flush=True)
        del generated, inputs
    del model, base
    gc.collect()
    torch.cuda.empty_cache()
    return preds


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["check", "run"], default="check")
    args = parser.parse_args()
    template, gold_template = check_files()
    if args.mode == "check":
        print("PRECHECK OK | dos adaptadores | octubre 2026 | solo lectura | sin ERP")
        print("No se accedio a PostgreSQL ni GPU. Para ejecutar: --mode run")
        return

    codes = candidate_accounts()
    cases = [make_case(template, gold_template, c, i) for i, c in enumerate(codes, 1)]
    print("Octubre 2026: cuatro cuentas elegidas con movimientos; codigos no mostrados")
    for case in cases:
        consulta, causa = safe_query(case["gold"], case["code"])
        if consulta is None:
            raise RuntimeError("Gold rechazado antes de GPU: " + causa)
    print("Gold 4/4: prevalidacion OK", flush=True)
    predictions = {name: load_predict(name, cases) for name in ADAPTERS}

    summary = {
        "scope": "Prueba funcional preliminar de 4 cuentas de octubre 2026; NO EX oficial ni TS/VES",
        "period": "2026-10",
        "cases": 4,
        "generated_under": "prompt compacto; inferencia greedy",
        "policy": "P-4 aplicada a Gold y prediccion; validacion estricta read-only",
        "results": {},
    }
    with connect() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                # Fijar aislamiento antes de cualquier SELECT en esta transaccion.
                cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                ro(cur)
                for name, items in predictions.items():
                    n_ok, n_blocked, n_wrong, results = 0, 0, 0, []
                    for case, pred in zip(cases, items):
                        gold_sql, cause_gold = safe_query(case["gold"], case["code"])
                        if gold_sql is None:
                            raise RuntimeError("SQL de referencia fuera del contrato: " + cause_gold)
                        gold_result = normalized_result(cur, gold_sql)
                        if gold_result is None:
                            raise RuntimeError("Gold sin exactamente una fila contable completa; no evaluable")
                        predicted_sql, reason = safe_query(pred, case["code"])
                        if predicted_sql is None:
                            state = "BLOCKED"
                            n_blocked += 1
                        else:
                            try:
                                got = normalized_result(cur, predicted_sql)
                                state = "PASS" if got == gold_result else "FAIL"
                                if state == "PASS": n_ok += 1
                                else: n_wrong += 1
                            except Exception:
                                # Con statement_timeout, la transaccion puede quedar abortada:
                                # abortar con mensaje claro en vez de certificar resultados.
                                raise RuntimeError("Error al ejecutar una prediccion; evaluacion detenida")
                            reason = "coincide" if state == "PASS" else "resultado_diferente"
                        results.append({"id": case["id"], "status": state, "reason": reason})
                        print(name, case["id"], state, flush=True)
                    summary["results"][name] = {"pass": n_ok, "blocked": n_blocked,
                                               "fail": n_wrong, "cases": results}
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("=== RESULTADO FUNCIONAL PRELIMINAR ===")
    for name, result in summary["results"].items():
        print(f"{name}: {result['pass']}/4 correctos; {result['blocked']} bloqueados; {result['fail']} distintos")
    print("Solo lectura. No se guardaron SQL, codigos de cuenta, filas, importes ni credenciales.")
    print("Reporte:", REPORT)
    print("No es la metrica EX oficial: hace falta un benchmark Gold independiente mas amplio.")


if __name__ == "__main__":
    main()
