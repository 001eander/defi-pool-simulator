"""T10a：X1–X10 极端值场景、Python 检查与共享运行包契约。

这些测试只走 ``extreme`` 的公共入口：构造场景、运行 Python、写运行包。
断言类别型结果精确、连续型结果落在预注册区间，并确认边界场景独立归档。
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from defi_pool_simulator.contract import EXPECTED_RESULT_COLUMNS
from defi_pool_simulator.extreme import (
    EXTREME_SEED_BASE,
    build_extreme_scenarios,
    run_extreme_python,
    scenario_tables,
    write_extreme_pack,
)

REPO_ROOT = Path(__file__).resolve().parents[1]

TABLE_COLUMNS = ["Time", "RunID", "Class", "Direction", "Amount", "Price"]
TRADE_COLUMNS = [*TABLE_COLUMNS, "HighMixClass", "HighMixAmount"]
MARKET_COLUMNS = [*TABLE_COLUMNS, "HighVolPrice"]


@pytest.fixture(scope="module")
def extreme_run(tmp_path_factory):
    output = tmp_path_factory.mktemp("extreme_python")
    return run_extreme_python(output)


@pytest.fixture(scope="module")
def checks_by_key(extreme_run):
    frame = extreme_run.checks_frame
    return {(row.scenario, row.check): row for row in frame.itertuples()}


def _check(checks_by_key, scenario: str, name: str):
    try:
        return checks_by_key[(scenario, name)]
    except KeyError as error:  # pragma: no cover - failure aid
        available = sorted(key for key in checks_by_key if key[0] == scenario)
        raise AssertionError(
            f"场景 {scenario} 缺少检查 {name}；已有 {available}"
        ) from error


def test_extreme_runs_have_74_columns_and_one_row_per_subscenario(extreme_run) -> None:
    scenarios = build_extreme_scenarios()
    runs = extreme_run.runs_frame

    assert len(scenarios) >= 12
    assert len(runs) == len(scenarios)
    assert list(runs.columns) == list(EXPECTED_RESULT_COLUMNS)
    assert set(runs["scenario"]) == {scenario.name for scenario in scenarios}

    # 边界场景使用统一标签块：90000000 + CalendarRun（1..16 → 90000001..90000016）。
    expected_seeds = {
        scenario.name: EXTREME_SEED_BASE + scenario.run_id for scenario in scenarios
    }
    assert dict(zip(runs["scenario"], runs["seed"], strict=True)) == expected_seeds
    assert set(runs["seed"]) == set(range(90_000_001, 90_000_017))


def test_every_extreme_check_passes(extreme_run) -> None:
    checks = extreme_run.checks_frame
    failures = checks.loc[~checks["passed"]]
    assert failures.empty, failures.to_string(index=False)
    assert len(checks) > 40


def test_x1_near_zero_trade(checks_by_key) -> None:
    assert _check(checks_by_key, "X1", "success").actual == "1"
    assert _check(checks_by_key, "X1", "slippage_near_zero").passed
    assert _check(checks_by_key, "X1", "xy_product").passed


def test_x2_oversized_trade_is_slippage_rejected(checks_by_key) -> None:
    assert _check(checks_by_key, "X2", "success").actual == "0"
    assert _check(checks_by_key, "X2", "slip_reject").actual == "1"
    assert _check(checks_by_key, "X2", "reserve_unchanged").passed
    assert _check(checks_by_key, "X2", "slippage_above_tolerance").passed


def test_x3_three_percent_boundary_is_exact(checks_by_key) -> None:
    assert _check(checks_by_key, "X3", "success").actual == "1"
    assert _check(checks_by_key, "X3", "slip_reject").actual == "1"
    assert _check(checks_by_key, "X3", "small_slippage_below_tolerance").passed
    assert _check(checks_by_key, "X3", "medium_slippage_above_tolerance").passed
    assert _check(checks_by_key, "X3", "reserve_matches_out_formula").passed


def test_x4_excess_removal_keeps_one_share_and_proportional_reserves(checks_by_key) -> None:
    assert _check(checks_by_key, "X4", "shares_at_floor").passed
    assert _check(checks_by_key, "X4", "lp_removes_one").passed
    assert _check(checks_by_key, "X4", "lp_shortfall_positive").passed
    proportional = _check(checks_by_key, "X4", "post_removal_reserves_proportional")
    assert proportional.passed, proportional.actual
    assert _check(checks_by_key, "X4", "post_removal_shares_one").passed
    assert _check(checks_by_key, "X4", "reserves_positive").passed
    assert _check(checks_by_key, "X4", "reserve_errors").passed


def test_x5_zero_volatility_has_no_arbitrage(checks_by_key) -> None:
    assert _check(checks_by_key, "X5", "external_price_flat").passed
    assert _check(checks_by_key, "X5", "arb_trades_zero").passed
    assert _check(checks_by_key, "X5", "loss_zero").passed
    assert _check(checks_by_key, "X5", "theory_il_zero").passed
    assert _check(checks_by_key, "X5", "snapshots_flat").passed


def test_x6_price_floor_and_ceiling(checks_by_key) -> None:
    for scenario in ("X6a", "X6b"):
        assert _check(checks_by_key, scenario, "external_price_floor").passed
        assert _check(checks_by_key, scenario, "theory_il_analytic").passed
        assert _check(checks_by_key, scenario, "theory_il_high").passed
        assert _check(checks_by_key, scenario, "ideal_pool_finite").passed
        assert _check(checks_by_key, scenario, "passive_share_finite").passed


def test_x7_second_removal_is_skipped_without_changing_reserves(checks_by_key) -> None:
    assert _check(checks_by_key, "X7", "shares_at_floor").passed
    assert _check(checks_by_key, "X7", "lp_removes_one").passed
    assert _check(checks_by_key, "X7", "lp_skipped_one").passed
    assert _check(checks_by_key, "X7", "second_removal_no_reserve_change").passed
    assert _check(checks_by_key, "X7", "lp_shortfall_accumulated").passed
    assert _check(checks_by_key, "X7", "reserve_errors").passed


def test_x8_high_mix_conserves_counts_and_notional(checks_by_key) -> None:
    assert _check(checks_by_key, "X8mix", "nominal_totals_conserved").passed
    assert _check(checks_by_key, "X8mix", "large_count_formula").passed
    assert _check(checks_by_key, "X8mix", "promoted_sizes_in_range").passed
    assert _check(checks_by_key, "X8base", "order_demand_conserved").passed
    assert _check(checks_by_key, "X8base", "order_demand_atob_conserved").passed
    assert _check(checks_by_key, "X8base", "arrivals_conserved").passed


def test_x9_arbitrage_fixed_cost_boundary(checks_by_key) -> None:
    assert _check(checks_by_key, "X9a", "arb_trades_expected").actual == "0"
    assert _check(checks_by_key, "X9b", "arb_trades_expected").actual == "1"
    for scenario in ("X9a", "X9b"):
        assert _check(checks_by_key, scenario, "t0_no_arb").passed
        assert _check(checks_by_key, scenario, "profit_boundary").passed
        assert _check(checks_by_key, scenario, "at_most_one_per_hour").passed
    assert _check(checks_by_key, "X9b", "gap_narrowed").passed


def test_x10_arbitrage_on_off_and_off_equality(checks_by_key) -> None:
    assert _check(checks_by_key, "X10S1on", "arb_trades_positive").passed
    assert _check(checks_by_key, "X10S3on", "arb_trades_positive").passed
    assert _check(checks_by_key, "X10S1off", "arb_trades_zero").passed
    assert _check(checks_by_key, "X10S3off", "arb_trades_zero").passed
    assert _check(checks_by_key, "X10S1off", "off_volume_equal").passed
    assert _check(checks_by_key, "X10S1off", "off_reserves_equal").passed


def test_extreme_outputs_are_written_and_checks_have_required_columns(extreme_run) -> None:
    # 模块级 fixture 的输出目录里已经写盘；这里验证返回对象与 CSV 一致。
    assert extreme_run.runs_path.is_file()
    assert extreme_run.checks_path.is_file()

    runs = pd.read_csv(extreme_run.runs_path, encoding="utf-8-sig")
    checks = pd.read_csv(extreme_run.checks_path, encoding="utf-8-sig")
    assert list(runs.columns) == list(EXPECTED_RESULT_COLUMNS)
    assert list(checks.columns) == [
        "scenario",
        "check",
        "expected",
        "actual",
        "passed",
        "kind",
    ]
    assert len(runs) == len(extreme_run.runs_frame)
    assert len(checks) == len(extreme_run.checks_frame)


def test_extreme_pack_tables_match_scenario_tables(tmp_path) -> None:
    pack = write_extreme_pack(tmp_path)
    scenarios = build_extreme_scenarios()
    expected_columns = {
        "TradeInputs": TRADE_COLUMNS,
        "AddInputs": TABLE_COLUMNS,
        "RemoveInputs": TABLE_COLUMNS,
        "MarketInputs": MARKET_COLUMNS,
    }

    frames = {
        name: pd.read_csv(tmp_path / f"{name}.csv", encoding="utf-8-sig")
        for name in expected_columns
    }
    for name, columns in expected_columns.items():
        assert list(frames[name].columns) == columns
        assert len(frames[name]) == pack.row_counts[name]

    # 每个子场景在 MarketInputs 中恰好 169 行，RunID 覆盖全部子场景。
    market = frames["MarketInputs"]
    market_counts = market.groupby("RunID").size().to_dict()
    assert set(market_counts) == {scenario.run_id for scenario in scenarios}
    assert set(market_counts.values()) == {169}

    for scenario in scenarios:
        for table_name in expected_columns:
            actual = frames[table_name].loc[
                frames[table_name]["RunID"] == scenario.run_id
            ].reset_index(drop=True)
            expected = scenario_tables(scenario)[table_name]
            pd.testing.assert_frame_equal(
                actual,
                expected,
                check_dtype=False,
                obj=f"{scenario.name}/{table_name}",
            )

    manifest = json.loads((tmp_path / "scenarios.json").read_text(encoding="utf-8"))
    assert manifest["pack"] == "extreme"
    assert [item["name"] for item in manifest["scenarios"]] == [
        scenario.name for scenario in scenarios
    ]
    for item, scenario in zip(manifest["scenarios"], scenarios, strict=True):
        assert item["x_id"] == scenario.x_id
        assert item["calendar_run"] == scenario.run_id
        assert item["expected"], scenario.name
        assert set(item["controls"]) == {
            "FeeRate",
            "HighVolatility",
            "HighLargeMix",
            "EnableArbitrage",
            "ArbFixedCostB",
            "CustomerTolerance",
        }

    readme = (tmp_path / "README.md").read_text(encoding="utf-8")
    assert "Extreme" in readme
    assert "边界场景" in readme


def test_extreme_pack_is_reproducible(tmp_path) -> None:
    first = write_extreme_pack(tmp_path / "first")
    second = write_extreme_pack(tmp_path / "second")

    assert first.sha256 == second.sha256
    for name, digest in first.sha256.items():
        assert (tmp_path / "first" / name).is_file()
        assert (tmp_path / "second" / name).is_file()
        assert digest == first.sha256[name]
