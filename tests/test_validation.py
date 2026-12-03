"""统计等价与对齐报告的公共行为。

测试只经过 ``validation`` 的公共函数与 ``compare_common``，不触碰私有 helper。
fixture 结果 CSV、manifest、日历与模型文件均在临时目录构造，不依赖 Simio。
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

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
from defi_pool_simulator.validation import (
    AlignmentError,
    bh_fdr,
    bonferroni_reject,
    check_invariants,
    compare_common,
    delta_for,
    tost_paired,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC_VERSION = "1.0.0"
COMMON_SEEDS = tuple(20261026 + index for index in range(30))


def _base_row(scenario: str, seed: int, input_id: int) -> dict[str, object]:
    """构造一行满足全部不变量的合成结果。"""
    row: dict[str, object] = {
        column: 0.0 for column in (*RESULT_CONTROL_COLUMNS, *EXPECTED_METRIC_COLUMNS)
    }
    row.update(
        scenario=scenario,
        seed=seed,
        input_id=input_id,
        fee=0.003,
        sigma=0.02,
        mix_level=0,
        arbitrage_enabled=0.0 if scenario.startswith("ArbOff") else 1.0,
        Arrivals=10.0,
        Success=9.0,
        SlipReject=1.0,
        StockReject=0.0,
        VolumeA=1_000.0,
        FeeB=3.0,
        LPAdds=2.0,
        LPRemoves=1.0,
        LPSkipped=0.0,
        ReserveA=1_000_000.0,
        ReserveB=2_000_000.0,
        Shares=100.0,
        ExternalPrice=2.0,
        PoolPrice=2.0,
        SmallCount=6.0,
        MediumCount=3.0,
        LargeCount=1.0,
        FilledPath=9.0,
        ReserveFailurePath=0.0,
        SlippageFailurePath=1.0,
        RecordedEvents=182.0,
        Snapshots=169.0,
        CompletedEvents=182.0,
        QueueMean=0.0,
        RejectPct=10.0,
        AtoBOrders=5.0,
        ArbTrades=0.0,
        ReserveErrorA=0.0,
        ReserveErrorB=0.0,
        AccountingErrorB=0.0,
    )
    return row


def _frame(scenario: str = "S1") -> pd.DataFrame:
    rows = [
        _base_row(scenario, seed, index + 1)
        for index, seed in enumerate(COMMON_SEEDS)
    ]
    return pd.DataFrame(rows, columns=[*RESULT_CONTROL_COLUMNS, *EXPECTED_METRIC_COLUMNS])


CALENDAR_TABLES = ("TradeInputs", "AddInputs", "RemoveInputs", "MarketInputs")


def _write_csv(path: Path, frame: pd.DataFrame) -> None:
    frame.to_csv(path, index=False, encoding="utf-8-sig", lineterminator="\n")


def _write_calendar(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    for name in CALENDAR_TABLES:
        (directory / f"{name}.csv").write_text(
            "Time,RunID,Class,Direction,Amount,Price\n0,1,0,0,0,2.0\n",
            encoding="utf-8",
        )
    return directory


def _prepare_fixture(
    tmp_path: Path,
    simio_frame: pd.DataFrame,
    python_frame: pd.DataFrame,
    **manifest_overrides: object,
) -> tuple[Path, Path, Path, Path]:
    simio_csv = tmp_path / "simio.csv"
    python_csv = tmp_path / "python.csv"
    _write_csv(simio_csv, simio_frame)
    _write_csv(python_csv, python_frame)

    calendar_dir = _write_calendar(tmp_path / "common")
    model_file = tmp_path / "model.spfx"
    model_file.write_bytes(b"fixture model bytes")

    payload: dict[str, object] = {
        "spec_version": SPEC_VERSION,
        "model_file": str(model_file),
        "model_sha256": sha256_file(model_file),
        "simio_version": "21.298.57236.0",
        "calendar_mode": "common",
        "calendar_seed_base": COMMON_SEEDS[0],
        "calendar_set_sha256": calendar_set_sha256(calendar_dir),
        "scenario_grid": sorted(simio_frame["scenario"].unique().tolist()),
        "replication_counts": (
            simio_frame.groupby("scenario").size().astype(int).to_dict()
        ),
        "input_table_row_counts": {
            "TradeInputs": 30,
            "AddInputs": 30,
            "RemoveInputs": 30,
            "MarketInputs": 30,
        },
        "exported_at": "2026-12-04T00:00:00+00:00",
        "operator": "pytest",
        "seed_semantics": "seed 是日历标签（calendar label），不是 Simio 随机数种子",
        "results_sha256": sha256_file(simio_csv),
        "results_rows": int(len(simio_frame)),
    }
    payload.update(manifest_overrides)
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return python_csv, simio_csv, manifest_path, calendar_dir


# ---------------------------------------------------------------------------
# δ 分档（spec §8.3）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("metric", "reference_mean", "expected"),
    [
        ("VolumeA", 1_000_000.0, 10_000.0),
        ("Arrivals", 12_000.0, 120.0),
        ("SmallAvgSlip", 0.02, 0.001),
        ("TheoryIL", 0.01, 0.001),
        ("PassiveVsHoldPct", 3.5, 0.1),
        ("RejectPct", 2.3, 0.1),
        ("ReserveErrorA", 4.6e-10, 1e-6),
        ("ReserveErrorB", 0.0, 1e-6),
        ("AccountingErrorB", -2.2e-8, 1e-6),
    ],
)
def test_delta_tiers_follow_spec(metric: str, reference_mean: float, expected: float) -> None:
    assert delta_for(metric, reference_mean) == pytest.approx(expected, rel=1e-12, abs=1e-15)


def test_delta_near_zero_amount_uses_absolute_floor() -> None:
    assert delta_for("LossB", 0.0) == pytest.approx(1e-6)
    assert delta_for("ArbTrades", 1e-12) == pytest.approx(1e-6)


def test_delta_unknown_metric_is_rejected() -> None:
    with pytest.raises(ValueError, match="未知指标"):
        delta_for("NotAMetric", 1.0)


# ---------------------------------------------------------------------------
# 配对 TOST（spec §8.1）
# ---------------------------------------------------------------------------


def test_tost_paired_within_margin_is_equivalent() -> None:
    result = tost_paired(np.full(30, 0.1), delta=0.5)

    assert result.n == 30
    assert result.mean_diff == pytest.approx(0.1)
    assert result.se == 0.0
    assert result.ci95_low == pytest.approx(0.1)
    assert result.ci95_high == pytest.approx(0.1)
    assert result.tost_p == 0.0
    assert result.equivalent is True


def test_tost_paired_uses_sample_se_and_t_critical() -> None:
    diffs = np.tile([0.1, -0.1], 15)
    result = tost_paired(diffs, delta=0.05)

    # 均值 0；样本 sd = 0.1*sqrt(30/29)，SE = 0.1/sqrt(29)。
    expected_se = 0.1 / math.sqrt(29)
    half_width = 2.045229642132704 * expected_se
    assert result.se == pytest.approx(expected_se, rel=1e-12)
    assert result.ci95_low == pytest.approx(-half_width, rel=1e-10)
    assert result.ci95_high == pytest.approx(half_width, rel=1e-10)
    assert result.tost_p <= 0.05
    assert result.equivalent is True


def test_tost_paired_constant_difference_at_boundary_is_not_equivalent() -> None:
    result = tost_paired(np.full(30, 0.5), delta=0.5)

    assert result.equivalent is False
    assert result.tost_p > 0.05


def test_tost_paired_outside_margin_is_not_equivalent() -> None:
    result = tost_paired(np.full(30, 0.6), delta=0.5)

    assert result.equivalent is False
    assert result.ci95_low > -0.5 or result.ci95_high < 0.5


# ---------------------------------------------------------------------------
# 多重比较（spec §8.5）
# ---------------------------------------------------------------------------


def test_bh_fdr_matches_known_adjusted_pvalues_and_rejection_set() -> None:
    pvalues = [0.001, 0.008, 0.039, 0.041, 0.042, 0.06, 0.074, 0.205, 0.212, 0.216]

    adjusted, reject = bh_fdr(pvalues, q=0.05)

    expected_adjusted = [
        0.01,
        0.04,
        0.084,
        0.084,
        0.084,
        0.1,
        0.074 * 10 / 7,
        0.216,
        0.216,
        0.216,
    ]
    assert adjusted == pytest.approx(expected_adjusted, rel=1e-12, abs=1e-15)
    assert reject.tolist() == [True, True, False, False, False, False, False, False, False, False]


def test_bonferroni_threshold_is_alpha_over_key_metric_count() -> None:
    assert bonferroni_reject(0.00625, n_keys=8) is True
    assert bonferroni_reject(0.00626, n_keys=8) is False
    assert bonferroni_reject(0.02, n_keys=8) is False


# ---------------------------------------------------------------------------
# 不变量（spec §8.4）
# ---------------------------------------------------------------------------


def test_valid_frame_passes_all_invariants() -> None:
    report = check_invariants(_frame())

    assert report.passed is True
    assert report.failures == ()
    checked_names = {check.name for check in report.checks}
    assert {
        "snapshots_eq_169",
        "queue_mean_eq_0",
        "completed_eq_recorded",
        "recorded_events_identity",
        "filled_path_eq_success",
        "reserve_failure_path_eq_stock_reject",
        "slippage_failure_path_eq_slip_reject",
        "reserve_error_a_within_tolerance",
        "reserve_error_b_within_tolerance",
        "accounting_error_b_within_tolerance",
        "arb_off_zero_trades",
    } <= checked_names


@pytest.mark.parametrize(
    ("scenario", "column", "value", "check_name"),
    [
        ("S1", "Snapshots", 170.0, "snapshots_eq_169"),
        ("S1", "QueueMean", 0.5, "queue_mean_eq_0"),
        ("S1", "CompletedEvents", 181.0, "completed_eq_recorded"),
        ("S1", "RecordedEvents", 183.0, "recorded_events_identity"),
        ("S1", "FilledPath", 8.0, "filled_path_eq_success"),
        ("S1", "ReserveFailurePath", 1.0, "reserve_failure_path_eq_stock_reject"),
        ("S1", "SlippageFailurePath", 0.0, "slippage_failure_path_eq_slip_reject"),
        ("S1", "ReserveErrorA", 2e-6, "reserve_error_a_within_tolerance"),
        ("S1", "ReserveErrorB", -2e-6, "reserve_error_b_within_tolerance"),
        ("S1", "AccountingErrorB", 1e-5, "accounting_error_b_within_tolerance"),
        ("ArbOffS1", "ArbTrades", 1.0, "arb_off_zero_trades"),
    ],
)
def test_each_invariant_violation_is_reported(
    scenario: str, column: str, value: float, check_name: str
) -> None:
    frame = _frame(scenario)
    frame.loc[3, column] = value

    report = check_invariants(frame)

    assert report.passed is False
    failed = {check.name for check in report.failures}
    assert check_name in failed
    detail = next(check for check in report.failures if check.name == check_name)
    assert detail.failure_rows >= 1


# ---------------------------------------------------------------------------
# compare_common：契约、等价、多重比较与报告产物
# ---------------------------------------------------------------------------

EXPECTED_EQUIVALENCE_COLUMNS = [
    "scenario",
    "metric",
    "n",
    "reference_mean",
    "delta",
    "mean_diff",
    "ci95_low",
    "ci95_high",
    "tost_p",
    "equivalent",
    "bh_adjusted_p",
    "bh_reject",
    "key_metric",
    "bonferroni_threshold",
    "bonferroni_reject",
]


def test_compare_common_all_equivalent_writes_four_outputs(tmp_path: Path) -> None:
    simio = _frame("S1")
    python = simio.copy()
    python_csv, simio_csv, manifest, calendar_dir = _prepare_fixture(
        tmp_path, simio, python
    )
    output_dir = tmp_path / "alignment"

    report = compare_common(
        python_csv,
        simio_csv,
        manifest,
        calendar_dir,
        output_dir,
        scenarios=["S1"],
    )

    assert report.passed is True
    assert report.formal_scenarios == ("S1",)
    assert report.family_size == 60
    assert report.equivalent_count == 60
    assert report.python_invariants.passed is True
    assert report.simio_invariants.passed is True

    for name in ("equivalence.csv", "invariants.csv", "summary.json", "README.md"):
        assert (output_dir / name).is_file(), name

    equivalence = pd.read_csv(output_dir / "equivalence.csv", encoding="utf-8-sig")
    assert list(equivalence.columns) == EXPECTED_EQUIVALENCE_COLUMNS
    assert len(equivalence) == 60
    assert equivalence["equivalent"].all()
    assert equivalence["bh_reject"].all()

    summary = json.loads((output_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["family_size"] == 60
    assert summary["metrics_per_scenario"] == 60
    assert summary["equivalent_count"] == 60
    assert summary["bh_reject_count"] == 60
    assert summary["bonferroni_failed"] == []
    assert summary["overall_passed"] is True


def test_compare_common_bh_passes_but_bonferroni_key_metric_fails(tmp_path: Path) -> None:
    simio = _frame("S1")
    python = simio.copy()
    # 均值差 0.05、δ=0.1；TOST p≈0.0198：BH 在 60 项 family 中拒绝，
    # 但 Bonferroni 阈值 0.05/8=0.00625 未过。
    pattern = np.tile([-1.0, 1.0], 15)
    python["RejectPct"] = simio["RejectPct"].to_numpy() + 0.05 + 0.125 * pattern
    python_csv, simio_csv, manifest, calendar_dir = _prepare_fixture(
        tmp_path, simio, python
    )

    report = compare_common(
        python_csv,
        simio_csv,
        manifest,
        calendar_dir,
        tmp_path / "alignment",
        scenarios=["S1"],
    )

    row = next(item for item in report.rows if item.metric == "RejectPct")
    assert 0.00625 < row.tost_p <= 0.05
    assert row.bh_reject is True
    assert row.key_metric is True
    assert row.bonferroni_reject is False
    assert row.equivalent is True
    assert report.equivalent_count == report.family_size
    assert report.passed is False

    summary = json.loads(
        (tmp_path / "alignment" / "summary.json").read_text(encoding="utf-8")
    )
    assert summary["bonferroni_failed"][0]["metric"] == "RejectPct"
    assert summary["overall_passed"] is False


@pytest.mark.parametrize(
    ("delta", "expected_equivalent"),
    [
        (0.0009, True),
        (0.001, False),
        (0.0011, False),
    ],
)
def test_compare_common_ratio_metric_boundary(
    tmp_path: Path, delta: float, expected_equivalent: bool
) -> None:
    simio = _frame("S1")
    python = simio.copy()
    python["TheoryIL"] = simio["TheoryIL"].to_numpy() + delta
    python_csv, simio_csv, manifest, calendar_dir = _prepare_fixture(
        tmp_path, simio, python
    )

    report = compare_common(
        python_csv,
        simio_csv,
        manifest,
        calendar_dir,
        tmp_path / "alignment",
        scenarios=["S1"],
    )

    row = next(item for item in report.rows if item.metric == "TheoryIL")
    assert row.delta == pytest.approx(0.001)
    assert row.equivalent is expected_equivalent
    assert report.equivalent_count == (60 if expected_equivalent else 59)
    assert report.passed is expected_equivalent


def test_compare_common_rejects_missing_column(tmp_path: Path) -> None:
    simio = _frame("S1")
    python = simio.drop(columns=["VolumeA"])
    python_csv, simio_csv, manifest, calendar_dir = _prepare_fixture(
        tmp_path, simio, python
    )

    with pytest.raises(SchemaError, match="缺少"):
        compare_common(
            python_csv, simio_csv, manifest, calendar_dir, tmp_path / "alignment"
        )


def test_compare_common_rejects_duplicate_key(tmp_path: Path) -> None:
    simio = _frame("S1")
    python = pd.concat([simio, simio.iloc[[0]]], ignore_index=True)
    python_csv, simio_csv, manifest, calendar_dir = _prepare_fixture(
        tmp_path, simio, python
    )

    with pytest.raises(SchemaError, match="重复"):
        compare_common(
            python_csv, simio_csv, manifest, calendar_dir, tmp_path / "alignment"
        )


def test_compare_common_rejects_nan(tmp_path: Path) -> None:
    simio = _frame("S1")
    python = simio.copy()
    python.loc[0, "VolumeA"] = np.nan
    python_csv, simio_csv, manifest, calendar_dir = _prepare_fixture(
        tmp_path, simio, python
    )

    with pytest.raises(SchemaError, match="NaN"):
        compare_common(
            python_csv, simio_csv, manifest, calendar_dir, tmp_path / "alignment"
        )


def test_compare_common_rejects_row_count_mismatch(tmp_path: Path) -> None:
    simio = _frame("S1")
    python = simio.copy()
    python_csv, simio_csv, manifest, calendar_dir = _prepare_fixture(
        tmp_path, simio, python, results_rows=31
    )

    with pytest.raises(ManifestError, match="行数"):
        compare_common(
            python_csv, simio_csv, manifest, calendar_dir, tmp_path / "alignment"
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("spec_version", "9.9.9"),
        ("model_sha256", "0" * 64),
        ("calendar_set_sha256", "0" * 64),
        ("results_sha256", "0" * 64),
    ],
)
def test_compare_common_rejects_stale_manifest(
    tmp_path: Path, field: str, value: str
) -> None:
    simio = _frame("S1")
    python = simio.copy()
    python_csv, simio_csv, manifest, calendar_dir = _prepare_fixture(
        tmp_path, simio, python, **{field: value}
    )

    with pytest.raises(StaleManifestError):
        compare_common(
            python_csv, simio_csv, manifest, calendar_dir, tmp_path / "alignment"
        )


def test_compare_common_rejects_missing_formal_pair(tmp_path: Path) -> None:
    simio = _frame("S1")
    python = simio.iloc[:-1].copy()
    python_csv, simio_csv, manifest, calendar_dir = _prepare_fixture(
        tmp_path, simio, python
    )

    with pytest.raises(AlignmentError, match="配对|30|缺失"):
        compare_common(
            python_csv,
            simio_csv,
            manifest,
            calendar_dir,
            tmp_path / "alignment",
            scenarios=["S1"],
        )


def test_compare_common_invariant_failure_fails_overall(tmp_path: Path) -> None:
    simio = _frame("S1")
    simio.loc[0, "Snapshots"] = 170.0
    python = _frame("S1")
    python_csv, simio_csv, manifest, calendar_dir = _prepare_fixture(
        tmp_path, simio, python
    )

    report = compare_common(
        python_csv,
        simio_csv,
        manifest,
        calendar_dir,
        tmp_path / "alignment",
        scenarios=["S1"],
    )

    assert report.simio_invariants.passed is False
    assert report.python_invariants.passed is True
    # Snapshots 不进入 family，等价统计仍覆盖 60 项。
    assert report.family_size == 60
    assert report.equivalent_count == 60
    assert report.passed is False


def test_compare_common_control_scenario_is_invariant_only(tmp_path: Path) -> None:
    simio = pd.concat([_frame("S1"), _frame("ArbOffS1")], ignore_index=True)
    simio.loc[simio["scenario"] == "ArbOffS1", "ArbTrades"] = 1.0
    python = pd.concat([_frame("S1"), _frame("ArbOffS1")], ignore_index=True)
    python_csv, simio_csv, manifest, calendar_dir = _prepare_fixture(
        tmp_path, simio, python
    )

    report = compare_common(
        python_csv,
        simio_csv,
        manifest,
        calendar_dir,
        tmp_path / "alignment",
        scenarios=["S1"],
    )

    assert report.formal_scenarios == ("S1",)
    assert report.control_scenarios == ("ArbOffS1",)
    assert report.family_size == 60
    assert report.equivalent_count == 60
    assert report.simio_invariants.passed is False
    assert report.passed is False


# ---------------------------------------------------------------------------
# CLI validate 子命令
# ---------------------------------------------------------------------------


def test_validate_cli_writes_outputs_and_exits_zero(tmp_path: Path) -> None:
    simio = _frame("S1")
    python = simio.copy()
    python_csv, simio_csv, manifest, calendar_dir = _prepare_fixture(
        tmp_path, simio, python
    )
    output_dir = tmp_path / "alignment"

    main(
        [
            "validate",
            "--python",
            str(python_csv),
            "--simio",
            str(simio_csv),
            "--manifest",
            str(manifest),
            "--calendar-dir",
            str(calendar_dir),
            "--output-dir",
            str(output_dir),
            "--scenarios",
            "S1",
        ]
    )

    for name in ("equivalence.csv", "invariants.csv", "summary.json", "README.md"):
        assert (output_dir / name).is_file(), name


def test_validate_cli_exits_nonzero_when_alignment_fails(tmp_path: Path) -> None:
    simio = _frame("S1")
    python = simio.copy()
    python["TheoryIL"] = simio["TheoryIL"].to_numpy() + 0.01
    python_csv, simio_csv, manifest, calendar_dir = _prepare_fixture(
        tmp_path, simio, python
    )

    with pytest.raises(SystemExit) as exc_info:
        main(
            [
                "validate",
                "--python",
                str(python_csv),
                "--simio",
                str(simio_csv),
                "--manifest",
                str(manifest),
                "--calendar-dir",
                str(calendar_dir),
                "--output-dir",
                str(tmp_path / "alignment"),
                "--scenarios",
                "S1",
            ]
        )

    assert exc_info.value.code == 1


# ---------------------------------------------------------------------------
# 真实 300 行证据：无文件 skip，manifest 不一致 fail
# ---------------------------------------------------------------------------


@pytest.mark.alignment
def test_real_common_evidence_is_statistically_equivalent(tmp_path: Path) -> None:
    python_csv = (
        REPO_ROOT / "simio" / "results" / "revised" / "python" / "common"
        / "Python逐次运行结果.csv"
    )
    simio_csv = (
        REPO_ROOT / "simio" / "results" / "revised" / "common"
        / "Simio逐次运行结果.csv"
    )
    manifest = REPO_ROOT / "simio" / "results" / "revised" / "common" / "manifest.json"
    calendar_dir = REPO_ROOT / "simio" / "run_pack" / "common"

    missing = [
        path for path in (python_csv, simio_csv, manifest, calendar_dir)
        if not path.exists()
    ]
    if missing:
        pytest.skip(f"缺少真实对齐证据: {', '.join(str(path) for path in missing)}")

    report = compare_common(
        python_csv, simio_csv, manifest, calendar_dir, tmp_path / "alignment"
    )

    assert report.python_invariants.passed is True
    assert report.simio_invariants.passed is True
    assert report.formal_scenarios == tuple(f"S{index}" for index in range(1, 9))
    assert report.control_scenarios == ("ArbOffS1", "ArbOffS3")
    assert report.family_size == 8 * 60
    assert report.equivalent_count == report.family_size
    assert report.passed is True
