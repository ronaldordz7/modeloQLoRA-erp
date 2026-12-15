"""Política G7 v2: memoria compartida permitida con controles (sin GPU, sin PostgreSQL, sin reentrenar)."""
import json
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from training import g7_policy_v2 as g7  # noqa: E402
from training import training_gate_v20 as gate  # noqa: E402

POL = g7.load_policy()
OK = {"experiment_id": "x_s42", "optimizer_steps": 2, "peak_vram_gib": 6.0, "peak_vram_reserved_gib": 6.5,
      "dedicated_total_gib": 7.96, "desborde_memoria_compartida": False, "seleccion_smoke": "smoke_selection_v1",
      "max_input_tokens": 818, "train_loss_mean": 0.52, "segundos_por_paso": [20.0, 19.0],
      "ram_disponible_inicio_gib": 5.5, "ram_min_disponible_gib": 2.0, "swap_usado_max_gib": 0.1}
SPILL = {**OK, "peak_vram_gib": 9.02, "peak_vram_reserved_gib": 9.44, "desborde_memoria_compartida": True,
         "segundos_por_paso": [44.4, 39.6]}


def c(m):
    return g7.classify_run(m, POL)


def test_clean_run_is_apto():
    r = c(OK)
    assert r["estado"] == "APTO" and r["smoke_completado"] and not r["OOM"]
    assert not r["memoria_compartida"] and not r["advertencia_rendimiento"]


def test_shared_memory_allowed_with_performance_warning():
    r = c(SPILL)
    assert r["estado"] == "APTO_CON_ADVERTENCIAS" and r["smoke_completado"]
    assert r["memoria_compartida"] and r["advertencia_rendimiento"] and not r["OOM"]
    assert r["desborde_gib"] == pytest.approx(1.48, abs=0.01)


def test_oom_blocks_and_is_not_completed():
    r = c({"experiment_id": "x", "seed": 42, "mode": "smoke", "oom": True, "peak_vram_gib": 10.9})
    assert r["estado"] == "BLOQUEADO" and r["OOM"] and not r["smoke_completado"] and r["bloqueos"] == ["OOM"]


@pytest.mark.parametrize("change, motivo", [
    ({"peak_vram_reserved_gib": 11.5}, "techo"),                       # techo absoluto
    ({"peak_vram_reserved_gib": 11.0, "dedicated_total_gib": 7.5}, "desborde"),  # desborde > 3 GiB
    ({"optimizer_steps": 1}, "pasos de optimizador"),                    # smoke incompleto
    ({"train_loss_mean": float("nan")}, "no finita"),                    # inestabilidad
    ({"train_loss_mean": 7.3}, "fuera de"),                              # pérdida disparada
    ({"segundos_por_paso": [400.0, 30.0]}, "s >"),                       # paso inaceptablemente lento
    ({"ram_min_disponible_gib": 0.2}, "RAM disponible mínima"),          # falta de RAM
    ({"swap_usado_max_gib": 1.8}, "swap"),
    ({"ram_disponible_inicio_gib": 1.0}, "al inicio"),
    ({"seleccion_smoke": None}, "selección congelada"),
    ({"max_input_tokens": 600}, "peor caso"),
])
def test_blocking_controls(change, motivo):
    r = c({**SPILL, **change})
    assert r["estado"] == "BLOQUEADO" and any(motivo in b for b in r["bloqueos"]), r["bloqueos"]


def test_ram_not_recorded_is_warning_only():
    old = {k: v for k, v in SPILL.items() if not k.startswith(("ram_", "swap_"))}
    r = c(old)
    assert r["estado"] == "APTO_CON_ADVERTENCIAS" and any("RAM no registrada" in w for w in r["advertencias"])


def test_slow_or_irregular_steps_warn_without_blocking():
    r = c({**OK, "segundos_por_paso": [90.0, 30.0]})
    assert r["estado"] == "APTO_CON_ADVERTENCIAS" and r["advertencia_rendimiento"] and not r["memoria_compartida"]


def test_v1_threshold_preserved_untouched():
    grid = yaml.safe_load((ROOT / "configs/qlora_v20_grid.yaml").read_text(encoding="utf-8"))
    assert grid["presupuesto_memoria"]["limite_pico_reservado_gib"] == 7.2
    assert POL["sustituye_a"]["limite_pico_reservado_gib"] == 7.2
    assert gate.g5_configs()["ok"]  # la rejilla sigue idéntica al lock v2


def test_existing_four_smokes_verified_without_rerun():
    res = g7.evaluate_configs(POL)["configuraciones"]
    assert set(res) == {"A0", "A1", "A2", "B"}
    for name, conf in res.items():
        assert len(conf["ejecuciones"]) == 1, name
        run = next(iter(conf["ejecuciones"].values()))
        assert conf["estado"] == "APTO_CON_ADVERTENCIAS" and conf["ok"]
        assert run["smoke_completado"] and not run["OOM"] and run["memoria_compartida"]
        assert run["advertencia_rendimiento"]
        assert not next(iter(conf["referencia_v1"].values()))["ok"]  # con 7,2 GiB seguiría fallando


def test_snapshot_detects_tampering(tmp_path):
    real = g7.snapshot_hashes()
    assert len([p for p in real if p.startswith("outputs/metrics/")]) == 4
    fake = tmp_path / "snap.json"
    first = sorted(real)[0]
    fake.write_text(json.dumps({"sha256": {**real, first: "0" * 64}}), encoding="utf-8")
    chk = g7.check_snapshot(fake)
    assert not chk["ok"] and chk["alterados_o_ausentes"] == [first]
    assert not g7.check_snapshot(tmp_path / "missing.json")["ok"]


def test_gate_g7_passes_but_training_stays_blocked():
    res = gate.evaluate()
    crit = res["criterios"]
    assert crit["G7_memoria_oom"]["ok"] and crit["G7_memoria_oom"]["politica"]["version"] == 2
    assert crit["G7_memoria_oom"]["referencia_v1"] == {"limite_reservado_gib": 7.2, "pasaria": False}
    assert not crit["G1_dev_certificado_congelado"]["ok"] and not crit["G3_paridad_contrato"]["ok"]
    assert res["autorizado"] is False


def test_trainer_ram_preflight(tmp_path):
    from training import train_qlora_xiyansql_v2 as tr
    info = tr.read_meminfo()
    assert info and info["disponible"] > 0
    p = tmp_path / "pol.yaml"
    p.write_text("ram: {minimo_disponible_al_inicio_gib: 0.0}\n", encoding="utf-8")
    assert tr.ram_preflight(p) > 0
    p.write_text("ram: {minimo_disponible_al_inicio_gib: 100000}\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        tr.ram_preflight(p)
