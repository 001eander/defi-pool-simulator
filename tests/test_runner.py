"""实验运行器与 CLI 输出契约、共同日历共享与可复现性测试。"""

import hashlib
import json

import pandas as pd

from defi_pool_simulator.__main__ import main
from defi_pool_simulator.metrics import METRIC_COLUMNS
from defi_pool_simulator.parameters import (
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

S1 = FORMAL_SCENARIOS[0]
S2 = FORMAL_SCENARIOS[1]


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
