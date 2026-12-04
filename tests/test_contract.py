"""Simio 宽表与 manifest 的 schema/哈希契约。

fixture 用 ``EXPECTED_RESULT_COLUMNS`` 构造合成宽表；manifest 使用临时模型
文件与四张日历表构造，不依赖 Simio，也不读取归档结果。
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from defi_pool_simulator.contract import (
    EXPECTED_METRIC_COLUMNS,
    EXPECTED_RESULT_COLUMNS,
    RESULT_CONTROL_COLUMNS,
    ManifestError,
    SchemaError,
    StaleManifestError,
    calendar_set_sha256,
    check_schema,
    load_manifest,
    load_results,
    sha256_file,
    validate_manifest,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC_VERSION = "1.0.0"

CALENDAR_TABLES = ("TradeInputs", "AddInputs", "RemoveInputs", "MarketInputs")


def _synthetic_frame(rows: int = 3) -> pd.DataFrame:
    """构造满足 74 列契约的合成宽表，不依赖归档结果。"""
    data: list[dict[str, object]] = []
    for index in range(rows):
        row: dict[str, object] = {
            column: float(index + 1)
            for column in (*RESULT_CONTROL_COLUMNS, *EXPECTED_METRIC_COLUMNS)
        }
        row.update(
            scenario="S1",
            seed=20261026 + index,
            input_id=index + 1,
            fee=0.003,
            sigma=0.02,
            mix_level=0,
            arbitrage_enabled=1,
        )
        data.append(row)
    return pd.DataFrame(data, columns=list(EXPECTED_RESULT_COLUMNS))


@pytest.fixture
def result_frame() -> pd.DataFrame:
    return _synthetic_frame(3)


@pytest.fixture
def results_csv(tmp_path: Path, result_frame: pd.DataFrame) -> Path:
    path = tmp_path / "results.csv"
    result_frame.to_csv(path, index=False, encoding="utf-8-sig", lineterminator="\n")
    return path


@pytest.fixture
def calendar_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "common"
    directory.mkdir()
    for name in CALENDAR_TABLES:
        (directory / f"{name}.csv").write_text(
            "Time,RunID,Class,Direction,Amount,Price\n0,1,0,0,0,2.0\n",
            encoding="utf-8",
        )
    return directory


@pytest.fixture
def model_file(tmp_path: Path) -> Path:
    path = tmp_path / "DeFiPool_Revised_20261127.spfx"
    path.write_bytes(b"temporary model bytes for manifest hashing")
    return path


def _manifest_payload(
    results_csv: Path,
    calendar_dir: Path,
    model_file: Path,
    **overrides: object,
) -> dict[str, object]:
    frame = pd.read_csv(results_csv, encoding="utf-8-sig")
    payload: dict[str, object] = {
        "spec_version": SPEC_VERSION,
        "model_file": str(model_file),
        "model_sha256": sha256_file(model_file),
        "simio_version": "21.298.57236.0",
        "calendar_mode": "common",
        "calendar_seed_base": 20261026,
        "calendar_set_sha256": calendar_set_sha256(calendar_dir),
        "scenario_grid": ["S1"],
        "replication_counts": {"S1": 3},
        "input_table_row_counts": {
            "TradeInputs": 30,
            "AddInputs": 30,
            "RemoveInputs": 30,
            "MarketInputs": 30,
        },
        "exported_at": "2026-12-04T00:00:00+00:00",
        "operator": "pytest",
        "seed_semantics": "seed 是日历标签（calendar label），不是 Simio 随机数种子",
        "results_sha256": sha256_file(results_csv),
        "results_rows": int(len(frame)),
    }
    payload.update(overrides)
    return payload


def _load_manifest(
    tmp_path: Path,
    results_csv: Path,
    calendar_dir: Path,
    model_file: Path,
    **overrides: object,
):
    path = tmp_path / "manifest.json"
    payload = _manifest_payload(results_csv, calendar_dir, model_file, **overrides)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return load_manifest(path)


def test_expected_metric_columns_are_the_frozen_74_column_contract() -> None:
    assert len(EXPECTED_METRIC_COLUMNS) == 67
    assert len(set(EXPECTED_METRIC_COLUMNS)) == 67
    assert (
        *RESULT_CONTROL_COLUMNS,
        *EXPECTED_METRIC_COLUMNS,
    ) == EXPECTED_RESULT_COLUMNS


def test_valid_results_and_manifest_are_accepted(
    tmp_path: Path,
    results_csv: Path,
    calendar_dir: Path,
    model_file: Path,
) -> None:
    manifest = _load_manifest(tmp_path, results_csv, calendar_dir, model_file)

    validate_manifest(manifest, results_csv, calendar_dir=calendar_dir)
    frame = load_results(results_csv, manifest)

    assert len(frame) == 3
    assert set(frame.columns) == {*RESULT_CONTROL_COLUMNS, *EXPECTED_METRIC_COLUMNS}
    assert manifest.calendar_seed_base == 20261026
    assert manifest.results_rows == 3


def test_manifest_carries_extra_forward_compatible_fields(
    tmp_path: Path,
    results_csv: Path,
    calendar_dir: Path,
    model_file: Path,
) -> None:
    manifest = _load_manifest(
        tmp_path,
        results_csv,
        calendar_dir,
        model_file,
        calendar_mode="independent",
        calendar_seed_base=20281026,
        future_field={"note": "kept"},
    )

    assert manifest.calendar_mode == "independent"
    assert manifest.calendar_seed_base == 20281026
    assert manifest.extra["future_field"] == {"note": "kept"}


def test_missing_metric_column_is_rejected(result_frame: pd.DataFrame) -> None:
    frame = result_frame.drop(columns=["MarketFeeB"])

    with pytest.raises(SchemaError, match="缺少"):
        check_schema(frame)


def test_duplicate_control_key_is_rejected(result_frame: pd.DataFrame) -> None:
    frame = pd.concat([result_frame, result_frame.iloc[[0]]], ignore_index=True)

    with pytest.raises(SchemaError, match="重复"):
        check_schema(frame)


def test_legacy_key_columns_are_not_accepted(result_frame: pd.DataFrame) -> None:
    """US43：不再提供 legacy 模式；缺少 seed/input_id 的旧三键宽表必须被拒绝。"""
    frame = result_frame.drop(
        columns=["seed", "input_id", "fee", "sigma", "mix_level", "arbitrage_enabled"]
    )
    frame["experiment"] = "Revised_S1"
    frame["replication"] = 1

    with pytest.raises(SchemaError, match="缺少"):
        check_schema(frame)


def test_nan_and_infinite_values_are_rejected(result_frame: pd.DataFrame) -> None:
    with_nan = result_frame.copy()
    with_nan.loc[0, "VolumeA"] = np.nan
    with pytest.raises(SchemaError, match="NaN"):
        check_schema(with_nan)

    with_inf = result_frame.copy()
    with_inf.loc[0, "ReserveB"] = np.inf
    with pytest.raises(SchemaError, match="无穷|Inf"):
        check_schema(with_inf)


def test_row_count_must_match_manifest(
    tmp_path: Path,
    results_csv: Path,
    calendar_dir: Path,
    model_file: Path,
) -> None:
    manifest = _load_manifest(tmp_path, results_csv, calendar_dir, model_file)
    stale = dataclasses.replace(manifest, results_rows=4)

    with pytest.raises(ManifestError, match="行数"):
        validate_manifest(stale, results_csv, calendar_dir=calendar_dir)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("spec_version", "9.9.9"),
        ("model_sha256", "0" * 64),
        ("calendar_set_sha256", "0" * 64),
        ("results_sha256", "0" * 64),
    ],
)
def test_stale_manifest_hash_or_version_is_rejected(
    tmp_path: Path,
    results_csv: Path,
    calendar_dir: Path,
    model_file: Path,
    field: str,
    value: str,
) -> None:
    manifest = _load_manifest(tmp_path, results_csv, calendar_dir, model_file)
    stale = dataclasses.replace(manifest, **{field: value})

    with pytest.raises(StaleManifestError):
        validate_manifest(stale, results_csv, calendar_dir=calendar_dir)


def test_invalid_calendar_mode_and_seed_semantics_are_rejected(
    tmp_path: Path,
    results_csv: Path,
    calendar_dir: Path,
    model_file: Path,
) -> None:
    manifest = _load_manifest(tmp_path, results_csv, calendar_dir, model_file)

    with pytest.raises(ManifestError, match="calendar_mode"):
        validate_manifest(
            dataclasses.replace(manifest, calendar_mode="paired"),
            results_csv,
            calendar_dir=calendar_dir,
        )
    with pytest.raises(ManifestError, match="seed_semantics"):
        validate_manifest(
            dataclasses.replace(manifest, seed_semantics="Simio RNG seed"),
            results_csv,
            calendar_dir=calendar_dir,
        )


def test_results_loader_rejects_stale_manifest(
    tmp_path: Path,
    results_csv: Path,
    calendar_dir: Path,
    model_file: Path,
) -> None:
    manifest = _load_manifest(tmp_path, results_csv, calendar_dir, model_file)
    stale = dataclasses.replace(manifest, spec_version="0.0.1")

    with pytest.raises(StaleManifestError):
        load_results(results_csv, stale)
