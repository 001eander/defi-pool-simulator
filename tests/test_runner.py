"""实验运行器与 CLI 输出契约、共同日历共享与可复现性测试。"""

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

from defi_pool_simulator.__main__ import main
from defi_pool_simulator.calendar import EventKind, build_calendar
from defi_pool_simulator.metrics import METRIC_COLUMNS, SNAPSHOT_COLUMNS
from defi_pool_simulator.parameters import (
    ALL_SCENARIOS,
    CONTROL_SCENARIOS,
    FORMAL_SCENARIOS,
    CalendarSet,
    SimulationParameters,
    seeds_for,
)
from defi_pool_simulator.runner import (
    parse_scenario_names,
    parse_seed_spec,
    run_experiment,
    write_outputs,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
ARCHIVED_SIMIO_RESULTS = (
    REPO_ROOT / "simio" / "results" / "revised" / "Simio逐次运行结果.csv"
)
EVIDENCE_DIRS = {
    "common": REPO_ROOT / "simio" / "results" / "revised" / "python" / "common",
    "independent": REPO_ROOT
    / "simio"
    / "results"
    / "revised"
    / "python"
    / "independent",
}

S1 = FORMAL_SCENARIOS[0]
S2 = FORMAL_SCENARIOS[1]
S3 = FORMAL_SCENARIOS[2]
S4 = FORMAL_SCENARIOS[3]


def test_run_experiment_shares_one_calendar_across_scenarios() -> None:
    params = SimulationParameters()

    experiment = run_experiment((S1, S2), (20261026,), CalendarSet.COMMON, params)

    assert len(experiment.runs) == 2
    assert experiment.runs_frame["seed"].tolist() == [20261026, 20261026]
    assert experiment.runs_frame["Arrivals"].nunique() == 1
    assert experiment.runs_frame["VolumeA"].nunique() == 2
    assert set(experiment.runs_frame.columns) == {
        "scenario",
        "seed",
        "input_id",
        "fee",
        "sigma",
        "mix_level",
        "arbitrage_enabled",
        *METRIC_COLUMNS,
    }
    assert len(experiment.snapshots) == 2 * 169


def test_write_outputs_emits_the_documented_artifacts(tmp_path) -> None:
    params = SimulationParameters()

    experiment = run_experiment((S1,), (20261026,), CalendarSet.COMMON, params)
    write_outputs(experiment, tmp_path)

    runs_path = tmp_path / "Python逐次运行结果.csv"
    snapshots_path = tmp_path / "snapshots.csv"
    summary_path = tmp_path / "方案汇总.csv"
    manifest_path = tmp_path / "experiment.json"
    for path in (runs_path, snapshots_path, summary_path, manifest_path):
        assert path.exists()

    runs = pd.read_csv(runs_path)
    snapshots = pd.read_csv(snapshots_path)
    summary = pd.read_csv(summary_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    assert len(runs) == 1
    assert list(runs.columns) == [
        "scenario",
        "seed",
        "input_id",
        "fee",
        "sigma",
        "mix_level",
        "arbitrage_enabled",
        *METRIC_COLUMNS,
    ]
    assert len(snapshots) == 169
    assert {"scenario", "seed", "time_h"} <= set(snapshots.columns)
    assert set(summary.columns) == {"scenario", "metric", "n", "mean", "std", "ci95", "min", "max"}
    assert manifest["spec_version"] == "1.0.0"
    assert manifest["calendar_mode"] == "common"
    assert manifest["calendar_set"] == "common"
    assert manifest["seed_semantics"] == "calendar label"
    assert manifest["seeds"] == [20261026]
    assert manifest["run_ids"] == {"20261026": 1}
    assert manifest["rows"] == 1
    assert manifest["duration_hours"] == 168
    expected_hash = hashlib.sha256(runs_path.read_bytes()).hexdigest()
    assert manifest["results_sha256"] == expected_hash


def test_independent_manifest_uses_the_spec_calendar_mode(tmp_path) -> None:
    experiment = run_experiment(
        (S1,), (20271026,), CalendarSet.PYTHON_INDEPENDENT, SimulationParameters()
    )
    write_outputs(experiment, tmp_path)

    manifest = json.loads((tmp_path / "experiment.json").read_text(encoding="utf-8"))
    assert manifest["calendar_mode"] == "independent"
    assert manifest["calendar_set"] == "python_independent"
    assert manifest["seeds"] == [20271026]
    assert manifest["run_ids"] == {"20271026": 1}
    assert manifest["seed_semantics"] == "calendar label"


def test_seed_spec_accepts_run_ids_seed_labels_and_all() -> None:
    assert parse_seed_spec("1", CalendarSet.COMMON) == (20261026,)
    assert parse_seed_spec("12", CalendarSet.COMMON) == (20261036,)
    assert parse_seed_spec("20261055", CalendarSet.COMMON) == (20261055,)
    assert parse_seed_spec("1", CalendarSet.PYTHON_INDEPENDENT) == (20271026,)
    assert parse_seed_spec("all", CalendarSet.SIMIO_INDEPENDENT) == seeds_for(
        CalendarSet.SIMIO_INDEPENDENT
    )
    assert [scenario.name for scenario in parse_scenario_names("S1,S3")] == ["S1", "S3"]


def test_cli_run_is_reproducible(tmp_path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"

    main(
        [
            "run",
            "--calendar",
            "common",
            "--scenarios",
            "S1",
            "--seeds",
            "1",
            "--output-dir",
            str(first),
        ]
    )
    main(
        [
            "run",
            "--calendar",
            "common",
            "--scenarios",
            "S1",
            "--seeds",
            "1",
            "--output-dir",
            str(second),
        ]
    )

    first_runs = (first / "Python逐次运行结果.csv").read_bytes()
    second_runs = (second / "Python逐次运行结果.csv").read_bytes()
    assert first_runs == second_runs

    manifest = json.loads((first / "experiment.json").read_text(encoding="utf-8"))
    assert manifest["seeds"] == [20261026]
    assert manifest["rows"] == 1
    runs = pd.read_csv(first / "Python逐次运行结果.csv")
    assert runs.loc[0, "Arrivals"] == 2_099
    assert runs.loc[0, "Snapshots"] == 169


def test_scenario_spec_all_selects_the_full_grid_and_controls() -> None:
    assert parse_scenario_names("all") == ALL_SCENARIOS
    assert [scenario.name for scenario in ALL_SCENARIOS] == [
        "S1",
        "S2",
        "S3",
        "S4",
        "S5",
        "S6",
        "S7",
        "S8",
        "ArbOffS1",
        "ArbOffS3",
    ]
    assert ALL_SCENARIOS[:8] == FORMAL_SCENARIOS
    assert ALL_SCENARIOS[8:] == CONTROL_SCENARIOS


def test_cli_all_scenarios_and_two_seeds_emit_the_grid_contract(tmp_path) -> None:
    output = tmp_path / "grid"

    main(
        [
            "run",
            "--calendar",
            "common",
            "--scenarios",
            "all",
            "--seeds",
            "20261026,20261027",
            "--output-dir",
            str(output),
        ]
    )

    runs = pd.read_csv(
        output / "Python逐次运行结果.csv", encoding="utf-8-sig"
    )
    snapshots = pd.read_csv(output / "snapshots.csv", encoding="utf-8-sig")
    summary = pd.read_csv(output / "方案汇总.csv", encoding="utf-8-sig")
    manifest = json.loads((output / "experiment.json").read_text(encoding="utf-8"))

    archived_columns = list(
        pd.read_csv(ARCHIVED_SIMIO_RESULTS, nrows=0, encoding="utf-8-sig").columns
    )
    assert list(runs.columns) == archived_columns
    assert len(runs) == 10 * 2
    assert runs["scenario"].unique().tolist() == [
        scenario.name for scenario in ALL_SCENARIOS
    ]
    assert runs.groupby("scenario")["seed"].nunique().tolist() == [2] * 10
    assert runs.groupby("scenario")["seed"].apply(list).tolist() == [
        [20261026, 20261027]
    ] * 10
    assert not runs.duplicated(["scenario", "seed", "input_id"]).any()

    assert list(snapshots.columns) == [*SNAPSHOT_COLUMNS, "scenario", "seed"]
    assert len(snapshots) == 20 * 169
    assert snapshots.groupby(["scenario", "seed"]).size().eq(169).all()

    assert len(summary) == 10 * 67
    assert set(summary["scenario"]) == {scenario.name for scenario in ALL_SCENARIOS}
    assert summary.groupby("scenario").size().eq(67).all()

    assert manifest["spec_version"] == "1.0.0"
    assert manifest["calendar_mode"] == "common"
    assert manifest["calendar_set"] == "common"
    assert manifest["seeds"] == [20261026, 20261027]
    assert manifest["run_ids"] == {"20261026": 1, "20261027": 2}
    assert [item["name"] for item in manifest["scenarios"]] == [
        scenario.name for scenario in ALL_SCENARIOS
    ]
    assert manifest["rows"] == 20
    assert manifest["snapshot_rows"] == 20 * 169
    assert manifest["seed_semantics"] == "calendar label"
    assert manifest["results_sha256"] == hashlib.sha256(
        (output / "Python逐次运行结果.csv").read_bytes()
    ).hexdigest()


def test_common_calendars_expose_a_2_5x_high_volatility_path() -> None:
    for seed in seeds_for(CalendarSet.COMMON):
        market = build_calendar(seed).market_table
        assert market["Price"][0] == pytest.approx(2.0)
        assert market["HighVolPrice"][0] == pytest.approx(2.0)
        for hour in range(1, 169):
            low_shock = market["Price"][hour] / market["Price"][hour - 1] - 1.0
            high_shock = (
                market["HighVolPrice"][hour] / market["HighVolPrice"][hour - 1]
                - 1.0
            )
            assert high_shock == pytest.approx(2.5 * low_shock, rel=1e-12, abs=1e-15)


def test_high_volatility_scenarios_read_the_high_vol_price_path() -> None:
    seeds = (20261026, 20261027)
    experiment = run_experiment(
        (S1, S3), seeds, CalendarSet.COMMON, SimulationParameters()
    )

    for seed in seeds:
        calendar = build_calendar(seed)
        low = experiment.snapshots[
            (experiment.snapshots["scenario"] == "S1")
            & (experiment.snapshots["seed"] == seed)
        ]["external_price"].tolist()
        high = experiment.snapshots[
            (experiment.snapshots["scenario"] == "S3")
            & (experiment.snapshots["seed"] == seed)
        ]["external_price"].tolist()

        assert low == pytest.approx(calendar.low_prices)
        assert high == pytest.approx(calendar.high_prices)
        assert high != pytest.approx(low)
        for hour in range(1, 169):
            assert high[hour] / high[hour - 1] - 1.0 == pytest.approx(
                2.5 * (low[hour] / low[hour - 1] - 1.0), rel=1e-12, abs=1e-15
            )


def test_high_mix_grid_preserves_per_direction_counts_and_nominal_a_volume() -> None:
    seeds = (20261026, 20261027)
    experiment = run_experiment(
        (S1, S2, S3, S4), seeds, CalendarSet.COMMON, SimulationParameters()
    )
    frame = experiment.runs_frame.set_index(["scenario", "seed"])

    for seed in seeds:
        calendar = build_calendar(seed)
        trades = [event for event in calendar.events if event.kind is EventKind.TRADE]
        a_to_b = [event for event in trades if event.direction == 1]
        b_to_a = [event for event in trades if event.direction == 2]
        total_a = sum(event.amount_a for event in trades)
        a_to_b_a = sum(event.amount_a for event in a_to_b)
        expected_large = round(len(a_to_b) * 0.2) + round(len(b_to_a) * 0.2)

        for base_name, mix_name in (("S1", "S2"), ("S3", "S4")):
            base = frame.loc[(base_name, seed)]
            mix = frame.loc[(mix_name, seed)]

            assert base["Arrivals"] == mix["Arrivals"] == len(trades)
            assert base["AtoBOrders"] == mix["AtoBOrders"] == len(a_to_b)
            assert base["OrderDemandA"] == mix["OrderDemandA"] == total_a
            assert base["OrderDemandAtoB"] == mix["OrderDemandAtoB"] == a_to_b_a
            assert base["LargeCount"] == sum(
                event.trade_class == 3 for event in trades
            )
            assert mix["LargeCount"] == expected_large


def test_arbitrage_controls_disable_arbitrage_and_keep_the_order_stream() -> None:
    seed = 20261026
    experiment = run_experiment(
        (S1, S3, *CONTROL_SCENARIOS),
        (seed,),
        CalendarSet.COMMON,
        SimulationParameters(),
    )
    frame = experiment.runs_frame.set_index("scenario")

    assert frame.loc["S1", "ArbTrades"] > 0
    assert frame.loc["S3", "ArbTrades"] > 0

    for enabled_name, disabled_name in (("S1", "ArbOffS1"), ("S3", "ArbOffS3")):
        enabled = frame.loc[enabled_name]
        disabled = frame.loc[disabled_name]

        assert disabled["ArbTrades"] == 0
        assert disabled["ArbNetProfitB"] == 0
        assert disabled["ArbGapNarrowed"] == 0
        assert disabled["ArbFeeMarketB"] == 0
        assert disabled["MarketFeeB"] == disabled["CustomerFeeMarketB"]
        assert enabled["ArbFeeMarketB"] > 0

        # 同一日历的普通订单流不受套利开关影响。
        assert disabled["Arrivals"] == enabled["Arrivals"]
        assert disabled["AtoBOrders"] == enabled["AtoBOrders"]
        assert disabled["OrderDemandA"] == enabled["OrderDemandA"]
        assert disabled["OrderDemandAtoB"] == enabled["OrderDemandAtoB"]
        for row in (enabled, disabled):
            assert row["Success"] + row["SlipReject"] + row["StockReject"] == row[
                "Arrivals"
            ]


@pytest.mark.parametrize(
    ("calendar_mode", "calendar_set", "seed_base"),
    [
        ("common", CalendarSet.COMMON, 20261026),
        ("independent", CalendarSet.PYTHON_INDEPENDENT, 20271026),
    ],
)
def test_committed_python_evidence_matches_the_300_run_contract(
    calendar_mode: str, calendar_set: CalendarSet, seed_base: int
) -> None:
    directory = EVIDENCE_DIRS[calendar_mode]
    manifest_path = directory / "experiment.json"
    if not manifest_path.exists():
        pytest.skip(f"证据目录尚未生成：{directory}")

    runs = pd.read_csv(
        directory / "Python逐次运行结果.csv", encoding="utf-8-sig"
    )
    snapshots = pd.read_csv(directory / "snapshots.csv", encoding="utf-8-sig")
    summary = pd.read_csv(directory / "方案汇总.csv", encoding="utf-8-sig")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    archived_columns = list(
        pd.read_csv(ARCHIVED_SIMIO_RESULTS, nrows=0, encoding="utf-8-sig").columns
    )
    expected_seeds = list(seeds_for(calendar_set))
    expected_run_ids = (
        [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, *range(12, 32)]
        if calendar_set is CalendarSet.COMMON
        else list(range(1, 31))
    )

    assert list(runs.columns) == archived_columns
    assert len(runs) == 300
    assert not runs.duplicated(["scenario", "seed", "input_id"]).any()
    assert runs["scenario"].nunique() == 10
    assert runs.groupby("scenario")["seed"].nunique().tolist() == [30] * 10
    assert set(runs["seed"]) == set(expected_seeds)
    assert runs["Snapshots"].eq(169).all()
    assert set(runs.loc[runs["scenario"].str.startswith("ArbOff"), "ArbTrades"]) == {
        0.0
    }
    assert (runs.loc[~runs["scenario"].str.startswith("ArbOff"), "ArbTrades"] > 0).all()

    assert list(snapshots.columns) == [*SNAPSHOT_COLUMNS, "scenario", "seed"]
    assert len(snapshots) == 300 * 169
    assert snapshots.groupby(["scenario", "seed"]).size().eq(169).all()

    assert len(summary) == 10 * 67
    assert summary.groupby("scenario").size().eq(67).all()
    assert (summary["n"] == 30).all()

    assert manifest["spec_version"] == "1.0.0"
    assert manifest["calendar_mode"] == calendar_mode
    assert manifest["calendar_set"] == calendar_set.value
    assert manifest["seeds"] == expected_seeds
    assert list(manifest["run_ids"].values()) == expected_run_ids
    assert [item["name"] for item in manifest["scenarios"]] == [
        scenario.name for scenario in ALL_SCENARIOS
    ]
    assert manifest["rows"] == 300
    assert manifest["snapshot_rows"] == 300 * 169
    assert manifest["seed_semantics"] == "calendar label"
    assert manifest["results_sha256"] == hashlib.sha256(
        (directory / "Python逐次运行结果.csv").read_bytes()
    ).hexdigest()
    assert seed_base == expected_seeds[0]
