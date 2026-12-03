"""参数灵敏度（OFAT）与套利关闭对照效应。

本模块只复用主实验 S1–S8 与 ArbOffS1/ArbOffS3 的逐次结果，不新增模拟：

- 费率、波动率、大单占比的 OFAT 效应：对其它两个因素各水平取平均，
  得到每个日历的配对差，再跨日历取均值与 95% t 区间；
- 套利关闭对照：``S1 − ArbOffS1``、``S3 − ArbOffS3`` 同日历配对。

输入只允许主实验方案。任何 ``X*`` 边界场景或未知方案都会被拒绝，从结构上
保证极端值不混入主实验的均值与置信区间。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from .contract import EXPECTED_METRIC_COLUMNS
from .runner import t_critical_95
from .validation import (
    AMOUNT_METRICS,
    COUNT_METRICS,
    INVARIANT_METRICS,
    PERCENTAGE_POINT_METRICS,
    RATIO_METRICS,
    RESIDUAL_METRICS,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]

FORMAL_SCENARIOS: tuple[str, ...] = (
    "S1",
    "S2",
    "S3",
    "S4",
    "S5",
    "S6",
    "S7",
    "S8",
)
CONTROL_SCENARIOS: tuple[str, ...] = ("ArbOffS1", "ArbOffS3")
EXPECTED_SCENARIOS: frozenset[str] = frozenset((*FORMAL_SCENARIOS, *CONTROL_SCENARIOS))
NON_INVARIANT_METRICS: tuple[str, ...] = tuple(
    metric for metric in EXPECTED_METRIC_COLUMNS if metric not in INVARIANT_METRICS
)

#: 每个因子在其它两个因素各水平上的四组配对（低水平 → 高水平）。
FACTOR_PAIRS: dict[str, tuple[tuple[str, str], ...]] = {
    "fee": (("S1", "S5"), ("S2", "S6"), ("S3", "S7"), ("S4", "S8")),
    "volatility": (("S1", "S3"), ("S2", "S4"), ("S5", "S7"), ("S6", "S8")),
    "large_mix": (("S1", "S2"), ("S3", "S4"), ("S5", "S6"), ("S7", "S8")),
}
FACTORS: tuple[str, ...] = tuple(FACTOR_PAIRS)

#: 套利关闭对照：同一日历上的「开启 − 关闭」配对。
ARB_CONTROL_COMPARISONS: tuple[tuple[str, str], ...] = (
    ("S1", "ArbOffS1"),
    ("S3", "ArbOffS3"),
)
ARB_CONTROL_LABELS: tuple[str, ...] = tuple(
    f"{enabled}-{disabled}" for enabled, disabled in ARB_CONTROL_COMPARISONS
)

DEFAULT_PYTHON_COMMON = (
    _REPO_ROOT / "simio" / "results" / "revised" / "python" / "common"
    / "Python逐次运行结果.csv"
)
DEFAULT_SIMIO_COMMON = (
    _REPO_ROOT / "simio" / "results" / "revised" / "common" / "Simio逐次运行结果.csv"
)

SENSITIVITY_COLUMNS: tuple[str, ...] = (
    "source",
    "factor",
    "metric",
    "unit",
    "n",
    "delta_mean",
    "ci95_low",
    "ci95_high",
    "pairs",
)
ARB_EFFECT_COLUMNS: tuple[str, ...] = (
    "source",
    "comparison",
    "metric",
    "unit",
    "n",
    "delta_mean",
    "ci95_low",
    "ci95_high",
)


@dataclass(frozen=True)
class SensitivityResult:
    """灵敏度表与套利关闭对照效应表。"""

    sensitivity: pd.DataFrame
    arb_control_effects: pd.DataFrame
    sensitivity_path: Path | None = None
    arb_control_effects_path: Path | None = None


def metric_unit(metric: str) -> str:
    """返回指标的单位标签（A/B/count/ratio/percentage point/residual）。"""
    if metric in AMOUNT_METRICS:
        if metric.endswith("A"):
            return "A"
        if metric.endswith("B"):
            return "B"
        if metric == "Shares":
            return "shares"
        return "amount"
    if metric in COUNT_METRICS:
        return "count"
    if metric in RATIO_METRICS:
        return "ratio"
    if metric in PERCENTAGE_POINT_METRICS:
        return "percentage point"
    if metric in RESIDUAL_METRICS:
        return "B (residual)"
    return "value"


def _validate_frame(
    source: str,
    frame: pd.DataFrame,
    metrics: Sequence[str],
) -> None:
    required = {"scenario", "seed", *metrics}
    missing_columns = sorted(required.difference(frame.columns))
    if missing_columns:
        raise ValueError(f"{source} 结果缺少列: {', '.join(missing_columns)}")

    labels = frame["scenario"].astype(str)
    present = set(labels)
    unexpected = sorted(present - EXPECTED_SCENARIOS)
    if unexpected:
        raise ValueError(
            f"{source} 结果含边界或未知方案: {', '.join(unexpected)}；"
            "灵敏度分析只接受 S1–S8 与 ArbOffS1/ArbOffS3"
        )
    missing_scenarios = [name for name in FORMAL_SCENARIOS if name not in present]
    if missing_scenarios:
        raise ValueError(f"{source} 结果缺少正式方案: {', '.join(missing_scenarios)}")
    missing_controls = [name for name in CONTROL_SCENARIOS if name not in present]
    if missing_controls:
        raise ValueError(f"{source} 结果缺少套利对照方案: {', '.join(missing_controls)}")

    duplicated = frame.duplicated(subset=["scenario", "seed"], keep=False)
    if bool(duplicated.any()):
        sample = frame.loc[duplicated, ["scenario", "seed"]].head(3).to_dict(
            orient="records"
        )
        raise ValueError(f"{source} 结果存在重复键 (scenario, seed): {sample}")

    seed_sets: dict[str, set[int]] = {}
    for scenario in FORMAL_SCENARIOS:
        seed_sets[scenario] = set(
            frame.loc[labels == scenario, "seed"].astype(int)
        )
    reference = seed_sets[FORMAL_SCENARIOS[0]]
    if len(reference) < 2:
        raise ValueError(f"{source} 结果至少需要 2 个共同日历才能计算 95% 区间")
    for scenario, seeds in seed_sets.items():
        if seeds != reference:
            raise ValueError(
                f"{source} 方案 {scenario} 的日历与 {FORMAL_SCENARIOS[0]} 不配对"
            )
    for enabled, disabled in ARB_CONTROL_COMPARISONS:
        control_seeds = set(
            frame.loc[labels == disabled, "seed"].astype(int)
        )
        if control_seeds != seed_sets[enabled]:
            raise ValueError(
                f"{source} 套利对照 {enabled}-{disabled} 的日历不配对"
            )


def _summarise(effect: pd.Series) -> tuple[int, float, float, float]:
    n = int(effect.size)
    mean = float(effect.mean())
    if n < 2:
        return n, mean, mean, mean
    standard_error = float(effect.std(ddof=1)) / math.sqrt(n)
    half_width = t_critical_95(n - 1) * standard_error
    return n, mean, mean - half_width, mean + half_width


def _ofat_effect(
    wide: pd.DataFrame,
    pairs: Sequence[tuple[str, str]],
) -> pd.Series:
    """对其它因素各水平取平均，得到每个日历的配对效应。"""
    differences = pd.concat(
        [wide[high] - wide[low] for low, high in pairs],
        axis=1,
    )
    return differences.mean(axis=1)


def compute_sensitivity(
    frames: Mapping[str, pd.DataFrame],
    metrics: Sequence[str] | None = None,
) -> SensitivityResult:
    """从逐次宽表计算 OFAT 效应与套利关闭对照效应。

    ``frames`` 的键是来源标签（``python`` / ``simio``）；每个宽表必须包含
    ``scenario, seed`` 和全部指标列。边界场景会被拒绝。
    """
    selected_metrics = tuple(metrics) if metrics is not None else NON_INVARIANT_METRICS
    if not selected_metrics:
        raise ValueError("至少需要一个指标")

    for source, frame in frames.items():
        _validate_frame(source, frame, selected_metrics)

    sensitivity_rows: list[dict[str, object]] = []
    arb_rows: list[dict[str, object]] = []

    for source, frame in frames.items():
        for metric in selected_metrics:
            wide = frame.pivot(index="seed", columns="scenario", values=metric)
            for factor in FACTORS:
                pairs = FACTOR_PAIRS[factor]
                effect = _ofat_effect(wide, pairs)
                n, mean, low, high = _summarise(effect)
                sensitivity_rows.append(
                    {
                        "source": source,
                        "factor": factor,
                        "metric": metric,
                        "unit": metric_unit(metric),
                        "n": n,
                        "delta_mean": mean,
                        "ci95_low": low,
                        "ci95_high": high,
                        "pairs": ";".join(f"{low_name}->{high_name}" for low_name, high_name in pairs),
                    }
                )
            for enabled, disabled in ARB_CONTROL_COMPARISONS:
                effect = wide[enabled] - wide[disabled]
                n, mean, low, high = _summarise(effect)
                arb_rows.append(
                    {
                        "source": source,
                        "comparison": f"{enabled}-{disabled}",
                        "metric": metric,
                        "unit": metric_unit(metric),
                        "n": n,
                        "delta_mean": mean,
                        "ci95_low": low,
                        "ci95_high": high,
                    }
                )

    return SensitivityResult(
        sensitivity=pd.DataFrame(sensitivity_rows, columns=list(SENSITIVITY_COLUMNS)),
        arb_control_effects=pd.DataFrame(arb_rows, columns=list(ARB_EFFECT_COLUMNS)),
    )


def _read_results(path: str | Path) -> pd.DataFrame:
    frame = pd.read_csv(Path(path), encoding="utf-8-sig")
    return frame


def run_sensitivity(
    output_dir: str | Path,
    *,
    python_csv: str | Path | None = None,
    simio_csv: str | Path | None = None,
    metrics: Sequence[str] | None = None,
) -> SensitivityResult:
    """读取 Python/Simio 共同日历逐次结果，写出两张灵敏度表。"""
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    python_path = Path(python_csv) if python_csv is not None else DEFAULT_PYTHON_COMMON
    simio_path = Path(simio_csv) if simio_csv is not None else DEFAULT_SIMIO_COMMON

    frames = {
        "python": _read_results(python_path),
        "simio": _read_results(simio_path),
    }
    result = compute_sensitivity(frames, metrics=metrics)
    sensitivity_path = target / "sensitivity.csv"
    arb_path = target / "arb_control_effects.csv"
    result.sensitivity.to_csv(
        sensitivity_path, index=False, encoding="utf-8-sig", lineterminator="\n"
    )
    result.arb_control_effects.to_csv(
        arb_path, index=False, encoding="utf-8-sig", lineterminator="\n"
    )
    return SensitivityResult(
        sensitivity=result.sensitivity,
        arb_control_effects=result.arb_control_effects,
        sensitivity_path=sensitivity_path,
        arb_control_effects_path=arb_path,
    )


__all__ = [
    "ARB_CONTROL_COMPARISONS",
    "ARB_CONTROL_LABELS",
    "ARB_EFFECT_COLUMNS",
    "CONTROL_SCENARIOS",
    "EXPECTED_SCENARIOS",
    "FACTORS",
    "FACTOR_PAIRS",
    "FORMAL_SCENARIOS",
    "NON_INVARIANT_METRICS",
    "SENSITIVITY_COLUMNS",
    "SensitivityResult",
    "compute_sensitivity",
    "metric_unit",
    "run_sensitivity",
]
