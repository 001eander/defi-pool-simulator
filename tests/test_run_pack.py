"""运行包生成器与 Simio 导出拼装的契约测试（不连 Simio）。"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

from defi_pool_simulator.contract import (
    CALENDAR_TABLES,
    EXPECTED_METRIC_COLUMNS,
    EXPECTED_RESULT_COLUMNS,
    calendar_set_sha256,
    load_manifest,
    validate_manifest,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
RUN_PACK_DIR = REPO_ROOT / "simio" / "run_pack"

TABLE_COLUMNS = ["Time", "RunID", "Class", "Direction", "Amount", "Price"]
TRADE_COLUMNS = [*TABLE_COLUMNS, "HighMixClass", "HighMixAmount"]
MARKET_COLUMNS = [*TABLE_COLUMNS, "HighVolPrice"]


def _load_module(name: str):
    path = RUN_PACK_DIR / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"t5_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def generate_module():
    return _load_module("generate_run_pack")


@pytest.fixture(scope="module")
def export_module():
    return _load_module("export_simio_results")


@pytest.fixture(scope="module")
def generated_pack(generate_module, tmp_path_factory):
    output = tmp_path_factory.mktemp("run_pack")
    return generate_module.generate_run_pack(output)


def test_run_pack_writes_both_calendar_sets_and_workspace_files(generated_pack) -> None:
    pack = generated_pack
    assert pack.common.directory.name == "common"
    assert pack.independent.directory.name == "independent"

    expected_columns = {
        "TradeInputs": TRADE_COLUMNS,
        "AddInputs": TABLE_COLUMNS,
        "RemoveInputs": TABLE_COLUMNS,
        "MarketInputs": MARKET_COLUMNS,
    }
    for info in (pack.common, pack.independent):
        for table in CALENDAR_TABLES:
            csv_path = info.directory / f"{table}.csv"
            assert csv_path.is_file()
            frame = pd.read_csv(csv_path, encoding="utf-8-sig")
            assert list(frame.columns) == expected_columns[table]
            assert len(frame) == info.row_counts[table]
        assert info.calendar_set_sha256 == calendar_set_sha256(info.directory)

    common_market = pd.read_csv(pack.common.directory / "MarketInputs.csv", encoding="utf-8-sig")
    independent_market = pd.read_csv(
        pack.independent.directory / "MarketInputs.csv", encoding="utf-8-sig"
    )
    assert set(common_market["RunID"]) == {*range(1, 11), *range(12, 32)}
    assert set(independent_market["RunID"]) == set(range(1, 31))
    assert len(common_market) == 30 * 169
    assert len(independent_market) == 30 * 169

    assert (pack.manifest_template_path).is_file()
    assert (pack.runbook_path).is_file()
    runbook = pack.runbook_path.read_text(encoding="utf-8")
    assert "21.298.57236.0" in runbook
    assert "Revised_ArbOffS1" in runbook
    assert "EnableArbitrage" in runbook
    assert "停止" in runbook


def test_common_and_independent_seed_blocks_do_not_overlap(
    generated_pack,
) -> None:
    pack = generated_pack

    assert set(pack.common.seeds).isdisjoint(pack.independent.seeds)
    assert pack.common.seeds[0] == 20261026
    assert pack.common.seeds[-1] == 20261055
    assert pack.independent.seeds[0] == 20281026
    assert pack.independent.seeds[-1] == 20281055
    assert set(pack.common.run_ids) == {*range(1, 11), *range(12, 32)}
    assert set(pack.independent.run_ids) == set(range(1, 31))


def test_run_pack_hashes_are_stable_across_regeneration(
    generate_module, generated_pack, tmp_path
) -> None:
    second = generate_module.generate_run_pack(tmp_path / "second_pack")

    assert second.common.calendar_set_sha256 == generated_pack.common.calendar_set_sha256
    assert (
        second.independent.calendar_set_sha256
        == generated_pack.independent.calendar_set_sha256
    )


def test_build_result_row_assembles_control_columns_and_all_metrics(export_module) -> None:
    values = {name: float(index) for index, name in enumerate(EXPECTED_METRIC_COLUMNS)}

    row = export_module.build_result_row(
        "Revised_S1",
        20261026,
        1,
        {
            "CalendarRun": 1,
            "FeeRate": 0.003,
            "HighVolatility": 1,
            "HighLargeMix": 0,
            "EnableArbitrage": 1,
        },
        values,
    )

    assert tuple(row) == EXPECTED_RESULT_COLUMNS
    assert row["scenario"] == "S1"
    assert row["seed"] == 20261026
    assert row["input_id"] == 1
    assert row["fee"] == pytest.approx(0.003)
    assert row["sigma"] == pytest.approx(0.05)
    assert row["mix_level"] == 0
    assert row["arbitrage_enabled"] == 1
    assert row["MarketFeeB"] == pytest.approx(56.0)


def test_build_result_row_rejects_missing_response(export_module) -> None:
    values = {name: 0.0 for name in EXPECTED_METRIC_COLUMNS if name != "ReserveA"}

    with pytest.raises(ValueError, match="ReserveA"):
        export_module.build_result_row("S1", 20261026, 1, {}, values)


def test_seed_resolution_supports_calendar_run_rewrite(export_module) -> None:
    assert export_module.resolve_seed("Seed20261026", 1) == 20261026
    assert export_module.resolve_seed("Seed20261055", 30) == 20261055

    assert (
        export_module.resolve_seed(
            "Seed20261026", 1, seed_base=20281026, seed_from_calendar_run=True
        )
        == 20281026
    )
    assert (
        export_module.resolve_seed(
            "Seed20261026", 30, seed_base=20281026, seed_from_calendar_run=True
        )
        == 20281055
    )
    with pytest.raises(ValueError, match="seed-base"):
        export_module.resolve_seed("Seed20261026", 1, seed_from_calendar_run=True)

    # 极端值场景用 base + CalendarRun（offset=0），保持独立日历的 base+run-1 不变。
    assert (
        export_module.resolve_seed(
            "X1",
            1,
            seed_base=90000000,
            seed_from_calendar_run=True,
            seed_offset=0,
        )
        == 90000001
    )
    assert (
        export_module.resolve_seed(
            "X16",
            16,
            seed_base=90000000,
            seed_from_calendar_run=True,
            seed_offset=0,
        )
        == 90000016
    )


def test_export_cli_parses_seed_rewrite_options(export_module) -> None:
    args = export_module.parse_args(
        [
            "--experiments",
            "Revised_S1,Revised_ArbOffS1",
            "--mode",
            "independent",
            "--seed-base",
            "20281026",
            "--seed-from-calendar-run",
            "--limit-scenarios",
            "2",
            "--output",
            "out.csv",
            "--manifest",
            "manifest.json",
        ]
    )

    assert args.experiments == ("Revised_S1", "Revised_ArbOffS1")
    assert args.mode == "independent"
    assert args.seed_base == 20281026
    assert args.seed_from_calendar_run is True
    assert args.limit_scenarios == 2


class _FakeSimioClient:
    """离线假 JSON-RPC：一个场景、一个 replication、67 个固定响应。"""

    def __init__(self, values: dict[str, float]) -> None:
        self.values = values
        self.calls: list[str] = []

    def call_tool(self, name, arguments=None):
        self.calls.append(name)
        arguments = dict(arguments or {})
        if name == "get_experiment_scenarios":
            return [
                {
                    "name": "Seed20261026",
                    "active": True,
                    "ReplicationsRequired": 1,
                    "CalendarRun": 1,
                    "FeeRate": 0.003,
                    "HighVolatility": 0,
                    "HighLargeMix": 0,
                    "EnableArbitrage": 1,
                }
            ]
        if name == "describe_target":
            return {"name": "experiment", "properties": []}
        if name == "get_scenario_response_value_for_replication":
            return {"available": True, "value": self.values[arguments["responseName"]]}
        raise AssertionError(f"unexpected tool call: {name}")


def test_build_result_row_can_label_with_scenario_name(export_module) -> None:
    values = {name: 0.0 for name in EXPECTED_METRIC_COLUMNS}

    row = export_module.build_result_row(
        "Revised_S1",
        90000002,
        2,
        {"CalendarRun": 2, "FeeRate": 0.003},
        values,
        scenario_label_override="X2",
    )

    assert row["scenario"] == "X2"
    assert row["input_id"] == 2


def test_export_cli_parses_extreme_options(export_module) -> None:
    args = export_module.parse_args(
        [
            "--mode",
            "extreme",
            "--scenario-prefix",
            "X",
            "--label-from-scenario",
            "--seed-base",
            "90000000",
            "--seed-from-calendar-run",
            "--output",
            "out.csv",
            "--manifest",
            "manifest.json",
        ]
    )

    assert args.mode == "extreme"
    assert args.scenario_prefix == "X"
    assert args.label_from_scenario is True


class _FakeExtremeClient:
    """离线假客户端：一个实验包含两个 X 场景（另有一个非 X 场景）。"""

    def __init__(self, values: dict[str, float]) -> None:
        self.values = values
        self.calls: list[str] = []

    def call_tool(self, name, arguments=None):
        self.calls.append(name)
        arguments = dict(arguments or {})
        if name == "get_experiment_scenarios":
            base = {
                "active": True,
                "ReplicationsRequired": 1,
                "FeeRate": 0.003,
                "HighVolatility": 0,
                "HighLargeMix": 0,
                "EnableArbitrage": 0,
                "ArbFixedCostB": 25,
                "CustomerTolerance": 0.03,
            }
            return [
                {**base, "name": "Seed20261026", "CalendarRun": 1},
                {**base, "name": "X1", "CalendarRun": 1},
                {**base, "name": "X2", "CalendarRun": 2},
            ]
        if name == "describe_target":
            return {"name": "experiment", "properties": []}
        if name == "get_scenario_response_value_for_replication":
            return {"available": True, "value": self.values[arguments["responseName"]]}
        raise AssertionError(f"unexpected tool call: {name}")


def test_export_extreme_filters_prefix_and_labels_from_scenario(
    tmp_path, export_module
) -> None:
    calendar_dir = tmp_path / "extreme"
    calendar_dir.mkdir()
    for table in CALENDAR_TABLES:
        (calendar_dir / f"{table}.csv").write_text(
            "Time,RunID\n0,1\n", encoding="utf-8"
        )
    model_file = tmp_path / "DeFiPool_Revised_20261127.spfx"
    model_file.write_bytes(b"model bytes")
    output = tmp_path / "results.csv"
    manifest_path = tmp_path / "manifest.json"

    args = export_module.parse_args(
        [
            "--experiments",
            "Revised_S1",
            "--mode",
            "extreme",
            "--scenario-prefix",
            "X",
            "--label-from-scenario",
            "--seed-base",
            "90000000",
            "--seed-from-calendar-run",
            "--calendar-dir",
            str(calendar_dir),
            "--model",
            str(model_file),
            "--output",
            str(output),
            "--manifest",
            str(manifest_path),
            "--operator",
            "pytest",
        ]
    )
    values = {name: float(index) for index, name in enumerate(EXPECTED_METRIC_COLUMNS)}
    client = _FakeExtremeClient(values)

    export_module.export_results(args, client)

    frame = pd.read_csv(output, encoding="utf-8-sig")
    assert list(frame["scenario"]) == ["X1", "X2"]
    assert list(frame["seed"]) == [90000001, 90000002]
    assert list(frame["input_id"]) == [1, 2]

    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert payload["calendar_mode"] == "extreme"
    assert payload["calendar_seed_base"] == 90000000
    assert payload["scenario_grid"] == ["X1", "X2"]
    assert payload["results_rows"] == 2

    manifest = load_manifest(manifest_path)
    validate_manifest(manifest, output, calendar_dir=calendar_dir)


def test_export_writes_independent_manifest_with_rewritten_seed(tmp_path, export_module) -> None:
    calendar_dir = tmp_path / "independent"
    calendar_dir.mkdir()
    for table in CALENDAR_TABLES:
        (calendar_dir / f"{table}.csv").write_text(
            "Time,RunID\n0,1\n", encoding="utf-8"
        )
    model_file = tmp_path / "DeFiPool_Revised_20261127.spfx"
    model_file.write_bytes(b"model bytes")
    output = tmp_path / "results.csv"
    manifest_path = tmp_path / "manifest.json"

    args = export_module.parse_args(
        [
            "--experiments",
            "Revised_S1",
            "--mode",
            "independent",
            "--seed-base",
            "20281026",
            "--seed-from-calendar-run",
            "--calendar-dir",
            str(calendar_dir),
            "--model",
            str(model_file),
            "--output",
            str(output),
            "--manifest",
            str(manifest_path),
            "--operator",
            "pytest",
        ]
    )
    values = {name: float(index) for index, name in enumerate(EXPECTED_METRIC_COLUMNS)}
    client = _FakeSimioClient(values)

    export_module.export_results(args, client)

    frame = pd.read_csv(output, encoding="utf-8-sig")
    assert len(frame) == 1
    assert frame.loc[0, "scenario"] == "S1"
    assert frame.loc[0, "seed"] == 20281026
    assert frame.loc[0, "input_id"] == 1

    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert payload["calendar_mode"] == "independent"
    assert payload["calendar_seed_base"] == 20281026
    assert payload["calendar_set_sha256"] == calendar_set_sha256(calendar_dir)
    assert payload["results_rows"] == 1
    assert payload["scenario_grid"] == ["S1"]
    assert payload["replication_counts"] == {"S1": 1}
    assert payload["input_table_row_counts"] == {table: 1 for table in CALENDAR_TABLES}
    assert "日历" in payload["seed_semantics"] or "calendar" in payload["seed_semantics"]

    manifest = load_manifest(manifest_path)
    validate_manifest(manifest, output, calendar_dir=calendar_dir)
    assert "get_scenario_response_value_for_replication" in client.calls
