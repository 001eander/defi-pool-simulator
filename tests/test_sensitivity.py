"""T10a：参数灵敏度与套利关闭对照效应的合成数据测试。

主实验 300 行结果不在这里重跑；测试用已知单元格均值的合成宽表，
手算 OFAT 效应与 95% 区间，并确认边界场景（X*）不能进入灵敏度输入。
"""

from __future__ import annotations

import json
import math

import pandas as pd
import pytest

from defi_pool_simulator.contract import (
    EXPECTED_METRIC_COLUMNS,
    calendar_set_sha256,
    sha256_file,
)
from defi_pool_simulator.sensitivity import (
    ARB_CONTROL_LABELS,
    CONTROL_SCENARIOS,
    FORMAL_SCENARIOS,
    compute_sensitivity,
    run_sensitivity,
)

CALENDAR_TABLES = ("TradeInputs", "AddInputs", "RemoveInputs", "MarketInputs")

FORMAL = FORMAL_SCENARIOS
CONTROL = CONTROL_SCENARIOS


def _base_frame(seeds: tuple[int, ...] = (1, 2)) -> pd.DataFrame:
    """构造 10 个方案 × 2 个种子的合成宽表，指标默认全零。"""
    rows: list[dict[str, float | int | str]] = []
    for scenario in (*FORMAL, *CONTROL):
        for seed in seeds:
            row: dict[str, float | int | str] = {
                "scenario": scenario,
                "seed": seed,
                **{metric: 0.0 for metric in EXPECTED_METRIC_COLUMNS},
            }
            rows.append(row)
    return pd.DataFrame(rows, columns=["scenario", "seed", *EXPECTED_METRIC_COLUMNS])


def _set(frame: pd.DataFrame, scenario: str, seed: int, metric: str, value: float) -> None:
    mask = (frame["scenario"] == scenario) & (frame["seed"] == seed)
    frame.loc[mask, metric] = value


def _known_effect_frame() -> pd.DataFrame:
    """VolumeA 有常量主效应；ReserveA 的费率效应随种子变化以检验 CI。"""
    frame = _base_frame()
    volume = {
        "S1": 100.0,
        "S2": 140.0,
        "S3": 120.0,
        "S4": 160.0,
        "S5": 110.0,
        "S6": 150.0,
        "S7": 130.0,
        "S8": 170.0,
        "ArbOffS1": 95.0,
        "ArbOffS3": 113.0,
    }
    for seed in (1, 2):
        for scenario, value in volume.items():
            _set(frame, scenario, seed, "VolumeA", value)

    # seed 1 的费率效应 = 10，seed 2 = 30 → 均值 20，95% 半宽 = t(1)*10。
    for scenario in ("S5", "S6", "S7", "S8"):
        _set(frame, scenario, 1, "ReserveA", 10.0)
        _set(frame, scenario, 2, "ReserveA", 30.0)

    # 套利关闭对照：S1−ArbOffS1 = 5、S3−ArbOffS3 = 7。
    for seed in (1, 2):
        _set(frame, "ArbOffS1", seed, "ArbTrades", 0.0)
        _set(frame, "S1", seed, "ArbTrades", 5.0)
        _set(frame, "ArbOffS3", seed, "ArbTrades", 0.0)
        _set(frame, "S3", seed, "ArbTrades", 7.0)
    return frame


def _row(frame: pd.DataFrame, **conditions):
    mask = pd.Series(True, index=frame.index)
    for column, value in conditions.items():
        mask &= frame[column] == value
    selected = frame.loc[mask]
    assert len(selected) == 1, selected
    return selected.iloc[0]


def test_ofat_effects_match_known_cell_means() -> None:
    result = compute_sensitivity({"python": _known_effect_frame()})
    sensitivity = result.sensitivity

    fee = _row(
        sensitivity,
        source="python",
        factor="fee",
        metric="VolumeA",
    )
    assert fee.delta_mean == pytest.approx(10.0)
    assert fee.ci95_low == pytest.approx(10.0)
    assert fee.ci95_high == pytest.approx(10.0)
    assert fee.unit == "A"

    vol = _row(sensitivity, source="python", factor="volatility", metric="VolumeA")
    assert vol.delta_mean == pytest.approx(20.0)
    assert vol.ci95_low == pytest.approx(20.0)
    assert vol.ci95_high == pytest.approx(20.0)

    mix = _row(sensitivity, source="python", factor="large_mix", metric="VolumeA")
    assert mix.delta_mean == pytest.approx(40.0)
    assert mix.ci95_low == pytest.approx(40.0)
    assert mix.ci95_high == pytest.approx(40.0)


def test_ofat_ci_uses_paired_calendar_differences() -> None:
    result = compute_sensitivity({"python": _known_effect_frame()})
    fee = _row(result.sensitivity, source="python", factor="fee", metric="ReserveA")

    # 两个种子的效应为 10 与 30：均值 20，sd=√200，SE=10，t(0.975,1)=12.706。
    half_width = 12.706 * 10.0
    assert fee.delta_mean == pytest.approx(20.0)
    assert fee.ci95_low == pytest.approx(20.0 - half_width)
    assert fee.ci95_high == pytest.approx(20.0 + half_width)
    assert fee.n == 2


def test_arb_control_effects_match_known_differences() -> None:
    result = compute_sensitivity({"python": _known_effect_frame()})
    effects = result.arb_control_effects

    assert set(effects["comparison"]) == set(ARB_CONTROL_LABELS)
    s1 = _row(effects, source="python", comparison="S1-ArbOffS1", metric="ArbTrades")
    s3 = _row(effects, source="python", comparison="S3-ArbOffS3", metric="ArbTrades")
    assert s1.delta_mean == pytest.approx(5.0)
    assert s3.delta_mean == pytest.approx(7.0)
    assert s1.ci95_low == pytest.approx(5.0)
    assert s1.ci95_high == pytest.approx(5.0)


def test_required_arb_metrics_are_present() -> None:
    result = compute_sensitivity({"python": _known_effect_frame()})
    wanted = {
        "VolumeA",
        "ReserveA",
        "ReserveB",
        "PassiveVsHoldPct",
        "ArbTrades",
        "MarketFeeB",
    }
    for comparison in ARB_CONTROL_LABELS:
        metrics = set(
            result.arb_control_effects.loc[
                result.arb_control_effects["comparison"] == comparison, "metric"
            ]
        )
        assert wanted.issubset(metrics)


def test_boundary_scenario_is_rejected_from_sensitivity_input() -> None:
    frame = _known_effect_frame()
    extra = frame.iloc[[0]].copy()
    extra["scenario"] = "X1"
    contaminated = pd.concat([frame, extra], ignore_index=True)

    with pytest.raises(ValueError, match="X1"):
        compute_sensitivity({"python": contaminated})


def test_missing_formal_scenario_is_rejected() -> None:
    frame = _known_effect_frame()
    frame = frame.loc[frame["scenario"] != "S8"]

    with pytest.raises(ValueError, match="S8"):
        compute_sensitivity({"python": frame})


def _write_provenance(tmp_path, python_csv, simio_csv) -> tuple:
    calendar_dir = tmp_path / "calendar"
    calendar_dir.mkdir()
    for name in CALENDAR_TABLES:
        (calendar_dir / f"{name}.csv").write_text(
            "Time,RunID,Class,Direction,Amount,Price\n0,1,0,0,0,2.0\n",
            encoding="utf-8",
        )
    model_file = tmp_path / "model.spfx"
    model_file.write_bytes(b"fixture model bytes")
    (python_csv.parent / "experiment.json").write_text(
        json.dumps(
            {
                "spec_version": "1.0.0",
                "calendar_mode": "common",
                "seeds": [1, 2],
                "results_sha256": sha256_file(python_csv),
                "rows": len(pd.read_csv(python_csv, encoding="utf-8-sig")),
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    frame = pd.read_csv(simio_csv, encoding="utf-8-sig")
    (simio_csv.parent / "manifest.json").write_text(
        json.dumps(
            {
                "spec_version": "1.0.0",
                "model_file": str(model_file),
                "model_sha256": sha256_file(model_file),
                "simio_version": "21.298.57236.0",
                "calendar_mode": "common",
                "calendar_seed_base": 1,
                "calendar_set_sha256": calendar_set_sha256(calendar_dir),
                "scenario_grid": sorted(frame["scenario"].unique().tolist()),
                "replication_counts": frame.groupby("scenario")
                .size()
                .astype(int)
                .to_dict(),
                "input_table_row_counts": {name: 1 for name in CALENDAR_TABLES},
                "exported_at": "2026-12-04T00:00:00+00:00",
                "operator": "pytest",
                "seed_semantics": "seed 是日历标签（calendar label）",
                "results_sha256": sha256_file(simio_csv),
                "results_rows": int(len(frame)),
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return calendar_dir


def test_run_sensitivity_writes_both_tables(tmp_path) -> None:
    frame = _known_effect_frame()
    # 原始结果必须满足 74 列契约，才能通过 contract 的 provenance 校验。
    frame["input_id"] = frame.groupby("scenario").cumcount() + 1
    frame["fee"] = 0.003
    frame["sigma"] = 0.02
    frame["mix_level"] = 0
    frame["arbitrage_enabled"] = 1
    frame = frame[
        ["scenario", "seed", "input_id", "fee", "sigma", "mix_level",
         "arbitrage_enabled", *EXPECTED_METRIC_COLUMNS]
    ]
    python_csv = tmp_path / "python.csv"
    simio_csv = tmp_path / "simio.csv"
    frame.to_csv(python_csv, index=False, encoding="utf-8-sig")
    frame.to_csv(simio_csv, index=False, encoding="utf-8-sig")
    calendar_dir = _write_provenance(tmp_path, python_csv, simio_csv)

    result = run_sensitivity(
        tmp_path / "sensitivity",
        python_csv=python_csv,
        simio_csv=simio_csv,
        calendar_dir=calendar_dir,
    )

    sensitivity = pd.read_csv(result.sensitivity_path, encoding="utf-8-sig")
    arb = pd.read_csv(result.arb_control_effects_path, encoding="utf-8-sig")
    assert not sensitivity.empty
    assert not arb.empty
    assert set(sensitivity["source"]) == {"python", "simio"}
    assert set(sensitivity["factor"]) == {"fee", "volatility", "large_mix"}
    assert set(arb["source"]) == {"python", "simio"}
    assert list(result.sensitivity.columns) == list(sensitivity.columns)
    assert list(result.arb_control_effects.columns) == list(arb.columns)
    assert sensitivity["delta_mean"].map(math.isfinite).all()
