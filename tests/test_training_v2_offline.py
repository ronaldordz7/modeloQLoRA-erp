"""Pruebas del entrenador v2 sin modelo ni GPU (toy model en CPU)."""
import copy
import sys
from pathlib import Path

import pytest
import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from training.schedule_utils_v2 import (  # noqa: E402
    ALL_LINEAR, build_scheduler, count_optimizer_steps, lora_trainable_params, lr_factor, optimizer_step,
    warmup_steps,
)
from training.train_qlora_xiyansql_v2 import load_config, plan  # noqa: E402


def _train(model, use_v2, cfg, steps=6):
    torch.manual_seed(0)
    opt = torch.optim.AdamW(model.parameters(), lr=1e-2, weight_decay=0.01)
    sch = build_scheduler(opt, cfg["kind"], cfg["warmup"], steps) if use_v2 else None
    x, y = torch.randn(16, 4), torch.randn(16, 1)
    for _ in range(steps):
        opt.zero_grad(set_to_none=True)
        torch.nn.functional.mse_loss(model(x), y).backward()
        if use_v2:
            optimizer_step(list(model.parameters()), opt, sch, cfg["clip"])
        else:
            opt.step()  # bucle del entrenador histórico
    return model


def test_control_loop_is_mathematically_equivalent_on_toy_model():
    """Equivalencia MATEMÁTICA del bucle (CPU, modelo de juguete). No prueba identidad de pesos efectiva en GPU
    con QLoRA/bitsandbytes, donde los kernels pueden no ser deterministas."""
    torch.manual_seed(1)
    base = torch.nn.Linear(4, 1)
    a = _train(copy.deepcopy(base), False, {})
    b = _train(copy.deepcopy(base), True, {"kind": "constant", "warmup": 0, "clip": None})
    for p, q in zip(a.parameters(), b.parameters()):
        assert torch.equal(p, q)


def test_experimental_config_changes_updates():
    torch.manual_seed(1)
    base = torch.nn.Linear(4, 1)
    a = _train(copy.deepcopy(base), False, {})
    b = _train(copy.deepcopy(base), True, {"kind": "cosine", "warmup": 2, "clip": 0.01})
    assert any(not torch.equal(p, q) for p, q in zip(a.parameters(), b.parameters()))


def test_lr_schedule_shapes():
    assert lr_factor(0, "cosine", 6, 100) == 0.0 and lr_factor(3, "cosine", 6, 100) == 0.5
    assert lr_factor(6, "cosine", 6, 100) == 1.0 and lr_factor(99, "cosine", 6, 100) < 0.01
    assert lr_factor(50, "constant", 0, 100) == 1.0 and lr_factor(53, "linear", 6, 100) == pytest.approx(0.5)
    with pytest.raises(ValueError):
        lr_factor(0, "exponential", 0, 10)


def test_clipping_bounds_gradient_norm():
    m = torch.nn.Linear(4, 1)
    opt = torch.optim.SGD(m.parameters(), lr=0.0)
    sch = build_scheduler(opt, "constant", 0, 1)
    (m(torch.full((2, 4), 100.0)).sum() * 100).backward()
    pre = optimizer_step(list(m.parameters()), opt, sch, 1.0)
    post = torch.norm(torch.stack([p.grad.norm() for p in m.parameters()]))
    assert pre > 1.0 and float(post) <= 1.0 + 1e-5


def test_steps_and_param_estimates():
    assert count_optimizer_steps(400, 4, 1) == 100 and warmup_steps(100, 0.06) == 6 and warmup_steps(100, 0) == 0
    qv = lora_trainable_params(8, ["q_proj", "v_proj"])
    allp = lora_trainable_params(8, ALL_LINEAR)
    assert qv == 2_523_136 and allp == 20_185_088 and allp // qv == 8


def test_configs_plan_without_model():
    a = plan(load_config("configs/qlora_v20_A0_qv_constant.yaml"), 42)
    b = plan(load_config("configs/qlora_v20_B_alllinear_cosine.yaml"), 42)
    assert a["pasos_optimizador"] == b["pasos_optimizador"] == 100
    assert a["warmup_pasos"] == 0 and b["warmup_pasos"] == 6
    assert a["max_grad_norm"] is None and b["max_grad_norm"] is None  # clipping constante en la rejilla
    same = ("registros", "semilla", "weight_decay")
    assert all(a[k] == b[k] for k in same) and a["validacion"] == b["validacion"]
    assert a["lora"]["r"] == b["lora"]["r"] == 8


def test_grid_differs_only_in_declared_factors(tmp_path):
    from training.check_experiment_grid import check
    res = check()
    assert res["estado"] == "PASA", res["errores"]
    assert {c["par"]: c["claves_distintas"] for c in res["comparaciones"]}["A0→A1"] == ["lora.target_modules"]
    import yaml
    grid = yaml.safe_load((ROOT / "configs/qlora_v20_grid.yaml").read_text())
    cfg = yaml.safe_load((ROOT / grid["configuraciones"]["A2"]).read_text())
    cfg["training"]["max_grad_norm"] = 1.0  # mezclar clipping con el scheduler debe detectarse
    bad_cfg = ROOT / "configs" / "_tmp_grid_A2.yaml"
    bad_grid = ROOT / "configs" / "_tmp_grid.yaml"
    try:
        bad_cfg.write_text(yaml.safe_dump(cfg))
        grid["configuraciones"]["A2"] = "configs/_tmp_grid_A2.yaml"
        bad_grid.write_text(yaml.safe_dump(grid))
        res = check("configs/_tmp_grid.yaml")
        assert res["estado"] == "FALLA" and any("max_grad_norm" in e for e in res["errores"])
    finally:
        bad_cfg.unlink(missing_ok=True)
        bad_grid.unlink(missing_ok=True)


def test_config_guards(tmp_path):
    import yaml
    cfg = yaml.safe_load((ROOT / "configs/qlora_v20_A0_qv_constant.yaml").read_text())
    cfg["paths"]["validation"] = "data/processed/v1.6.3_json_v1.0/validation_xiyansql.jsonl"
    p = ROOT / "configs" / "_tmp_test_guard.yaml"
    try:
        p.write_text(yaml.safe_dump(cfg))
        with pytest.raises(ValueError):
            load_config("configs/_tmp_test_guard.yaml")
        cfg["paths"]["validation"] = None
        cfg["paths"]["train"] = "data/processed/test_xiyansql.jsonl"
        p.write_text(yaml.safe_dump(cfg))
        with pytest.raises(ValueError):
            load_config("configs/_tmp_test_guard.yaml")
    finally:
        p.unlink(missing_ok=True)
