"""全因子效应、经典 ANOVA、独立 Welch 与跨实现效应。

测试只经过 ``factorial`` 的公共函数与 ``analyze`` CLI；fixture 使用已知
单元格均值与手算 SS/区间，真实证据测试读取归档 CSV，不启动 Simio。
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy import stats

from defi_pool_simulator.__main__ import main
from defi_pool_simulator.contract import (
    EXPECTED_METRIC_COLUMNS,
    RESULT_CONTROL_COLUMNS,
    ManifestError,
    SchemaError,
    StaleManifestError,
    calendar_set_sha256,
    sha256_file,
)
from defi_pool_simulator.factorial import (
    ANOVA_SOURCES,
    EFFECT_NAMES,
    FORMAL_SCENARIO_NAMES,
    analyze_all,
    anova_table,
    arb_control_effects,
    cell_means,
    cross_implementation_effects,
    factorial_effects,
    metric_unit,
    welch_unpaired,
)
from defi_pool_simulator.parameters import FORMAL_SCENARIOS, Scenario

REPO_ROOT = Path(__file__).resolve().parents[1]
T975_29 = 2.045229642132704

# 2×2×2 效应编码：A=费率、B=波动、C=大单（spec §8.6）。
SIGNS: dict[str, tuple[int, int, int]] = {
    "S1": (-1, -1, -1),
    "S2": (-1, -1, 1),
    "S3": (-1, 1, -1),
    "S4": (-1, 1, 1),
    "S5": (1, -1, -1),
    "S6": (1, -1, 1),
    "S7": (1, 1, -1),
    "S8": (1, 1, 1),
}

SCENARIOS_BY_NAME = {scenario.name: scenario for scenario in FORMAL_SCENARIOS}


def _row(scenario: str, seed: int, input_id: int, values: dict[str, float] | None = None) -> dict:
    row: dict[str, float | int | str] = {
        column: 0.0 for column in (*RESULT_CONTROL_COLUMNS, *EXPECTED_METRIC_COLUMNS)
    }
    params = SCENARIOS_BY_NAME.get(scenario)
    if params is None:  # ArbOff 对照
        params = Scenario(scenario, 0.003, 0.02, 0, arbitrage_enabled=False)
    row.update(
        scenario=scenario,
        seed=seed,
        input_id=input_id,
        fee=params.fee,
        sigma=params.sigma,
        mix_level=params.mix_level,
        arbitrage_enabled=1.0 if params.arbitrage_enabled else 0.0,
    )
    if values:
        row.update(values)
    return row


def _frame(
    scenarios: tuple[str, ...],
    n: int = 30,
    value_fn=None,
    *,
    seed_start: int = 20261026,
) -> pd.DataFrame:
    """按方案×种子构造宽表；``value_fn(scenario, seed) -> dict``。"""
    rows: list[dict] = []
    for scenario in scenarios:
        for index in range(n):
            seed = seed_start + index
            values = value_fn(scenario, seed) if value_fn else None
            rows.append(_row(scenario, seed, index + 1, values))
    return pd.DataFrame(rows, columns=[*RESULT_CONTROL_COLUMNS, *EXPECTED_METRIC_COLUMNS])


def _cell_values() -> dict[str, float]:
    """已知 2×2×2 模型：grand=10，主效应 2/3/5，交互 7/11/13，三阶 17。"""
    values: dict[str, float] = {}
    for scenario, (a, b, c) in SIGNS.items():
        values[scenario] = (
            10.0 + 2.0 * a + 3.0 * b + 5.0 * c
            + 7.0 * a * b + 11.0 * a * c + 13.0 * b * c + 17.0 * a * b * c
        )
    return values


def _write_csv(path: Path, frame: pd.DataFrame) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False, encoding="utf-8-sig", lineterminator="\n")
    return path


# ---------------------------------------------------------------------------
# 单位
# ---------------------------------------------------------------------------


def test_metric_units_cover_all_expected_metrics() -> None:
    for metric in EXPECTED_METRIC_COLUMNS:
        assert metric_unit(metric) in {"枚 A", "枚 B", "数量", "比例", "百分点", "计数"}


def test_metric_unit_representative_labels() -> None:
    assert metric_unit("VolumeA") == "枚 A"
    assert metric_unit("MarketFeeB") == "枚 B"
    assert metric_unit("SmallAvgSlip") == "比例"
    assert metric_unit("PassiveVsHoldPct") == "百分点"
    assert metric_unit("ArbTrades") == "计数"


def test_amount_scale_metrics_share_one_classification_source() -> None:
    """Shares/ExternalPrice/PoolPrice 与 validation 的金额尺度一致，不再单独归类。"""
    from defi_pool_simulator.validation import AMOUNT_METRICS, metric_scale

    for metric in ("Shares", "ExternalPrice", "PoolPrice", "OrderDemandAtoB"):
        assert metric_scale(metric) == "amount"
        assert metric in AMOUNT_METRICS
    assert metric_unit("Shares") == "数量"
    assert metric_unit("ExternalPrice") == "数量"
    assert metric_unit("OrderDemandAtoB") == "枚 A"
    assert metric_unit("LPShortfall") == "枚 A"


# ---------------------------------------------------------------------------
# 单元格均值
# ---------------------------------------------------------------------------


def test_cell_means_known_cells_and_ci() -> None:
    cells = _cell_values()
    frame = _frame(tuple(SIGNS), n=5, value_fn=lambda s, _seed: {"VolumeA": cells[s]})

    result = cell_means(frame, metrics=["VolumeA"])

    assert list(result["scenario"]) == list(SIGNS)
    assert len(result) == 8
    for row in result.itertuples():
        assert row.mean == pytest.approx(cells[row.scenario])
        assert row.n == 5
        assert row.sd == pytest.approx(0.0)
        assert row.ci95_low == pytest.approx(cells[row.scenario])
        assert row.ci95_high == pytest.approx(cells[row.scenario])
        assert row.unit == "枚 A"
    s1 = result[result["scenario"] == "S1"].iloc[0]
    s2 = result[result["scenario"] == "S2"].iloc[0]
    assert s1.rel_s1_pct == pytest.approx(0.0)
    assert s2.rel_s1_pct == pytest.approx(100.0 * (cells["S2"] / cells["S1"] - 1.0))


def test_cell_means_uses_t_interval_for_variation() -> None:
    def values(_scenario: str, seed: int) -> dict[str, float]:
        return {"VolumeA": float(seed - 20261026)}

    frame = _frame(tuple(SIGNS), n=30, value_fn=values)
    result = cell_means(frame, metrics=["VolumeA"])
    row = result.iloc[0]

    expected_sd = math.sqrt(30 * 31 / 12)
    expected_se = expected_sd / math.sqrt(30)
    assert row.sd == pytest.approx(expected_sd)
    assert row.se == pytest.approx(expected_se)
    assert row.t_critical == pytest.approx(T975_29)
    assert row.ci95_low == pytest.approx(14.5 - T975_29 * expected_se)
    assert row.ci95_high == pytest.approx(14.5 + T975_29 * expected_se)


# ---------------------------------------------------------------------------
# 全因子效应与配对区间
# ---------------------------------------------------------------------------


def test_factorial_effects_match_known_model() -> None:
    cells = _cell_values()
    frame = _frame(tuple(SIGNS), n=3, value_fn=lambda s, _seed: {"VolumeA": cells[s]})

    effects = factorial_effects(frame, metrics=["VolumeA"])
    estimates = dict(zip(effects["effect"], effects["estimate"], strict=True))

    assert set(EFFECT_NAMES) == set(estimates)
    assert estimates["grand_mean"] == pytest.approx(10.0)
    assert estimates["fee"] == pytest.approx(4.0)
    assert estimates["sigma"] == pytest.approx(6.0)
    assert estimates["mix"] == pytest.approx(10.0)
    assert estimates["fee:sigma"] == pytest.approx(14.0)
    assert estimates["fee:mix"] == pytest.approx(22.0)
    assert estimates["sigma:mix"] == pytest.approx(26.0)
    assert estimates["fee:sigma:mix"] == pytest.approx(34.0)
    assert len(effects) == len(EFFECT_NAMES)
    assert effects["metric"].eq("VolumeA").all()
    assert effects["unit"].eq("枚 A").all()
    fee = effects[effects["effect"] == "fee"].iloc[0]
    assert fee.rel_s1_pct == pytest.approx(100.0 * 4.0 / cells["S1"])
    assert fee.s1_mean == pytest.approx(cells["S1"])
    assert fee.ci95_low == pytest.approx(4.0)
    assert fee.ci95_high == pytest.approx(4.0)


def test_factorial_effects_use_per_calendar_paired_interval() -> None:
    # 每个日历先算 fee 对比：4 + 2*t；再对 30 个值取 t 区间。
    def values(scenario: str, seed: int) -> dict[str, float]:
        t = seed - 20261026
        a, b, c = SIGNS[scenario]
        base = 10.0 + 2.0 * a + 3.0 * b + 5.0 * c
        return {"VolumeA": base + t * a}

    frame = _frame(tuple(SIGNS), n=30, value_fn=values)
    effects = factorial_effects(frame, metrics=["VolumeA"])
    fee = effects[effects["effect"] == "fee"].iloc[0]

    per_calendar = 4.0 + 2.0 * np.arange(30, dtype=float)
    expected_se = per_calendar.std(ddof=1) / math.sqrt(30)
    assert fee.estimate == pytest.approx(per_calendar.mean())
    assert fee.se == pytest.approx(expected_se)
    assert fee.t_critical == pytest.approx(T975_29)
    assert fee.ci95_low == pytest.approx(per_calendar.mean() - T975_29 * expected_se)
    assert fee.ci95_high == pytest.approx(per_calendar.mean() + T975_29 * expected_se)
    assert fee.std_effect == pytest.approx(
        per_calendar.mean() / per_calendar.std(ddof=1)
    )


def test_factorial_effects_require_full_formal_grid() -> None:
    frame = _frame(("S1", "S2", "S3"), n=3)
    with pytest.raises(ValueError, match="8"):
        factorial_effects(frame, metrics=["VolumeA"])


# ---------------------------------------------------------------------------
# 经典 ANOVA
# ---------------------------------------------------------------------------


def _anova_fixture(n: int = 3) -> pd.DataFrame:
    """y = 2A - 1B + 0.5AB + residual[-1,0,1]；SS 已知。"""
    rows: list[dict] = []
    for scenario, (a, b, _c) in SIGNS.items():
        predicted = 2.0 * a - 1.0 * b + 0.5 * a * b
        for index in range(n):
            residual = float(index - 1)
            rows.append(
                _row(
                    scenario,
                    20261026 + index,
                    index + 1,
                    {"VolumeA": predicted + residual},
                )
            )
    return pd.DataFrame(rows, columns=[*RESULT_CONTROL_COLUMNS, *EXPECTED_METRIC_COLUMNS])


def test_anova_table_matches_hand_computed_ss() -> None:
    frame = _anova_fixture(n=3)

    table = anova_table(frame, "VolumeA")
    by_source = {row.source: row for row in table.itertuples()}

    assert list(table["source"]) == list(ANOVA_SOURCES)
    assert len(table) == 8
    assert by_source["fee"].ss == pytest.approx(96.0)
    assert by_source["sigma"].ss == pytest.approx(24.0)
    assert by_source["mix"].ss == pytest.approx(0.0)
    assert by_source["fee:sigma"].ss == pytest.approx(6.0)
    assert by_source["fee:mix"].ss == pytest.approx(0.0)
    assert by_source["sigma:mix"].ss == pytest.approx(0.0)
    assert by_source["fee:sigma:mix"].ss == pytest.approx(0.0)
    assert by_source["residual"].ss == pytest.approx(16.0)
    assert by_source["residual"].df == 16
    assert by_source["residual"].ms == pytest.approx(1.0)
    indexed = table.set_index("source")
    assert by_source["fee"].df == 1
    assert by_source["fee"].ms == pytest.approx(96.0)
    assert indexed.loc["fee", "F"] == pytest.approx(96.0)
    assert by_source["fee"].p == pytest.approx(stats.f.sf(96.0, 1, 16))
    assert by_source["fee"].partial_eta_sq == pytest.approx(96.0 / 112.0)
    assert indexed.loc["fee:sigma", "F"] == pytest.approx(6.0)
    assert by_source["fee:sigma"].partial_eta_sq == pytest.approx(6.0 / 22.0)
    assert math.isnan(indexed.loc["residual", "F"])
    assert math.isnan(by_source["residual"].p)


# ---------------------------------------------------------------------------
# 独立抽取 Welch
# ---------------------------------------------------------------------------


def _independent_frames(
    python_shift: float, noise: float = 0.0
) -> tuple[pd.DataFrame, pd.DataFrame]:
    baseline = np.linspace(990.0, 1010.0, 30)

    def python_values(_scenario: str, index: int) -> dict[str, float]:
        return {"VolumeA": float(baseline[index] + python_shift + noise * ((-1) ** index))}

    def simio_values(_scenario: str, index: int) -> dict[str, float]:
        return {"VolumeA": float(baseline[index])}

    python = _frame(
        ("S1",),
        n=30,
        value_fn=lambda s, seed: python_values(s, int(seed - 20261026)),
    )
    simio = _frame(
        ("S1",),
        n=30,
        value_fn=lambda s, seed: simio_values(s, int(seed - 20261026)),
    )
    return python, simio


def test_welch_unpaired_known_means_and_interval() -> None:
    python, simio = _independent_frames(python_shift=-10.0, noise=2.0)

    result = welch_unpaired(python, simio, "VolumeA")
    row = result[result["scenario"] == "S1"].iloc[0]

    p = python.loc[python["scenario"] == "S1", "VolumeA"].to_numpy(dtype=float)
    s = simio.loc[simio["scenario"] == "S1", "VolumeA"].to_numpy(dtype=float)
    expected_diff = p.mean() - s.mean()
    vp, vs = p.var(ddof=1), s.var(ddof=1)
    expected_se = math.sqrt(vp / 30 + vs / 30)
    expected_df = expected_se**4 / ((vp / 30) ** 2 / 29 + (vs / 30) ** 2 / 29)
    expected_t = stats.t.ppf(0.975, expected_df)

    assert row.n_python == 30
    assert row.n_simio == 30
    assert row.mean_diff == pytest.approx(expected_diff)
    assert row.se == pytest.approx(expected_se)
    assert row.df == pytest.approx(expected_df)
    assert row.t_critical == pytest.approx(expected_t)
    assert row.ci95_low == pytest.approx(expected_diff - expected_t * expected_se)
    assert row.ci95_high == pytest.approx(expected_diff + expected_t * expected_se)
    assert row.delta == pytest.approx(0.01 * abs(s.mean()))


def test_welch_unpaired_accepts_common_calendar_reference_mean() -> None:
    python, simio = _independent_frames(python_shift=-10.0, noise=2.0)

    result = welch_unpaired(
        python, simio, "VolumeA", reference_means={"S1": 2_000.0}
    )
    row = result.iloc[0]

    assert row.delta == pytest.approx(20.0)


def test_welch_unpaired_verdict_categories() -> None:
    cases = {
        "equivalent": _independent_frames(python_shift=0.5, noise=0.0),
        "inconclusive_precision": _independent_frames(python_shift=0.5, noise=200.0),
        "inconclusive_weak_bias": _independent_frames(python_shift=15.0, noise=35.0),
        "differs": _independent_frames(python_shift=100.0, noise=2.0),
    }
    verdicts = {}
    for name, (python, simio) in cases.items():
        row = welch_unpaired(python, simio, "VolumeA").iloc[0]
        verdicts[name] = str(row.verdict)

    assert verdicts["equivalent"] == "equivalent"
    assert verdicts["inconclusive_precision"] == "inconclusive"
    assert verdicts["inconclusive_weak_bias"] == "inconclusive"
    assert verdicts["differs"] == "differs"


def test_welch_unpaired_equivalence_decision() -> None:
    python, simio = _independent_frames(python_shift=-10.0, noise=2.0)
    outside = welch_unpaired(python, simio, "VolumeA").iloc[0]
    assert bool(outside.equivalent) is False

    python_close, simio_close = _independent_frames(python_shift=0.5, noise=0.0)
    inside = welch_unpaired(python_close, simio_close, "VolumeA").iloc[0]
    assert bool(inside.equivalent) is True
    assert inside.ci95_low >= -inside.delta
    assert inside.ci95_high <= inside.delta


# ---------------------------------------------------------------------------
# 套利关闭对照
# ---------------------------------------------------------------------------


def test_arb_control_effects_known_paired_differences() -> None:
    controls = ("S1", "S3", "ArbOffS1", "ArbOffS3")

    def values(scenario: str, seed: int) -> dict[str, float]:
        t = float(seed - 20261026)
        if scenario in ("ArbOffS1", "ArbOffS3"):
            return {
                "VolumeA": 1_000.0 + t,
                "ReserveA": 900_000.0 + t,
                "ReserveB": 1_900_000.0 + t,
                "PassiveVsHoldPct": 1.0 + t,
                "ArbTrades": 0.0,
            }
        return {
            "VolumeA": 1_005.0 + t,
            "ReserveA": 900_010.0 + t,
            "ReserveB": 1_900_020.0 + t,
            "PassiveVsHoldPct": 1.2 + t,
            "ArbTrades": 100.0,
        }

    frame = _frame(controls, n=30, value_fn=values)
    result = arb_control_effects(frame)

    assert len(result) == 10
    assert set(result["metric"]) == {
        "VolumeA",
        "ReserveA",
        "ReserveB",
        "PassiveVsHoldPct",
        "ArbTrades",
    }
    volume = result[
        (result["scenario"] == "S1") & (result["metric"] == "VolumeA")
    ].iloc[0]
    assert volume.control_scenario == "ArbOffS1"
    assert volume.n == 30
    assert volume.mean_diff == pytest.approx(5.0)
    assert volume.sd == pytest.approx(0.0)
    assert volume.ci95_low == pytest.approx(5.0)
    assert volume.ci95_high == pytest.approx(5.0)
    assert volume.unit == "枚 A"
    arb = result[(result["scenario"] == "S1") & (result["metric"] == "ArbTrades")].iloc[0]
    assert arb.mean_diff == pytest.approx(100.0)
    assert arb.unit == "计数"


# ---------------------------------------------------------------------------
# 跨实现效应
# ---------------------------------------------------------------------------


def _effects_table(
    shift: float = 0.0, se: float = 0.1, s1_mean: float = 100.0
) -> pd.DataFrame:
    rows = []
    for index, effect in enumerate(EFFECT_NAMES):
        estimate = float(index + 1) + shift
        rows.append(
            {
                "metric": "VolumeA",
                "effect": effect,
                "unit": "枚 A",
                "n": 30,
                "estimate": estimate,
                "se": se,
                "t_critical": T975_29,
                "ci95_low": estimate - T975_29 * se,
                "ci95_high": estimate + T975_29 * se,
                "std_effect": estimate / se,
                "rel_s1_pct": 100.0 * estimate / s1_mean,
                "s1_mean": s1_mean,
            }
        )
    return pd.DataFrame(rows)


def test_cross_implementation_effects_identical_is_equivalent() -> None:
    table = _effects_table()
    result = cross_implementation_effects(table, table.copy())

    assert len(result) == len(EFFECT_NAMES)
    assert result["effect_diff"].eq(0.0).all()
    # 两套估计来自同一批日历但本函数只拿到汇总标准误，使用保守的 Welch 合成。
    assert result["se"].gt(0.0).all()
    assert result["equivalent"].all()


def test_cross_implementation_effects_uses_paired_calendar_differences() -> None:
    python = _effects_table()
    simio = _effects_table()
    per_calendar = {
        (metric, effect): tuple(float(value) for value in np.arange(30, dtype=float))
        for metric in python["metric"].unique()
        for effect in EFFECT_NAMES
    }
    python.attrs["per_calendar"] = per_calendar
    simio.attrs["per_calendar"] = {
        key: tuple(value + 0.01 for value in values)
        for key, values in per_calendar.items()
    }

    result = cross_implementation_effects(python, simio)
    row = result[result["effect"] == "fee"].iloc[0]

    assert row.effect_diff == pytest.approx(-0.01)
    assert row.se == pytest.approx(0.0)
    assert row.ci95_low == pytest.approx(-0.01)
    assert row.ci95_high == pytest.approx(-0.01)
    assert bool(row.equivalent) is True


def test_cross_implementation_effects_detects_large_difference() -> None:
    python = _effects_table(shift=0.0)
    simio = _effects_table(shift=-50.0)
    result = cross_implementation_effects(python, simio)
    row = result[result["effect"] == "fee"].iloc[0]

    assert row.effect_diff == pytest.approx(50.0)
    assert row.delta == pytest.approx(1.0)  # 1% of s1_mean=100
    assert bool(row.equivalent) is False


# ---------------------------------------------------------------------------
# analyze_all 与 CLI
# ---------------------------------------------------------------------------


CALENDAR_TABLES = ("TradeInputs", "AddInputs", "RemoveInputs", "MarketInputs")
COMMON_SEEDS = tuple(range(20261026, 20261056))
PYTHON_INDEPENDENT_SEEDS = tuple(range(20271026, 20271056))
SIMIO_INDEPENDENT_SEEDS = tuple(range(20281026, 20281056))


def _write_common_fixture(
    directory: Path, source: str, *, seed_start: int = 20261026
) -> Path:
    cells = _cell_values()
    scenarios = (*SIGNS, "ArbOffS1", "ArbOffS3")

    def values(scenario: str, seed: int) -> dict[str, float]:
        t = float(seed - seed_start)
        if scenario == "ArbOffS1":
            return {"VolumeA": cells["S1"] - 5.0 + t, "ArbTrades": 0.0}
        if scenario == "ArbOffS3":
            return {"VolumeA": cells["S3"] - 5.0 + t, "ArbTrades": 0.0}
        factor = 1.0 if source == "simio" else 1.001
        return {"VolumeA": factor * cells[scenario] + t, "ArbTrades": 100.0 + t}

    frame = _frame(scenarios, n=30, value_fn=values, seed_start=seed_start)
    return _write_csv(directory / f"{source}.csv", frame)


def _write_independent_fixture(
    directory: Path, source: str, shift: float, *, seed_start: int
) -> Path:
    cells = _cell_values()

    def values(scenario: str, _seed: int) -> dict[str, float]:
        base = cells.get(scenario, 0.0)
        return {"VolumeA": base + shift}

    frame = _frame(
        (*SIGNS, "ArbOffS1", "ArbOffS3"),
        n=30,
        value_fn=values,
        seed_start=seed_start,
    )
    return _write_csv(directory / f"{source}.csv", frame)


def _write_calendar(directory: Path, *, amount: str = "2.0") -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    for name in CALENDAR_TABLES:
        (directory / f"{name}.csv").write_text(
            f"Time,RunID,Class,Direction,Amount,Price\n0,1,0,0,0,{amount}\n",
            encoding="utf-8",
        )
    return directory


def _write_model(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"fixture model bytes")
    return path


def _write_python_experiment(
    evidence_dir: Path,
    csv_path: Path,
    mode: str,
    seeds: tuple[int, ...],
    **overrides: object,
) -> None:
    payload: dict[str, object] = {
        "spec_version": "1.0.0",
        "calendar_mode": mode,
        "seeds": list(seeds),
        "results_sha256": sha256_file(csv_path),
        "rows": len(pd.read_csv(csv_path, encoding="utf-8-sig")),
    }
    payload.update(overrides)
    (evidence_dir / "experiment.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _write_simio_manifest(
    evidence_dir: Path,
    csv_path: Path,
    calendar_dir: Path,
    model_file: Path,
    mode: str,
    seed_base: int,
    **overrides: object,
) -> None:
    frame = pd.read_csv(csv_path, encoding="utf-8-sig")
    payload: dict[str, object] = {
        "spec_version": "1.0.0",
        "model_file": str(model_file),
        "model_sha256": sha256_file(model_file),
        "simio_version": "21.298.57236.0",
        "calendar_mode": mode,
        "calendar_seed_base": seed_base,
        "calendar_set_sha256": calendar_set_sha256(calendar_dir),
        "scenario_grid": sorted(frame["scenario"].unique().tolist()),
        "replication_counts": frame.groupby("scenario").size().astype(int).to_dict(),
        "input_table_row_counts": {name: 1 for name in CALENDAR_TABLES},
        "exported_at": "2026-12-04T00:00:00+00:00",
        "operator": "pytest",
        "seed_semantics": "seed 是日历标签（calendar label），不是 Simio 随机数种子",
        "results_sha256": sha256_file(csv_path),
        "results_rows": int(len(frame)),
    }
    payload.update(overrides)
    (evidence_dir / "manifest.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _build_common_evidence(
    tmp_path: Path,
) -> tuple[Path, Path, Path, Path]:
    python_dir = tmp_path / "common" / "python"
    simio_dir = tmp_path / "common" / "simio"
    python_csv = _write_common_fixture(python_dir, "python")
    simio_csv = _write_common_fixture(simio_dir, "simio")
    calendar_dir = _write_calendar(tmp_path / "calendars" / "common")
    model_file = _write_model(tmp_path / "model.spfx")
    _write_python_experiment(python_dir, python_csv, "common", COMMON_SEEDS)
    _write_simio_manifest(
        simio_dir, simio_csv, calendar_dir, model_file, "common", COMMON_SEEDS[0]
    )
    return python_csv, simio_csv, calendar_dir, model_file


def _build_independent_evidence(
    tmp_path: Path,
) -> tuple[Path, Path, Path, Path]:
    python_dir = tmp_path / "independent" / "python"
    simio_dir = tmp_path / "independent" / "simio"
    python_csv = _write_independent_fixture(
        python_dir, "python", 0.0, seed_start=PYTHON_INDEPENDENT_SEEDS[0]
    )
    simio_csv = _write_independent_fixture(
        simio_dir, "simio", 0.01, seed_start=SIMIO_INDEPENDENT_SEEDS[0]
    )
    calendar_dir = _write_calendar(tmp_path / "calendars" / "independent")
    model_file = _write_model(tmp_path / "model.spfx")
    _write_python_experiment(
        python_dir, python_csv, "independent", PYTHON_INDEPENDENT_SEEDS
    )
    _write_simio_manifest(
        simio_dir,
        simio_csv,
        calendar_dir,
        model_file,
        "independent",
        SIMIO_INDEPENDENT_SEEDS[0],
    )
    return python_csv, simio_csv, calendar_dir, model_file


def test_analyze_all_writes_expected_files_and_rows(tmp_path: Path) -> None:
    python_common, simio_common, common_calendar, _ = _build_common_evidence(tmp_path)
    python_independent, simio_independent, independent_calendar, _ = (
        _build_independent_evidence(tmp_path)
    )
    output_dir = tmp_path / "analysis"

    result = analyze_all(
        python_common,
        simio_common,
        python_independent,
        simio_independent,
        output_dir,
        common_calendar_dir=common_calendar,
        independent_calendar_dir=independent_calendar,
    )

    expected_files = {
        "cell_means.csv",
        "factorial_effects.csv",
        "anova.csv",
        "independent_welch.csv",
        "arb_control_effects.csv",
        "cross_implementation_effects.csv",
        "summary.json",
        "README.md",
    }
    assert {path.name for path in output_dir.iterdir()} == expected_files

    assert len(result.cell_means) == 8 * 60
    assert len(result.factorial_effects) == 8 * 60
    assert set(result.factorial_effects["effect"]) == set(EFFECT_NAMES)
    assert result.anova["metric"].nunique() == 60
    assert len(result.anova) == 60 * 8
    assert len(result.independent_welch) == 8 * 60
    assert len(result.arb_control_effects) == 10
    assert len(result.cross_implementation_effects) == 8 * 60
    assert set(result.independent_welch["bh_reject"].unique()) <= {True, False}
    assert set(result.independent_welch["verdict"].unique()) == {"equivalent"}

    summary = json.loads((output_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["factorial_effects"]["rows"] == 480
    assert summary["anova"]["metrics"] == 60
    assert summary["independent_welch"]["status"] == "complete"
    assert summary["independent_welch"]["equivalent_count"] == 480
    assert summary["independent_welch"]["equivalent_ratio"] == pytest.approx(1.0)
    assert len(summary["independent_welch"]["equivalent_metrics"]) == 60
    assert summary["independent_welch"]["non_equivalent_metrics"] == []
    assert summary["independent_welch"]["verdict_counts"] == {
        "equivalent": 480,
        "inconclusive": 0,
        "differs": 0,
    }
    assert summary["cross_implementation"]["rows"] == 480
    assert summary["factorial_source"] == "python_common"

    for name in expected_files:
        assert (output_dir / name).stat().st_size > 0


def test_analyze_all_skips_independent_when_simio_evidence_missing(tmp_path: Path) -> None:
    python_common, simio_common, common_calendar, _ = _build_common_evidence(tmp_path)
    python_independent = _write_independent_fixture(
        tmp_path / "independent" / "python",
        "python",
        0.0,
        seed_start=PYTHON_INDEPENDENT_SEEDS[0],
    )
    _write_python_experiment(
        tmp_path / "independent" / "python",
        python_independent,
        "independent",
        PYTHON_INDEPENDENT_SEEDS,
    )

    result = analyze_all(
        python_common,
        simio_common,
        python_independent,
        None,
        tmp_path / "analysis",
        common_calendar_dir=common_calendar,
    )

    assert len(result.independent_welch) == 0
    summary = json.loads(
        (tmp_path / "analysis" / "summary.json").read_text(encoding="utf-8")
    )
    assert summary["independent_welch"]["status"] == "skipped"
    assert "simio" in summary["independent_welch"]["reason"].lower()
    header = (tmp_path / "analysis" / "independent_welch.csv").read_text(
        encoding="utf-8-sig"
    ).splitlines()[0]
    assert "scenario" in header and "metric" in header


def test_analyze_all_rejects_schema_violation(tmp_path: Path) -> None:
    python_common, simio_common, common_calendar, _ = _build_common_evidence(tmp_path)
    broken = pd.read_csv(python_common, encoding="utf-8-sig").drop(columns=["VolumeA"])
    _write_csv(python_common, broken)

    with pytest.raises(SchemaError, match="缺少"):
        analyze_all(
            python_common,
            simio_common,
            None,
            None,
            tmp_path / "analysis",
            common_calendar_dir=common_calendar,
        )


def test_analyze_all_requires_a_simio_manifest(tmp_path: Path) -> None:
    python_common, simio_common, common_calendar, _ = _build_common_evidence(tmp_path)
    (simio_common.parent / "manifest.json").unlink()

    with pytest.raises(ManifestError, match="manifest"):
        analyze_all(
            python_common,
            simio_common,
            None,
            None,
            tmp_path / "analysis",
            common_calendar_dir=common_calendar,
        )


def test_analyze_all_rejects_stale_model_or_calendar_hash(tmp_path: Path) -> None:
    python_common, simio_common, common_calendar, model_file = _build_common_evidence(
        tmp_path
    )
    simio_dir = simio_common.parent

    _write_simio_manifest(
        simio_dir,
        simio_common,
        common_calendar,
        model_file,
        "common",
        COMMON_SEEDS[0],
        model_sha256="0" * 64,
    )
    with pytest.raises(StaleManifestError, match="模型"):
        analyze_all(
            python_common,
            simio_common,
            None,
            None,
            tmp_path / "analysis",
            common_calendar_dir=common_calendar,
        )

    _write_simio_manifest(
        simio_dir, simio_common, common_calendar, model_file, "common", COMMON_SEEDS[0]
    )
    other_calendar = _write_calendar(
        tmp_path / "calendars" / "other_common", amount="3.0"
    )
    with pytest.raises(StaleManifestError, match="日历"):
        analyze_all(
            python_common,
            simio_common,
            None,
            None,
            tmp_path / "analysis",
            common_calendar_dir=other_calendar,
        )


def test_analyze_all_rejects_common_seed_pair_mismatch(tmp_path: Path) -> None:
    python_common, simio_common, common_calendar, model_file = _build_common_evidence(
        tmp_path
    )
    frame = pd.read_csv(simio_common, encoding="utf-8-sig")
    mask = (frame["scenario"] == "S1") & (frame["seed"] == COMMON_SEEDS[-1])
    frame.loc[mask, "seed"] = 20269999
    _write_csv(simio_common, frame)
    _write_simio_manifest(
        simio_common.parent,
        simio_common,
        common_calendar,
        model_file,
        "common",
        COMMON_SEEDS[0],
    )

    with pytest.raises(ValueError, match="配对|日历"):
        analyze_all(
            python_common,
            simio_common,
            None,
            None,
            tmp_path / "analysis",
            common_calendar_dir=common_calendar,
        )


def test_analyze_all_rejects_independent_seed_mismatch(tmp_path: Path) -> None:
    python_common, simio_common, common_calendar, _ = _build_common_evidence(tmp_path)
    python_independent, simio_independent, independent_calendar, _ = (
        _build_independent_evidence(tmp_path)
    )
    frame = pd.read_csv(python_independent, encoding="utf-8-sig")
    frame["seed"] = [
        SIMIO_INDEPENDENT_SEEDS[index % 30] for index in range(len(frame))
    ]
    _write_csv(python_independent, frame)
    _write_python_experiment(
        python_independent.parent,
        python_independent,
        "independent",
        PYTHON_INDEPENDENT_SEEDS,
    )

    with pytest.raises(ValueError, match="独立|20271026"):
        analyze_all(
            python_common,
            simio_common,
            python_independent,
            simio_independent,
            tmp_path / "analysis",
            common_calendar_dir=common_calendar,
            independent_calendar_dir=independent_calendar,
        )


def test_analyze_cli_writes_outputs(tmp_path: Path) -> None:
    python_common, simio_common, common_calendar, _ = _build_common_evidence(tmp_path)
    output_dir = tmp_path / "analysis"

    main(
        [
            "analyze",
            "--common-python",
            str(python_common),
            "--common-simio",
            str(simio_common),
            "--common-calendar-dir",
            str(common_calendar),
            "--output-dir",
            str(output_dir),
        ]
    )

    assert (output_dir / "summary.json").is_file()
    assert (output_dir / "factorial_effects.csv").is_file()


def test_analyze_cli_exits_nonzero_on_schema_failure(tmp_path: Path) -> None:
    python_common, simio_common, common_calendar, _ = _build_common_evidence(tmp_path)
    broken = pd.read_csv(python_common, encoding="utf-8-sig").drop(columns=["VolumeA"])
    _write_csv(python_common, broken)

    with pytest.raises(SystemExit) as exc_info:
        main(
            [
                "analyze",
                "--common-python",
                str(python_common),
                "--common-simio",
                str(simio_common),
                "--common-calendar-dir",
                str(common_calendar),
                "--output-dir",
                str(tmp_path / "analysis"),
            ]
        )

    assert exc_info.value.code == 1


# ---------------------------------------------------------------------------
# 真实证据（无文件 skip；不伪造）
# ---------------------------------------------------------------------------


@pytest.mark.alignment
def test_real_evidence_factorial_analysis(tmp_path: Path) -> None:
    common_python = (
        REPO_ROOT
        / "simio"
        / "results"
        / "revised"
        / "python"
        / "common"
        / "Python逐次运行结果.csv"
    )
    common_simio = (
        REPO_ROOT
        / "simio"
        / "results"
        / "revised"
        / "common"
        / "Simio逐次运行结果.csv"
    )
    independent_python = (
        REPO_ROOT
        / "simio"
        / "results"
        / "revised"
        / "python"
        / "independent"
        / "Python逐次运行结果.csv"
    )
    independent_simio = (
        REPO_ROOT
        / "simio"
        / "results"
        / "revised"
        / "independent"
        / "Simio逐次运行结果.csv"
    )

    missing_common = [
        path for path in (common_python, common_simio) if not path.is_file()
    ]
    if missing_common:
        pytest.skip(f"缺少真实共同日历证据: {', '.join(str(path) for path in missing_common)}")

    result = analyze_all(
        common_python,
        common_simio,
        independent_python if independent_python.is_file() else None,
        independent_simio if independent_simio.is_file() else None,
        tmp_path / "analysis",
    )

    assert len(result.cell_means) == 8 * 60
    assert set(result.cell_means["scenario"]) == set(FORMAL_SCENARIO_NAMES)
    assert len(result.factorial_effects) == 8 * 60
    assert set(result.factorial_effects["effect"]) == set(EFFECT_NAMES)
    assert result.anova["metric"].nunique() == 60
    assert len(result.anova) == 60 * 8
    assert set(result.anova["source"]) == set(ANOVA_SOURCES)
    assert len(result.arb_control_effects) == 10
    assert len(result.cross_implementation_effects) == 8 * 60

    summary = json.loads(
        (tmp_path / "analysis" / "summary.json").read_text(encoding="utf-8")
    )
    if independent_simio.is_file():
        assert summary["independent_welch"]["status"] == "complete"
        assert len(result.independent_welch) == 8 * 60
        assert summary["independent_welch"]["equivalent_ratio"] is not None
        assert summary["independent_welch"]["equivalent_count"] == int(
            result.independent_welch["equivalent"].sum()
        )
        assert isinstance(
            summary["independent_welch"]["non_equivalent_metrics"], list
        )
    else:
        assert summary["independent_welch"]["status"] == "skipped"
        assert len(result.independent_welch) == 0
        assert "独立" in summary["independent_welch"]["reason"]
