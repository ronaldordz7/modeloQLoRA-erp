"""Paquete de evaluación independiente v2.1 (NO_CERTIFICADO). Caso SINTÉTICO propio del test (año 2033), solo para
probar el validador: no es un caso de evaluación. Sin GPU."""
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from benchmarks import independent_v21 as ind  # noqa: E402
from test_evaluate_dev_v2 import DSN, pg  # noqa: E402

GOLD = ("SELECT s.id AS supplier_id, s.business_name, COUNT(pi.id) AS invoice_count FROM supplier AS s JOIN "
        "purchase_invoice AS pi ON pi.supplier_id = s.id WHERE pi.issued_at >= DATE '2033-01-01' AND pi.issued_at < "
        "DATE '2033-02-01' GROUP BY s.id, s.business_name;")
CASE = {
    "id": "IND21-01", "categoria": "AGREGACION", "pregunta": "¿Cuántas facturas emitió cada proveedor en enero de 2033?",
    "request": {"comparison": None, "conditions": [], "dimensions": ["supplier"], "domain": "purchases", "filters": [],
                "group_by": ["supplier"], "intent": "aggregate", "limit": None, "metrics": ["invoice_count"],
                "order_by": [], "subject": "purchase_invoice",
                "time": {"concept": "purchase_invoice_date", "start": "2033-01-01", "end_exclusive": "2033-02-01",
                         "grain": None}},
    "evidence": "An invoice is a row of purchase_invoice dated by purchase_invoice.issued_at.",
    "sql_gold": GOLD, "salida": ["supplier_id", "business_name", "invoice_count"],
    "tablas_esperadas": ["purchase_invoice", "supplier"],
    "escenarios": [
        {"nombre": "bordes", "tipos": ["LIMITE_FECHAS"],
         "datos": {"supplier": [{"id": 1, "business_name": "Alfa"}],
                   "purchase_invoice": [{"id": 1, "supplier_id": 1, "issued_at": "2033-01-01"},
                                        {"id": 2, "supplier_id": 1, "issued_at": "2033-02-01"},
                                        {"id": 3, "supplier_id": 1, "issued_at": "2032-12-31"}]},
         "esperado": [[1, "Alfa", 1]]},
        {"nombre": "join", "tipos": ["ERROR_JOIN"],
         "datos": {"supplier": [{"id": 1, "business_name": "Alfa"}, {"id": 2, "business_name": "Beta"}],
                   "purchase_invoice": [{"id": 2, "supplier_id": 1, "issued_at": "2033-01-10"}]},
         "esperado": [[1, "Alfa", 1]]}],
    "errores_habituales": [
        {"tipo": "LIMITE_FECHAS", "descripcion": "incluye el fin", "sql": GOLD.replace("pi.issued_at < ", "pi.issued_at <= ")},
        {"tipo": "ERROR_JOIN", "descripcion": "une por id", "sql": GOLD.replace("pi.supplier_id = s.id", "pi.id = s.id")}],
}
DECL = {"declaracion": True, "autor": "X", "verificado_por": "Y", "fecha": "2026-11-09", "texto": ind.DECLARATION}


def test_package_material_contains_no_sql():
    for obj in (ind.vocabulary(), ind.template(), ind.coverage()):
        txt = json.dumps(obj, ensure_ascii=False)
        assert " FROM " not in txt and " JOIN " not in txt and "GROUP BY" not in txt
    eval_sql = [r["sql"] for r in ind.rows(ind.EVAL30)]
    voc = json.dumps(ind.vocabulary(), ensure_ascii=False)
    assert not any(s[:60] in voc for s in eval_sql)
    assert "SELECT" not in ind.INSTRUCTIONS.read_text(encoding="utf-8").replace("`SELECT`", "")


def test_build_preregisters_system_and_never_overwrites(tmp_path, monkeypatch):
    monkeypatch.setattr(ind, "PACKAGE", tmp_path / "paquete")
    monkeypatch.setattr(ind, "SYSTEM_LOCK", tmp_path / "sistema.json")
    monkeypatch.setattr(ind, "PREREG_V2", tmp_path / "sin_prereg_v2.json")  # aislado del pre-registro v2 real
    ind.step_build()
    files = {p.name for p in (tmp_path / "paquete").iterdir()}
    assert files == {"esquema_los_betos.mschema.txt", "vocabulario_contrato.json", "plantilla_caso.json",
                     "cobertura_requerida.json", ind.INSTRUCTIONS.name, "MANIFIESTO_PAQUETE.json"}
    lock = json.loads((tmp_path / "sistema.json").read_text(encoding="utf-8"))
    assert lock["sha256"] == ind.system_hashes() and lock["certificacion"] == "NO_CERTIFICADA"
    assert lock["sha256"]["planificador_r3"] == lock["planificador_r3_sha256_registrado"]
    assert ind.step_check_system() == lock["sha256"]
    with pytest.raises(SystemExit, match="no se sobrescriben"):
        ind.step_build()
    lock["sha256"]["planificador_r3"] = "0" * 64
    (tmp_path / "sistema.json").write_text(json.dumps(lock), encoding="utf-8")
    with pytest.raises(SystemExit, match="planificador_r3"):
        ind.step_check_system()


def stub_cases(n_per_cat=(5, 4, 4, 4)):
    out = []
    for cat, n in zip(ind.CATEGORIES, n_per_cat):
        for _ in range(n):
            out.append({"id": f"IND21-{len(out) + 1:02d}", "categoria": cat,
                        "escenarios": [{"tipos": list(ind.SCENARIO_TYPES)}]})
    return out


def test_package_level_checks():
    assert ind.check_package(stub_cases(), DECL) == []
    assert any("declaración" in p for p in ind.check_package(stub_cases(), None))
    assert any("declaración" in p for p in ind.check_package(stub_cases(), {**DECL, "texto": "otro"}))
    assert any("15–20" in p for p in ind.check_package(stub_cases((6, 5, 5, 5)), DECL))  # 21
    assert any("DOS_RUTAS" in p for p in ind.check_package(stub_cases((3, 5, 5, 4)), DECL))
    few = stub_cases()
    for c in few[:14]:
        c["escenarios"] = [{"tipos": ["ERROR_JOIN"]}]
    assert any("DUPLICACION_IMPORTES" in p for p in ind.check_package(few, DECL))


def test_freeze_requires_reviewer_and_never_overwrites(tmp_path, monkeypatch):
    monkeypatch.setattr(ind, "FROZEN", tmp_path / "congelado")
    with pytest.raises(SystemExit, match="revisado-por"):
        ind.step_freeze(tmp_path / "x.jsonl", "")
    (tmp_path / "congelado").mkdir()
    with pytest.raises(SystemExit, match="no se sobrescribe"):
        ind.step_freeze(tmp_path / "x.jsonl", "R")


@pytest.fixture(scope="module")
def schema():
    from benchmarks.dev_v2_pilot.run_pilot import union_schema
    return union_schema()


@pg
def test_validate_case_accepts_good_case_and_builds_evaluable_record(schema):
    from evaluation import evaluate_dev_v2 as ev
    with ev.IsolatedExecutor(DSN) as ex:
        why, out = ind.validate_case(ex, CASE, *schema, {})
    assert why == [], why
    r = out["record"]
    assert r["evidence"].endswith("Output columns, in this order: supplier_id, business_name, invoice_count.")
    assert r["certificacion"] == "NO_CERTIFICADA" and r["alcance_planificador_r3"] == "SIN_CAMBIO"
    assert "〖用户问题〗" in r["prompt"] and GOLD not in r["prompt"]
    assert [s["tipos"] for s in out["fixtures"]] == [["LIMITE_FECHAS"], ["ERROR_JOIN"]]


@pg
@pytest.mark.parametrize("mutate, msg", [
    (lambda c: c["escenarios"][0].update(esperado=[[1, "Alfa", 2]]), "resultado esperado calculado a mano"),
    (lambda c: c["errores_habituales"][1].update(sql=GOLD.replace("COUNT(pi.id)", "COUNT(*)")), "no se distinguen"),
    (lambda c: c["errores_habituales"][0].update(tipo="DUPLICACION_IMPORTES"), "no se distinguen"),
    (lambda c: c.update(tablas_esperadas=["supplier"]), "tablas_esperadas"),
    (lambda c: c.update(categoria="DOS_RUTAS"), "cuatro tipos"),
    (lambda c: c.update(evidence=c["evidence"] + " Output columns, in this order: a."), "lista de salida"),
    (lambda c: c["request"].pop("limit"), "claves"),
])
def test_validate_case_rejects_defects(schema, mutate, msg):
    from evaluation import evaluate_dev_v2 as ev
    bad = copy.deepcopy(CASE)
    mutate(bad)
    with ev.IsolatedExecutor(DSN) as ex:
        why, _ = ind.validate_case(ex, bad, *schema, {})
    assert any(msg in w for w in why), why


@pg
def test_validate_case_rejects_similarity_with_previous_material(schema):
    from data.leakage_audit_v20 import keys
    from evaluation import evaluate_dev_v2 as ev
    k = keys(CASE["request"], GOLD)
    with ev.IsolatedExecutor(DSN) as ex:
        why, _ = ind.validate_case(ex, CASE, *schema, {"esqueleto": {k["esqueleto"]}})
    assert any("material anterior" in w for w in why) and not any(GOLD in w for w in why)


# =========================================================================== perfil v2 (60 casos por dificultad)

@pytest.fixture(scope="module")
def tables(schema):
    return schema[0]


def test_v2_difficulty_is_checked_on_the_gold_structure(tables):
    basic = "SELECT s.id, s.business_name FROM supplier AS s WHERE s.business_name LIKE 'A%' ORDER BY s.id;"
    st, used = ind.structures(basic, tables)
    assert {"WHERE", "ORDER_LIMIT"} <= st and ind.difficulty_ok("BASICA", st, used)
    st, used = ind.structures(GOLD, tables)
    assert {"JOIN", "AGREGACION", "GROUP_BY", "FECHAS"} <= st
    assert ind.difficulty_ok("INTERMEDIA", st, used) and not ind.difficulty_ok("BASICA", st, used)
    adv = ("WITH t AS (SELECT pi.supplier_id, SUM(pi.total_amount) AS x FROM purchase_invoice AS pi GROUP BY 1) "
           "SELECT s.id FROM supplier AS s WHERE EXISTS (SELECT 1 FROM t WHERE t.supplier_id = s.id);")
    st, used = ind.structures(adv, tables)
    assert {"CTE", "EXISTS"} <= st and ind.difficulty_ok("AVANZADA", st, used)
    assert not ind.difficulty_ok("INTERMEDIA", st, used)
    hier = ("SELECT c.code, p.code FROM accounting_account AS c JOIN accounting_account AS p ON p.id = c.parent_id;")
    st, used = ind.structures(hier, tables)
    assert "JERARQUIA" in st and ind.difficulty_ok("AVANZADA", st, used) and not ind.difficulty_ok("BASICA", st, used)


def test_v2_package_level_checks(tables):
    cases = [{**CASE, "id": f"IND60-{i:02d}", "categoria": "INTERMEDIA"} for i in range(1, 11)]
    p = ind.check_package(cases, DECL, "v2", tables)
    assert any("se esperan 60 casos" in x for x in p) and any("BASICA: 0 casos" in x for x in p)
    assert any("INTERMEDIA: 10 casos con GROUP_BY (mínimo 12)" in x for x in p)
    assert any("tablas distintas en total" in x for x in p) and any("VALORES_NULOS" in x for x in p)
    assert any("IND60" in x for x in ind.check_package(stub_cases(), DECL, "v2", tables))  # ids v1 no valen en v2
    assert ind.profile("v1")["package"] == ind.PACKAGE and ind.profile("v2")["frozen"] == ind.FROZEN_V2


@pg
def test_v2_validate_case_checks_difficulty_and_only_reports_skeleton_overlap(schema):
    from data.leakage_audit_v20 import keys
    from evaluation import evaluate_dev_v2 as ev
    k = keys(CASE["request"], GOLD)
    with ev.IsolatedExecutor(DSN) as ex:
        why, out = ind.validate_case(ex, {**CASE, "categoria": "INTERMEDIA"}, *schema,
                                     {"esqueleto": {k["esqueleto"]}}, "v2")
        assert why == [], why
        r = out["record"]
        assert r["dificultad"] == "INTERMEDIA" and r["comparte_esqueleto_previo"] is True
        assert "GROUP_BY" in r["estructuras_detectadas"]
        why, _ = ind.validate_case(ex, {**CASE, "categoria": "BASICA"}, *schema, {}, "v2")
        assert any("criterio de dificultad BASICA" in w for w in why)
        why, _ = ind.validate_case(ex, {**CASE, "categoria": "INTERMEDIA"}, *schema,
                                   {"sql_normalizado": {k["sql_normalizado"]}}, "v2")
        assert any("material anterior" in w for w in why)


def test_v2_build_keeps_v1_lock_and_preregisters_comparison(tmp_path, monkeypatch):
    lock_before = ind.sha(ind.SYSTEM_LOCK)
    monkeypatch.setattr(ind, "PACKAGE_V2", tmp_path / "paquete_v2")
    monkeypatch.setattr(ind, "PREREG_V2", tmp_path / "prereg.json")
    ind.step_build("v2")
    assert ind.sha(ind.SYSTEM_LOCK) == lock_before
    man = json.loads((tmp_path / "paquete_v2" / "MANIFIESTO_PAQUETE.json").read_text(encoding="utf-8"))
    assert man["perfil"] == "v2" and man["version_anterior"]["paquete"] == "paquete_autor_v1"
    assert ind.INSTRUCTIONS_V2.name in man["archivos"]
    cov = json.loads((tmp_path / "paquete_v2" / "cobertura_requerida.json").read_text(encoding="utf-8"))
    assert cov["categorias"] == {k: {"min": 20, "max": 20} for k in ("BASICA", "INTERMEDIA", "AVANZADA")}
    pre = json.loads((tmp_path / "prereg.json").read_text(encoding="utf-8"))
    assert pre["sistema_congelado_sha256"] == lock_before and pre["sha256"] == ind.comparison_hashes()
    assert pre["evaluacion_principal"]["postproceso"].startswith("ninguno")
    ind.step_check_system()
    with pytest.raises(SystemExit, match="no se sobrescriben"):
        ind.step_build("v2")
    pre["sha256"]["comparador"] = "0" * 64
    (tmp_path / "prereg.json").write_text(json.dumps(pre), encoding="utf-8")
    with pytest.raises(SystemExit, match="comparador"):
        ind.step_check_system()


# =========================================================================== comparación exploratoria

def test_wilson_and_mcnemar():
    from evaluation import compare_dev_v2 as cmp
    assert cmp.wilson(0, 0) is None
    lo, hi = cmp.wilson(5, 10)
    assert abs(lo - 0.2366) < 1e-3 and abs(hi - 0.7634) < 1e-3
    assert cmp.mcnemar_exact(4, 0) == 0.125 and cmp.mcnemar_exact(0, 0) == 1.0 and cmp.mcnemar_exact(3, 3) == 1.0


def _latest(sub, label):
    fs = sorted((ROOT / "outputs/exploratory_v20" / sub / "metrics").glob(f"dev_v2_exploratorio_eval_{label}_2*.json"))
    return fs[-1] if fs else None


def _item(rep_p, pred_p):
    import hashlib
    meta = json.loads(pred_p.with_name(pred_p.name.removesuffix(".jsonl") + ".meta.json").read_text(encoding="utf-8"))
    return (json.loads(rep_p.read_text(encoding="utf-8")), meta, hashlib.sha256(pred_p.read_bytes()).hexdigest())


def test_exploratory_comparison_on_existing_reports_and_rejects_postprocess():
    from evaluation import compare_dev_v2 as cmp
    P = ROOT / "outputs/exploratory_v20"
    labs = {"eval30_base": "base", "eval30_struct": "struct", "eval30_v21": "v21"}
    reps = {lab: _latest("eval_v21_extra", lab) for lab in labs}
    if not all(reps.values()):
        pytest.skip("sin informes de la evaluación adicional")
    items = [_item(reps[lab], P / f"eval_v21_extra/predictions/dev_v2_exploratorio_{lab}.jsonl") for lab in labs]
    res = cmp.compare_exploratory(items, ind.rows(ind.EVAL30), list(labs))
    assert res["certificacion"] == "NO_CERTIFICADA"
    assert [res["por_sistema"][l]["TOTAL"]["EX"]["aciertos"] for l in labs] == [14, 16, 20]
    pv = res["pareadas"]["eval30_v21 vs eval30_struct"]["TOTAL"]
    assert (pv["solo_B_acierta"], pv["solo_A_acierta"], pv["mcnemar_p_exacto"]) == (4, 0, 0.125)
    assert set(res["por_sistema"]["eval30_v21"]) >= {"TOTAL", "CTE_DOS_RUTAS", "JERARQUIA_PADRE"}
    assert "eval30_v21" in cmp.markdown(res)
    plan_rep = _latest("plan_granularidad_v1_eval30", "eval30_v21_plan_r3")
    plan = _item(plan_rep, P / "plan_granularidad_v1_eval30/predictions/dev_v2_exploratorio_eval30_v21_plan_r3.jsonl")
    with pytest.raises(SystemExit, match="post-proceso"):
        cmp.compare_exploratory(items + [plan], ind.rows(ind.EVAL30), list(labs) + ["eval30_v21_plan_r3"])
    sec = cmp.compare_exploratory([items[2], plan], ind.rows(ind.EVAL30), ["eval30_v21", "eval30_v21_plan_r3"],
                                  permitir_postproceso=True)
    assert sec["por_sistema"]["eval30_v21_plan_r3"]["TOTAL"]["EX"]["aciertos"] == 25
    bad = (items[0][0], items[0][1], "0" * 64)
    with pytest.raises(SystemExit, match="no corresponde"):
        cmp.compare_exploratory([bad] + items[1:], ind.rows(ind.EVAL30), list(labs))


# =========================================================================== informe OE2 (solo lectura)

def test_report_oe2_counts_are_consistent_and_ts_ves_not_invented():
    from evaluation import report_oe2 as rep
    if not all(sorted(cfg["metrics"].glob("*.json")) for cfg in rep.SETS.values()):
        pytest.skip("sin informes guardados")
    res = rep.compute()
    for key in rep.SETS:
        for d in res[key]["modelos"].values():
            for c in d["componentes"]:
                if c["TP"] + c["FP"]:
                    assert abs(c["precision"] - c["TP"] / (c["TP"] + c["FP"])) < 1e-12
                if c["TP"] + c["FN"]:
                    assert abs(c["recall"] - c["TP"] / (c["TP"] + c["FN"])) < 1e-12
            tot = next(c for c in d["componentes"] if c["modo"] == "normalizado" and c["clausula"] == "TOTAL")
            assert abs(tot["recall"] - d["bloques"]["TOTAL"]["recall_normalizado"]) < 1e-12
    assert res["EVAL30"]["modelos"]["v21"]["bloques"]["TOTAL"]["EX"]["aciertos"] == 20
    assert res["DEV20"]["modelos"]["base"]["bloques"]["TOTAL"]["EX"]["aciertos"] == 3
    oe2 = rep.oe2_rows(res)
    for r in oe2:
        if r["metrica"] == "TS" and res["_ts"]:  # TS local: valor = aciertos/consultas del archivo de resultados
            assert r["valor"] == r["aciertos"] / r["consultas"]
        if r["metrica"] == "VES" and res["_ves"] and not r.get("fiable"):
            assert r["estado"].startswith("No fiable")  # un VES no fiable nunca cuenta para el cumplimiento
        if r["valor"] is None:
            assert r["estado"].startswith("No medido")
    if res["_ts"]:
        assert res["_ts_coherencia"] == "sin incoherencias"


def test_ts_pools_and_ves_outlier_rule():
    import random
    from datetime import date
    from evaluation import ts_local_v21 as ts
    from evaluation import ves_local_v21 as ves
    from evaluation.pg_equivalence.schema import parse_mschema
    pools = ts.gold_pools("SELECT a FROM t WHERE d >= DATE '2031-02-01' AND x = 'K' AND n > 40")
    assert {date(2031, 1, 31), date(2031, 2, 1), date(2031, 2, 2)} <= set(pools["dates"]) and "K" in pools["strs"]
    tables, fks = parse_mschema(SCHEMA_SINT := (
        "〖Schema〗\n# Table: p\n[\n(id:INTEGER, Primary Key),\n(n:VARCHAR(5))\n]\n# Table: h\n[\n(id:INTEGER, Primary Key),\n"
        "(p_id:INTEGER),\n(v:DECIMAL(5,2), Nullable)\n]\n〖Foreign keys〗\nh.p_id=p.id"))
    for k in range(20):  # integridad referencial: toda fila hija apunta a un padre existente
        db = ts.gen_db(tables, fks, {"p", "h"}, pools, random.Random(k))
        assert {r["p_id"] for r in db["h"]} <= {r["id"] for r in db["p"]}
    xs = [1.0] * 30 + [50.0]
    assert ves.clean_abnormal(xs) == [1.0] * 30 and ves.clean_abnormal([1.0, 2.0]) == [1.0, 2.0]
