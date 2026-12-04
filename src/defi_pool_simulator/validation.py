"""共同输入下的统计等价与对齐报告。

本模块实现 ``docs/modeling-spec.md`` §8.1–§8.5：

- 正式方案 × 非不变量指标的配对差、95% t 区间与 TOST 等价判定；
- δ 分档（金额/计数 1%、比例 0.001、百分点 0.1、残差 1e-6）；
- BH-FDR 控制场景×指标 family，关键指标 Bonferroni 硬门槛；
- 路径/守恒指标按不变量精确断言，不进入统计 family。

结果文件先经过 ``contract`` 的 schema、manifest 与哈希校验；校验失败直接抛错，
不产生任何统计结论。
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

from . import contract
from .contract import EXPECTED_METRIC_COLUMNS, SchemaError
from .parameters import CONTROL_SCENARIOS, FORMAL_SCENARIOS

ALPHA = 0.05
BH_Q = 0.05
FDR_Q = BH_Q
PAIRED_REPLICATIONS = 30

#: δ 分档的类别名称与尺度（与 spec §8.3 一一对应）。
SCALE_TIERS: dict[str, float] = {
    "amount": 0.01,
    "count": 0.01,
    "ratio": 0.001,
    "percentage_point": 0.1,
    "residual": 1e-6,
    "path_invariant": 1e-6,
}

AMOUNT_METRICS: frozenset[str] = frozenset(
    {
        "VolumeA",
        "FeeB",
        "ReserveA",
        "ReserveB",
        "ExternalPrice",
        "PoolPrice",
        "LossB",
        "LPNetIncomeB",
        "PoolValueB",
        "LPShortfall",
        "OrderDemandA",
        "OrderDemandAtoB",
        "SwapNetA",
        "SwapNetB",
        "FeeTokenA",
        "FeeTokenB",
        "LpInA",
        "LpInB",
        "LpOutA",
        "LpOutB",
        "LpInValueB",
        "LpOutValueB",
        "PriceRevaluationB",
        "SwapNonFeeValueB",
        "ArbNetProfitB",
        "ArbFeeMarketB",
        "CustomerFeeMarketB",
        "MarketFeeB",
        "HoldInitialB",
        "IdealPoolB",
        "PassivePnlB",
        "PassiveShareB",
        "PassiveHoldB",
        "PassiveHoldShortfallB",
        "Shares",
    }
)

COUNT_METRICS: frozenset[str] = frozenset(
    {
        "Arrivals",
        "Success",
        "SlipReject",
        "StockReject",
        "LPAdds",
        "LPRemoves",
        "LPSkipped",
        "SmallCount",
        "SmallFailures",
        "MediumCount",
        "MediumFailures",
        "LargeCount",
        "LargeFailures",
        "AtoBOrders",
        "ArbTrades",
        "ArbGapNarrowed",
    }
)

RATIO_METRICS: frozenset[str] = frozenset(
    {"SmallAvgSlip", "MediumAvgSlip", "LargeAvgSlip", "TheoryIL"}
)

PERCENTAGE_POINT_METRICS: frozenset[str] = frozenset({"PassiveVsHoldPct", "RejectPct"})

RESIDUAL_METRICS: frozenset[str] = frozenset(
    {"ReserveErrorA", "ReserveErrorB", "AccountingErrorB"}
)

#: 路径/守恒类指标：精确断言，不进入统计 family（spec §8.3、§8.4）。
INVARIANT_METRICS: tuple[str, ...] = (
    "RecordedEvents",
    "Snapshots",
    "CompletedEvents",
    "FilledPath",
    "ReserveFailurePath",
    "SlippageFailurePath",
    "QueueMean",
)

#: 正式等价 family 中的 60 个指标（67 − 7 个路径/守恒指标）。
NON_INVARIANT_METRICS: tuple[str, ...] = tuple(
    metric for metric in EXPECTED_METRIC_COLUMNS if metric not in INVARIANT_METRICS
)

#: 预注册关键指标集（spec §8.5）。
KEY_METRICS: tuple[str, ...] = (
    "VolumeA",
    "MarketFeeB",
    "LPNetIncomeB",
    "PassiveVsHoldPct",
    "ArbTrades",
    "ReserveA",
    "LargeAvgSlip",
    "RejectPct",
)

_METRIC_SCALE: dict[str, str] = {
    **{metric: "amount" for metric in AMOUNT_METRICS},
    **{metric: "count" for metric in COUNT_METRICS},
    **{metric: "ratio" for metric in RATIO_METRICS},
    **{metric: "percentage_point" for metric in PERCENTAGE_POINT_METRICS},
    **{metric: "residual" for metric in RESIDUAL_METRICS},
    **{metric: "path_invariant" for metric in INVARIANT_METRICS},
}

CONTROL_SCENARIO_NAMES: tuple[str, ...] = tuple(
    scenario.name for scenario in CONTROL_SCENARIOS
)
FORMAL_SCENARIO_NAMES: tuple[str, ...] = tuple(
    scenario.name for scenario in FORMAL_SCENARIOS
)
BONFERRONI_KEY_COUNT = len(KEY_METRICS)
BONFERRONI_THRESHOLD = ALPHA / BONFERRONI_KEY_COUNT

_EPSILON = 1e-12


class AlignmentError(ValueError):
    """配对结构或统计输入不满足对齐契约。"""


@dataclass(frozen=True)
class TostResult:
    """配对差值的 TOST 结果。"""

    n: int
    mean_diff: float
    se: float
    ci95_low: float
    ci95_high: float
    tost_p: float
    equivalent: bool


def metric_scale(metric: str) -> str:
    """返回 spec §8.3 的 δ 分类：amount/count/ratio/percentage_point/residual/path_invariant。

    这是单位与 δ 的唯一分类来源；``delta_for``、``metric_unit`` 以及分析输出
    的单位标签都从这里派生，避免各模块维护第二套分类。
    """
    try:
        return _METRIC_SCALE[metric]
    except KeyError as error:
        raise ValueError(f"未知指标 {metric!r}，无法确定 δ 分档") from error


def metric_unit(metric: str) -> str:
    """返回指标展示单位：枚 A / 枚 B / 数量 / 比例 / 百分点 / 计数。

    分类来自 ``metric_scale``。``ExternalPrice``、``PoolPrice`` 与 ``Shares``
    按 §8.3 属于金额/数量尺度，展示为“数量”；``OrderDemandAtoB`` 以 A 计。
    """
    scale = metric_scale(metric)
    if scale == "amount":
        if metric in ("OrderDemandAtoB", "LPShortfall"):
            return "枚 A"
        if metric.endswith("A"):
            return "枚 A"
        if metric.endswith("B"):
            return "枚 B"
        return "数量"
    if scale == "count":
        return "计数"
    if scale == "ratio":
        return "比例"
    if scale == "percentage_point":
        return "百分点"
    if scale == "residual":
        return "枚 A" if metric.endswith("A") else "枚 B"
    if scale == "path_invariant":
        return "计数"
    raise ValueError(f"未知指标 {metric!r}，无法确定单位")


def delta_for(metric: str, reference_mean: float) -> float:
    """按 spec §8.3 返回指标的预注册等价边界 δ。

    金额/计数类取参考均值的 1%，参考均值接近 0 时退到绝对下限 1e-6；
    比例类、百分点类与残差类使用绝对边界。
    """
    scale = metric_scale(metric)

    if scale in ("amount", "count"):
        return max(abs(float(reference_mean)) * SCALE_TIERS[scale], 1e-6)
    return SCALE_TIERS[scale]


def tost_paired(diffs: Iterable[float], delta: float) -> TostResult:
    """对配对差做双单侧检验（TOST），判断是否落在 ``±delta`` 内。

    ``delta`` 必须为正。差值全部相同（``SE == 0``）时区间退化为单点：
    严格落在边界内判等价，落在边界上或边界外判不等价。
    """
    values = np.asarray(list(diffs), dtype=float)
    if values.ndim != 1 or values.size == 0:
        raise AlignmentError("配对差必须是一维非空序列")
    if not np.isfinite(values).all():
        raise AlignmentError("配对差包含 NaN/Inf")
    if not math.isfinite(delta) or delta <= 0.0:
        raise AlignmentError(f"δ 必须为正有限数，实际为 {delta!r}")

    n = int(values.size)
    mean_diff = float(values.mean())
    se = float(values.std(ddof=1) / math.sqrt(n)) if n >= 2 else 0.0
    # 常数差在浮点求和后可能残留 1e-17 量级的 SE；统一归零，避免把
    # 「区间退化为单点」误判成显著。
    if se <= _EPSILON * max(1.0, abs(mean_diff)):
        se = 0.0
    df = max(n - 1, 1)
    t_critical = float(stats.t.ppf(1.0 - ALPHA / 2.0, df))
    half_width = t_critical * se
    ci95_low = mean_diff - half_width
    ci95_high = mean_diff + half_width

    if se == 0.0:
        inside = abs(mean_diff) < delta
        tost_p = 0.0 if inside else 1.0
        equivalent = inside
    else:
        p_low = float(stats.t.sf((mean_diff + delta) / se, df))
        p_high = float(stats.t.cdf((mean_diff - delta) / se, df))
        tost_p = max(p_low, p_high)
        equivalent = (
            ci95_low >= -delta and ci95_high <= delta and tost_p <= ALPHA
        )

    return TostResult(
        n=n,
        mean_diff=mean_diff,
        se=se,
        ci95_low=ci95_low,
        ci95_high=ci95_high,
        tost_p=tost_p,
        equivalent=bool(equivalent),
    )


def bh_fdr(pvalues: Sequence[float], q: float = BH_Q) -> tuple[np.ndarray, np.ndarray]:
    """Benjamini–Hochberg FDR 调整。

    返回 ``(adjusted_p, reject)``：``adjusted_p`` 保持输入顺序并已做单调化，
    ``reject`` 为 ``adjusted_p <= q`` 的布尔数组。
    """
    values = np.asarray(list(pvalues), dtype=float)
    if values.ndim != 1:
        raise AlignmentError("p 值必须是一维序列")
    if not np.isfinite(values).all() or ((values < 0.0) | (values > 1.0)).any():
        raise AlignmentError("p 值必须是 [0, 1] 内的有限数")
    if not 0.0 < q <= 1.0:
        raise AlignmentError(f"q 必须在 (0, 1] 内，实际为 {q!r}")

    m = int(values.size)
    if m == 0:
        return np.empty(0, dtype=float), np.empty(0, dtype=bool)

    order = np.argsort(values, kind="stable")
    ranked = values[order]
    ranks = np.arange(1, m + 1, dtype=float)
    adjusted_sorted = ranked * m / ranks
    # BH 调整 p 值必须从最大值向最小值单调不减。
    adjusted_sorted = np.minimum.accumulate(adjusted_sorted[::-1])[::-1]
    adjusted_sorted = np.minimum(adjusted_sorted, 1.0)

    adjusted = np.empty(m, dtype=float)
    adjusted[order] = adjusted_sorted
    reject = adjusted <= q
    return adjusted, reject


def bonferroni_reject(p: float, n_keys: int, alpha: float = ALPHA) -> bool:
    """关键指标 Bonferroni 硬门槛：``p <= alpha / |K|``。"""
    if n_keys < 1:
        raise ValueError("n_keys 必须为正")
    return bool(float(p) <= alpha / n_keys)


@dataclass(frozen=True)
class InvariantCheck:
    """一条精确不变量的检查结果。"""

    name: str
    passed: bool
    checked_rows: int
    failure_rows: int
    detail: str = ""


@dataclass(frozen=True)
class InvariantReport:
    """一组不变量检查结果。"""

    checks: tuple[InvariantCheck, ...]

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks)

    @property
    def failures(self) -> tuple[InvariantCheck, ...]:
        return tuple(check for check in self.checks if not check.passed)


_RESIDUAL_TOLERANCE = 1e-6


def _invariant_check(
    name: str, mask: np.ndarray, total_rows: int, detail: str = ""
) -> InvariantCheck:
    mask = np.asarray(mask, dtype=bool)
    failure_rows = int((~mask).sum())
    return InvariantCheck(
        name=name,
        passed=failure_rows == 0,
        checked_rows=int(total_rows),
        failure_rows=failure_rows,
        detail=detail if failure_rows else "",
    )


def _require_invariant_columns(frame: pd.DataFrame) -> None:
    required = {
        "scenario",
        *INVARIANT_METRICS,
        *RESIDUAL_METRICS,
        "Arrivals",
        "LPAdds",
        "LPRemoves",
        "LPSkipped",
        "Success",
        "StockReject",
        "SlipReject",
        "ArbTrades",
    }
    missing = sorted(required.difference(frame.columns))
    if missing:
        raise SchemaError(f"不变量检查缺少列: {', '.join(missing)}")


def check_invariants(frame: pd.DataFrame) -> InvariantReport:
    """对全部方案逐行做 spec §8.4 的精确断言。

    ``ArbOff*`` 方案额外要求 ``ArbTrades == 0``；其他方案不受此条约束。
    不变量失败直接判验收失败，不进入 BH-FDR family。
    """
    _require_invariant_columns(frame)
    total = len(frame)
    checks: list[InvariantCheck] = []

    checks.append(
        _invariant_check(
            "snapshots_eq_169",
            frame["Snapshots"].to_numpy(dtype=float) == 169.0,
            total,
        )
    )
    checks.append(
        _invariant_check(
            "queue_mean_eq_0",
            frame["QueueMean"].to_numpy(dtype=float) == 0.0,
            total,
        )
    )
    checks.append(
        _invariant_check(
            "completed_eq_recorded",
            frame["CompletedEvents"].to_numpy(dtype=float)
            == frame["RecordedEvents"].to_numpy(dtype=float),
            total,
        )
    )
    recorded_identity = (
        frame["Snapshots"]
        + frame["Arrivals"]
        + frame["LPAdds"]
        + frame["LPRemoves"]
        + frame["LPSkipped"]
    )
    checks.append(
        _invariant_check(
            "recorded_events_identity",
            frame["RecordedEvents"].to_numpy(dtype=float)
            == recorded_identity.to_numpy(dtype=float),
            total,
        )
    )
    checks.append(
        _invariant_check(
            "filled_path_eq_success",
            frame["FilledPath"].to_numpy(dtype=float)
            == frame["Success"].to_numpy(dtype=float),
            total,
        )
    )
    checks.append(
        _invariant_check(
            "reserve_failure_path_eq_stock_reject",
            frame["ReserveFailurePath"].to_numpy(dtype=float)
            == frame["StockReject"].to_numpy(dtype=float),
            total,
        )
    )
    checks.append(
        _invariant_check(
            "slippage_failure_path_eq_slip_reject",
            frame["SlippageFailurePath"].to_numpy(dtype=float)
            == frame["SlipReject"].to_numpy(dtype=float),
            total,
        )
    )
    residual_check_names = {
        "ReserveErrorA": "reserve_error_a_within_tolerance",
        "ReserveErrorB": "reserve_error_b_within_tolerance",
        "AccountingErrorB": "accounting_error_b_within_tolerance",
    }
    for metric, check_name in residual_check_names.items():
        checks.append(
            _invariant_check(
                check_name,
                np.abs(frame[metric].to_numpy(dtype=float)) <= _RESIDUAL_TOLERANCE,
                total,
            )
        )

    scenario_labels = frame["scenario"].astype(str)
    arb_off = scenario_labels.str.startswith("ArbOff")
    arb_off_frame = frame.loc[arb_off]
    checks.append(
        _invariant_check(
            "arb_off_zero_trades",
            arb_off_frame["ArbTrades"].to_numpy(dtype=float) == 0.0,
            len(arb_off_frame),
        )
    )

    return InvariantReport(checks=tuple(checks))


@dataclass(frozen=True)
class EquivalenceRow:
    """一个「正式方案 × 指标」的配对等价结果。"""

    scenario: str
    metric: str
    n: int
    reference_mean: float
    delta: float
    mean_diff: float
    ci95_low: float
    ci95_high: float
    tost_p: float
    equivalent: bool
    bh_adjusted_p: float
    bh_reject: bool
    key_metric: bool
    bonferroni_threshold: float
    bonferroni_reject: bool


@dataclass(frozen=True)
class AlignmentReport:
    """共同输入对齐的完整结果。"""

    rows: tuple[EquivalenceRow, ...]
    python_invariants: InvariantReport
    simio_invariants: InvariantReport
    formal_scenarios: tuple[str, ...]
    control_scenarios: tuple[str, ...]
    family_size: int
    equivalent_count: int
    bh_q: float
    bonferroni_threshold: float

    @property
    def invariants_passed(self) -> bool:
        return self.python_invariants.passed and self.simio_invariants.passed

    @property
    def bh_reject_rows(self) -> tuple[EquivalenceRow, ...]:
        return tuple(row for row in self.rows if row.bh_reject)

    @property
    def bonferroni_failed(self) -> tuple[EquivalenceRow, ...]:
        return tuple(
            row for row in self.rows if row.key_metric and not row.bonferroni_reject
        )

    @property
    def passed(self) -> bool:
        return (
            self.invariants_passed
            and self.equivalent_count == self.family_size
            and not self.bonferroni_failed
        )


_EQUIVALENCE_COLUMNS: tuple[str, ...] = (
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
)


def _duplicate_pair_keys(frame: pd.DataFrame) -> list[tuple[str, int]]:
    duplicated = frame.duplicated(subset=["scenario", "seed"], keep=False)
    if not bool(duplicated.any()):
        return []
    sample = frame.loc[duplicated, ["scenario", "seed"]].head(5)
    return [(str(row.scenario), int(row.seed)) for row in sample.itertuples()]


def validate_seed_pairs(
    frame: pd.DataFrame,
    *,
    label: str,
    scenarios: Sequence[str],
    replications: int | None = None,
    expected_seeds: Sequence[int] | None = None,
    require_same_seeds: bool = True,
) -> dict[str, set[int]]:
    """校验 ``(scenario, seed)`` 唯一、每方案日历数与日历集合一致。

    这是 validation / factorial / sensitivity 共用的配对检查：
    - 重复的 ``(scenario, seed)`` 键直接失败；
    - ``replications`` 给定时，每个方案的行数必须等于它；
    - ``expected_seeds`` 给定时，每个方案的 seed 集合必须完全等于它；
    - ``require_same_seeds`` 为真时，所有列出方案的 seed 集合必须相同。
    返回 ``scenario -> seeds``，供调用方做跨实现配对比较。
    """
    missing_columns = [
        column for column in ("scenario", "seed") if column not in frame.columns
    ]
    if missing_columns:
        raise AlignmentError(f"{label} 结果缺少列: {', '.join(missing_columns)}")
    duplicates = _duplicate_pair_keys(frame)
    if duplicates:
        raise AlignmentError(f"{label} 结果存在重复配对键 (scenario, seed): {duplicates}")

    labels = frame["scenario"].astype(str)
    seed_sets: dict[str, set[int]] = {}
    for scenario in scenarios:
        rows = frame.loc[labels == scenario]
        seeds = set(rows["seed"].astype(int))
        if replications is not None and len(rows) != int(replications):
            raise AlignmentError(
                f"{label} 方案 {scenario} 的配对数为 {len(rows)}，"
                f"要求 {int(replications)}"
            )
        if expected_seeds is not None and seeds != set(int(seed) for seed in expected_seeds):
            missing = sorted(set(int(seed) for seed in expected_seeds) - seeds)
            extra = sorted(seeds - set(int(seed) for seed in expected_seeds))
            raise AlignmentError(
                f"{label} 方案 {scenario} 的日历集合不符：缺失 {missing}，多余 {extra}"
            )
        seed_sets[scenario] = seeds

    if require_same_seeds and seed_sets:
        reference_scenario, reference = next(iter(seed_sets.items()))
        for scenario, seeds in seed_sets.items():
            if seeds != reference:
                missing = sorted(reference - seeds)
                extra = sorted(seeds - reference)
                raise AlignmentError(
                    f"{label} 方案 {scenario} 与 {reference_scenario} 的日历不配对："
                    f"缺失 {missing}，多余 {extra}"
                )
    return seed_sets


def _validate_pairing(
    python_frame: pd.DataFrame,
    simio_frame: pd.DataFrame,
    formal_scenarios: Sequence[str],
) -> None:
    python_seeds = validate_seed_pairs(
        python_frame,
        label="Python",
        scenarios=formal_scenarios,
        replications=PAIRED_REPLICATIONS,
    )
    simio_seeds = validate_seed_pairs(
        simio_frame,
        label="Simio",
        scenarios=formal_scenarios,
        replications=PAIRED_REPLICATIONS,
    )
    for scenario in formal_scenarios:
        if python_seeds[scenario] != simio_seeds[scenario]:
            missing = sorted(simio_seeds[scenario] - python_seeds[scenario])
            extra = sorted(python_seeds[scenario] - simio_seeds[scenario])
            raise AlignmentError(
                f"正式方案 {scenario} 的配对日历不完整："
                f"Python 缺失 {missing}，Simio 缺失 {extra}"
            )


def _equivalence_rows(
    python_frame: pd.DataFrame,
    simio_frame: pd.DataFrame,
    formal_scenarios: Sequence[str],
) -> list[EquivalenceRow]:
    pairs = python_frame.merge(
        simio_frame,
        on=["scenario", "seed"],
        how="inner",
        suffixes=("_python", "_simio"),
        validate="one_to_one",
    )
    rows: list[EquivalenceRow] = []
    for scenario in formal_scenarios:
        scenario_pairs = pairs.loc[pairs["scenario"] == scenario].sort_values("seed")
        scenario_simio = simio_frame.loc[simio_frame["scenario"] == scenario]
        for metric in NON_INVARIANT_METRICS:
            python_values = scenario_pairs[f"{metric}_python"].to_numpy(dtype=float)
            simio_values = scenario_pairs[f"{metric}_simio"].to_numpy(dtype=float)
            diffs = python_values - simio_values
            reference_mean = float(scenario_simio[metric].mean())
            delta = delta_for(metric, reference_mean)
            tost = tost_paired(diffs, delta)
            rows.append(
                EquivalenceRow(
                    scenario=scenario,
                    metric=metric,
                    n=tost.n,
                    reference_mean=reference_mean,
                    delta=delta,
                    mean_diff=tost.mean_diff,
                    ci95_low=tost.ci95_low,
                    ci95_high=tost.ci95_high,
                    tost_p=tost.tost_p,
                    equivalent=tost.equivalent,
                    bh_adjusted_p=float("nan"),
                    bh_reject=False,
                    key_metric=metric in KEY_METRICS,
                    bonferroni_threshold=(
                        BONFERRONI_THRESHOLD if metric in KEY_METRICS else float("nan")
                    ),
                    bonferroni_reject=False,
                )
            )
    return rows


def _apply_multiplicity(rows: Sequence[EquivalenceRow]) -> list[EquivalenceRow]:
    pvalues = np.asarray([row.tost_p for row in rows], dtype=float)
    adjusted, bh_reject = bh_fdr(pvalues, q=BH_Q)
    result: list[EquivalenceRow] = []
    for index, row in enumerate(rows):
        is_key = row.key_metric
        bonferroni = (
            bonferroni_reject(row.tost_p, BONFERRONI_KEY_COUNT)
            if is_key
            else False
        )
        result.append(
            EquivalenceRow(
                **{
                    **asdict(row),
                    "bh_adjusted_p": float(adjusted[index]),
                    "bh_reject": bool(bh_reject[index]),
                    "bonferroni_reject": bonferroni,
                }
            )
        )
    return result


def _invariant_summary(report: InvariantReport) -> list[dict[str, object]]:
    return [
        {
            "check": check.name,
            "passed": check.passed,
            "checked_rows": check.checked_rows,
            "failure_rows": check.failure_rows,
            "detail": check.detail,
        }
        for check in report.checks
    ]


def _write_outputs(
    report: AlignmentReport,
    *,
    python_csv: Path,
    simio_csv: Path,
    manifest_path: Path,
    calendar_dir: Path,
    output_dir: Path,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)

    equivalence = pd.DataFrame(
        [asdict(row) for row in report.rows], columns=list(_EQUIVALENCE_COLUMNS)
    )
    equivalence.to_csv(
        output_dir / "equivalence.csv",
        index=False,
        encoding="utf-8-sig",
        lineterminator="\n",
    )

    invariant_rows: list[dict[str, object]] = []
    for source, invariant_report in (
        ("python", report.python_invariants),
        ("simio", report.simio_invariants),
    ):
        for check in invariant_report.checks:
            invariant_rows.append(
                {
                    "source": source,
                    "check": check.name,
                    "passed": check.passed,
                    "checked_rows": check.checked_rows,
                    "failure_rows": check.failure_rows,
                    "detail": check.detail,
                }
            )
    pd.DataFrame(
        invariant_rows,
        columns=("source", "check", "passed", "checked_rows", "failure_rows", "detail"),
    ).to_csv(
        output_dir / "invariants.csv",
        index=False,
        encoding="utf-8-sig",
        lineterminator="\n",
    )

    summary = {
        "spec_version": contract.SPEC_VERSION,
        "generated_at": datetime.now(UTC).isoformat(),
        "python_csv": python_csv.as_posix(),
        "simio_csv": simio_csv.as_posix(),
        "manifest": manifest_path.as_posix(),
        "calendar_dir": calendar_dir.as_posix(),
        "formal_scenarios": list(report.formal_scenarios),
        "control_scenarios": list(report.control_scenarios),
        "metrics_per_scenario": len(NON_INVARIANT_METRICS),
        "family_size": report.family_size,
        "equivalent_count": report.equivalent_count,
        "all_equivalent": report.equivalent_count == report.family_size,
        "bh_q": report.bh_q,
        "bh_reject_count": len(report.bh_reject_rows),
        "bh_reject": [
            {
                "scenario": row.scenario,
                "metric": row.metric,
                "tost_p": row.tost_p,
                "bh_adjusted_p": row.bh_adjusted_p,
            }
            for row in report.bh_reject_rows
        ],
        "bonferroni_threshold": report.bonferroni_threshold,
        "bonferroni_passed_count": sum(
            1 for row in report.rows if row.key_metric and row.bonferroni_reject
        ),
        "bonferroni_failed": [
            {
                "scenario": row.scenario,
                "metric": row.metric,
                "tost_p": row.tost_p,
                "threshold": row.bonferroni_threshold,
            }
            for row in report.bonferroni_failed
        ],
        "bonferroni": {
            "alpha": ALPHA,
            "key_count": BONFERRONI_KEY_COUNT,
            "threshold": report.bonferroni_threshold,
            "passed_count": sum(
                1
                for row in report.rows
                if row.key_metric and row.bonferroni_reject
            ),
            "failed_count": len(report.bonferroni_failed),
            "failed": [
                {
                    "scenario": row.scenario,
                    "metric": row.metric,
                    "tost_p": row.tost_p,
                    "threshold": row.bonferroni_threshold,
                }
                for row in report.bonferroni_failed
            ],
        },
        "invariants_passed": report.invariants_passed,
        "invariants": {
            "python": _invariant_summary(report.python_invariants),
            "simio": _invariant_summary(report.simio_invariants),
        },
        "overall_passed": report.passed,
    }
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output_dir / "README.md").write_text(
        _render_readme(report, summary), encoding="utf-8"
    )


def _render_readme(report: AlignmentReport, summary: dict[str, object]) -> str:
    bonferroni = summary["bonferroni"]
    assert isinstance(bonferroni, dict)
    lines = [
        "# 共同输入统计等价报告",
        "",
        f"- 生成时间：{summary['generated_at']}",
        f"- Python 结果：`{summary['python_csv']}`",
        f"- Simio 结果：`{summary['simio_csv']}`",
        f"- manifest：`{summary['manifest']}`",
        f"- 日历目录：`{summary['calendar_dir']}`",
        "",
        "## 结论",
        "",
        "| 项目 | 结果 |",
        "| --- | --- |",
        f"| 正式方案 | {', '.join(report.formal_scenarios)} |",
        f"| 控制方案（仅不变量） | {', '.join(report.control_scenarios) or '无'} |",
        f"| 统计 family | {report.family_size} = {len(report.formal_scenarios)} 方案 × {len(NON_INVARIANT_METRICS)} 指标 |",
        f"| 等价通过 | {report.equivalent_count} / {report.family_size} |",
        f"| BH-FDR q={report.bh_q} 拒绝 | {len(report.bh_reject_rows)} |",
        f"| Bonferroni 硬门槛 | p ≤ {report.bonferroni_threshold:.6f}；"
        f"通过 {bonferroni['passed_count']}、失败 {bonferroni['failed_count']} |",
        f"| 不变量 | Python {'通过' if report.python_invariants.passed else '失败'}；"
        f"Simio {'通过' if report.simio_invariants.passed else '失败'} |",
        f"| 总体 | {'通过' if report.passed else '失败'} |",
        "",
        "## 多重比较",
        "",
        f"BH-FDR 对每个正式方案 × 非不变量指标的 TOST p 值组成 family"
        f"（{report.family_size} 项），在 q={report.bh_q} 下控制 FDR。"
        f"预注册关键指标集 K 共 {BONFERRONI_KEY_COUNT} 项，"
        f"要求 p ≤ {ALPHA}/{BONFERRONI_KEY_COUNT} = {report.bonferroni_threshold:.6f}。",
        "",
        "## 不变量",
        "",
        "路径/守恒指标与核账残差按 spec §8.4 精确断言，不进入统计 family：",
        "",
        "| 来源 | 检查 | 结果 | 失败行 |",
        "| --- | --- | --- | --- |",
    ]
    for source, invariant_report in (
        ("Python", report.python_invariants),
        ("Simio", report.simio_invariants),
    ):
        for check in invariant_report.checks:
            status = "通过" if check.passed else "失败"
            lines.append(
                f"| {source} | `{check.name}` | {status} | {check.failure_rows} |"
            )
    lines += [
        "",
        "## 已知限制",
        "",
        "- 控制方案 ArbOffS1 / ArbOffS3 只做 `ArbTrades == 0` 等不变量检查，不进入正式等价 family。",
        "- 残差指标（ReserveErrorA/B、AccountingErrorB）既接受逐行不变量断言，也按 δ=1e-6 参与统计 family。",
        "- 本报告只覆盖共同日历配对主门槛；独立日历 Welch 复核（T9）与极端值（T10）不在本报告范围。",
        "",
    ]
    if report.bonferroni_failed:
        lines += ["## Bonferroni 失败项", "", "| 方案 | 指标 | TOST p |", "| --- | --- | --- |"]
        for row in report.bonferroni_failed:
            lines.append(f"| {row.scenario} | `{row.metric}` | {row.tost_p:.6g} |")
        lines.append("")
    if not report.passed:
        lines += ["## 未通过等价检验的方案×指标", "", "| 方案 | 指标 | 均值差 | δ | TOST p |", "| --- | --- | --- | --- | --- |"]
        for row in report.rows:
            if not row.equivalent:
                lines.append(
                    f"| {row.scenario} | `{row.metric}` | {row.mean_diff:.6g} | "
                    f"{row.delta:.6g} | {row.tost_p:.6g} |"
                )
        lines.append("")
    return "\n".join(lines)


def compare_common(
    python_csv: str | Path,
    simio_csv: str | Path,
    manifest_path: str | Path,
    calendar_dir: str | Path,
    output_dir: str | Path,
    scenarios: Sequence[str] | None = None,
) -> AlignmentReport:
    """比较共同日历上的 Python 与 Simio 结果。

    先做 manifest/schema/哈希校验；校验失败直接抛错，不进入统计。随后按
    ``(scenario, seed)`` 配对正式方案，计算 δ、TOST、BH-FDR 与 Bonferroni，
    并写出 ``equivalence.csv``、``invariants.csv``、``summary.json``、``README.md``。
    """
    python_path = Path(python_csv)
    simio_path = Path(simio_csv)
    calendar_path = Path(calendar_dir)
    output_path = Path(output_dir)

    manifest = contract.load_manifest(manifest_path)
    contract.validate_manifest(manifest, simio_path, calendar_dir=calendar_path)
    simio_frame = contract.load_results(simio_path, manifest)
    python_frame = contract.load_results(python_path)

    if scenarios is None:
        formal_scenarios = FORMAL_SCENARIO_NAMES
    else:
        formal_scenarios = tuple(dict.fromkeys(str(name) for name in scenarios))
        if not formal_scenarios:
            raise AlignmentError("正式方案集合不能为空")
        unknown = sorted(set(formal_scenarios) - set(FORMAL_SCENARIO_NAMES))
        if unknown:
            raise AlignmentError(f"未知正式方案: {', '.join(unknown)}")

    present_scenarios = set(python_frame["scenario"].astype(str)) | set(
        simio_frame["scenario"].astype(str)
    )
    control_scenarios = tuple(
        sorted(name for name in present_scenarios if name.startswith("ArbOff"))
    )
    unexpected = sorted(
        present_scenarios - set(formal_scenarios) - set(control_scenarios)
    )
    if unexpected:
        raise AlignmentError(f"结果包含未声明的方案: {', '.join(unexpected)}")

    _validate_pairing(python_frame, simio_frame, formal_scenarios)
    rows = _equivalence_rows(python_frame, simio_frame, formal_scenarios)
    rows = _apply_multiplicity(rows)

    report = AlignmentReport(
        rows=tuple(rows),
        python_invariants=check_invariants(python_frame),
        simio_invariants=check_invariants(simio_frame),
        formal_scenarios=tuple(formal_scenarios),
        control_scenarios=control_scenarios,
        family_size=len(formal_scenarios) * len(NON_INVARIANT_METRICS),
        equivalent_count=sum(1 for row in rows if row.equivalent),
        bh_q=BH_Q,
        bonferroni_threshold=BONFERRONI_THRESHOLD,
    )
    _write_outputs(
        report,
        python_csv=python_path,
        simio_csv=simio_path,
        manifest_path=Path(manifest_path),
        calendar_dir=calendar_path,
        output_dir=output_path,
    )
    return report
