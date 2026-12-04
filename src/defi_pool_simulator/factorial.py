"""2×2×2 全因子效应、经典 ANOVA、独立 Welch 复核与跨实现效应。

本模块实现 ``docs/modeling-spec.md`` §8.2、§8.3、§8.6：

- 8 个正式方案的单元格均值与 95% t 区间；
- 三个主效应、三个二阶交互、三阶交互的配对区间与标准化效应量；
- 以每次日历运行为观测的平衡固定效应 ANOVA 表（残差 df 由 8×(n−1) 决定）；
- Python 独立日历与 Simio 独立日历的非配对 Welch 等价复核；
- 关闭套利对照效应与 Python/Simio 跨实现效应等价。

所有区间都先按日历计算对比，再对日历值取 t 区间；ANOVA 的配对稳健性由
配对区间单独承担。本模块不伪造 Simio 结果：独立日历证据缺失时只写空表并
在汇总中说明跳过原因。
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

from . import contract
from .contract import (
    EXPECTED_METRIC_COLUMNS,
    ManifestError,
    SchemaError,
)
from .parameters import (
    FORMAL_SCENARIOS,
    CalendarSet,
    Scenario,
    seeds_for,
)
from .validation import (
    NON_INVARIANT_METRICS,
    AlignmentError,
    bh_fdr,
    delta_for,
    metric_unit,
    validate_seed_pairs,
)

ALPHA = 0.05
FORMAL_SCENARIO_NAMES: tuple[str, ...] = tuple(
    scenario.name for scenario in FORMAL_SCENARIOS
)

def _two_level_sign(value: float, levels: tuple[float, ...], *, label: str) -> int:
    """把因子的两个水平编码为 −1 / +1；水平数不是 2 时直接失败。"""
    if len(levels) != 2:
        raise ValueError(f"正式网格的{label}必须有且仅有两个水平，实际为 {levels}")
    low, high = levels
    if value == low:
        return -1
    if value == high:
        return 1
    raise ValueError(f"{label}取值 {value!r} 不在水平 {levels} 内")


def _derive_effect_signs(scenarios: Sequence[Scenario]) -> dict[str, tuple[int, int, int]]:
    """从方案表推导 2×2×2 效应编码（A=费率、B=波动、C=大单，spec §8.6）。"""
    fees = tuple(sorted({scenario.fee for scenario in scenarios}))
    sigmas = tuple(sorted({scenario.sigma for scenario in scenarios}))
    mixes = tuple(sorted({float(scenario.mix_level) for scenario in scenarios}))
    signs = {
        scenario.name: (
            _two_level_sign(scenario.fee, fees, label="费率"),
            _two_level_sign(scenario.sigma, sigmas, label="波动率"),
            _two_level_sign(float(scenario.mix_level), mixes, label="大单占比"),
        )
        for scenario in scenarios
    }
    if len(signs) != 8 or len(set(signs.values())) != 8:
        raise ValueError("正式方案必须构成完整的 2×2×2 网格")
    return signs


#: 2×2×2 效应编码：A=费率、B=波动、C=大单（spec §8.6），由参数方案表推导。
EFFECT_SIGNS: dict[str, tuple[int, int, int]] = _derive_effect_signs(FORMAL_SCENARIOS)

#: 正式对比效应（不含 grand mean）。
FACTOR_EFFECTS: tuple[str, ...] = (
    "fee",
    "sigma",
    "mix",
    "fee:sigma",
    "fee:mix",
    "sigma:mix",
    "fee:sigma:mix",
)

#: 效应长表包含的 8 行/指标：7 个正式对比 + grand mean 参考行。
EFFECT_NAMES: tuple[str, ...] = (*FACTOR_EFFECTS, "grand_mean")

#: 经典 ANOVA 的来源顺序（spec §8.6）。
ANOVA_SOURCES: tuple[str, ...] = (*FACTOR_EFFECTS, "residual")

ARB_CONTROL_PAIRS: tuple[tuple[str, str], ...] = (
    ("S1", "ArbOffS1"),
    ("S3", "ArbOffS3"),
)

ARB_METRICS: tuple[str, ...] = (
    "VolumeA",
    "ReserveA",
    "ReserveB",
    "PassiveVsHoldPct",
    "ArbTrades",
)

DEFAULT_METRICS: tuple[str, ...] = NON_INVARIANT_METRICS

DEFAULT_OUTPUT_DIR = Path("simio/results/revised/analysis")
_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_COMMON_CALENDAR_DIR = _REPO_ROOT / "simio" / "run_pack" / "common"
DEFAULT_INDEPENDENT_CALENDAR_DIR = _REPO_ROOT / "simio" / "run_pack" / "independent"


def _selected_metrics(metrics: Iterable[str] | None) -> tuple[str, ...]:
    if metrics is None:
        return DEFAULT_METRICS
    selected = tuple(dict.fromkeys(str(metric) for metric in metrics))
    if not selected:
        raise ValueError("至少需要一个指标")
    missing = [metric for metric in selected if metric not in EXPECTED_METRIC_COLUMNS]
    if missing:
        raise ValueError(f"未知指标: {', '.join(missing)}")
    return selected


def _require_columns(frame: pd.DataFrame, columns: Iterable[str]) -> None:
    missing = [column for column in columns if column not in frame.columns]
    if missing:
        raise SchemaError(f"分析输入缺少列: {', '.join(missing)}")


def _formal_frame(frame: pd.DataFrame, *, require_all: bool = True) -> pd.DataFrame:
    """筛选正式方案，校验唯一键与平衡的日历标签集合。"""
    if not isinstance(frame, pd.DataFrame):
        raise SchemaError("分析输入必须是 pandas DataFrame")
    _require_columns(frame, ("scenario", "seed"))
    labels = frame["scenario"].astype(str)
    formal = frame.loc[labels.isin(FORMAL_SCENARIO_NAMES)].copy()
    formal["scenario"] = formal["scenario"].astype(str)
    formal["seed"] = formal["seed"].astype(int)

    if formal.empty:
        raise ValueError("输入不包含任何正式方案 S1–S8")

    present = set(formal["scenario"])
    if require_all:
        missing = [name for name in FORMAL_SCENARIO_NAMES if name not in present]
        extra = sorted(present - set(FORMAL_SCENARIO_NAMES))
        if missing or extra:
            raise ValueError(
                "全因子分析需要完整 8 个正式方案："
                f"缺失 {missing or '无'}，多余 {extra or '无'}"
            )

    scenarios_to_check = (
        list(FORMAL_SCENARIO_NAMES)
        if require_all
        else list(formal["scenario"].drop_duplicates())
    )
    validate_seed_pairs(
        formal,
        label="正式方案",
        scenarios=scenarios_to_check,
        require_same_seeds=True,
    )

    return formal


def _interval(values: np.ndarray) -> dict[str, float]:
    """对一组日历值计算均值与 95% t 区间。"""
    array = np.asarray(values, dtype=float)
    if array.ndim != 1 or array.size == 0:
        raise ValueError("区间输入必须是一维非空数组")
    if not np.isfinite(array).all():
        raise ValueError("区间输入包含 NaN/Inf")
    n = int(array.size)
    mean = float(array.mean())
    sd = float(array.std(ddof=1)) if n >= 2 else 0.0
    se = sd / math.sqrt(n) if n > 0 else 0.0
    degrees = max(n - 1, 1)
    t_critical = float(stats.t.ppf(1.0 - ALPHA / 2.0, degrees))
    return {
        "n": float(n),
        "mean": mean,
        "sd": sd,
        "se": se,
        "t_critical": t_critical,
        "ci95_low": mean - t_critical * se,
        "ci95_high": mean + t_critical * se,
    }


def _paired_matrix(formal: pd.DataFrame, metric: str) -> np.ndarray:
    _require_columns(formal, (metric,))
    pivot = formal.pivot(index="seed", columns="scenario", values=metric)
    missing = [name for name in FORMAL_SCENARIO_NAMES if name not in pivot.columns]
    if missing:
        raise ValueError(f"指标 {metric} 缺少方案列: {', '.join(missing)}")
    pivot = pivot.loc[:, list(FORMAL_SCENARIO_NAMES)]
    if pivot.isna().any().any():
        raise ValueError(f"指标 {metric} 的日历×方案矩阵不完整")
    return pivot.to_numpy(dtype=float)


def _effect_signs(effect: str) -> np.ndarray:
    if effect == "fee":
        return np.asarray([EFFECT_SIGNS[name][0] for name in FORMAL_SCENARIO_NAMES], dtype=float)
    if effect == "sigma":
        return np.asarray([EFFECT_SIGNS[name][1] for name in FORMAL_SCENARIO_NAMES], dtype=float)
    if effect == "mix":
        return np.asarray([EFFECT_SIGNS[name][2] for name in FORMAL_SCENARIO_NAMES], dtype=float)
    if effect == "fee:sigma":
        return _effect_signs("fee") * _effect_signs("sigma")
    if effect == "fee:mix":
        return _effect_signs("fee") * _effect_signs("mix")
    if effect == "sigma:mix":
        return _effect_signs("sigma") * _effect_signs("mix")
    if effect == "fee:sigma:mix":
        return _effect_signs("fee") * _effect_signs("sigma") * _effect_signs("mix")
    raise ValueError(f"未知效应 {effect!r}")


def cell_means(
    df: pd.DataFrame, metrics: Iterable[str] | None = None
) -> pd.DataFrame:
    """8 个正式方案的指标均值与 95% t 区间（n=30）长表。"""
    selected = _selected_metrics(metrics)
    _require_columns(df, ("scenario", "seed", *selected))
    formal = _formal_frame(df, require_all=True)

    s1_means: dict[str, float] = {}
    for metric in selected:
        s1_values = formal.loc[formal["scenario"] == "S1", metric].to_numpy(dtype=float)
        s1_means[metric] = float(s1_values.mean())

    rows: list[dict[str, object]] = []
    for metric in selected:
        unit = metric_unit(metric)
        for scenario in FORMAL_SCENARIO_NAMES:
            values = formal.loc[formal["scenario"] == scenario, metric].to_numpy(dtype=float)
            interval = _interval(values)
            reference = s1_means[metric]
            rows.append(
                {
                    "scenario": scenario,
                    "metric": metric,
                    "unit": unit,
                    "n": int(interval["n"]),
                    "mean": interval["mean"],
                    "sd": interval["sd"],
                    "se": interval["se"],
                    "t_critical": interval["t_critical"],
                    "ci95_low": interval["ci95_low"],
                    "ci95_high": interval["ci95_high"],
                    "rel_s1_pct": (
                        100.0 * (interval["mean"] / reference - 1.0)
                        if reference != 0.0
                        else float("nan")
                    ),
                }
            )
    return pd.DataFrame(
        rows,
        columns=(
            "scenario",
            "metric",
            "unit",
            "n",
            "mean",
            "sd",
            "se",
            "t_critical",
            "ci95_low",
            "ci95_high",
            "rel_s1_pct",
        ),
    )


def factorial_effects(
    df: pd.DataFrame, metrics: Iterable[str] | None = None
) -> pd.DataFrame:
    """主效应、二阶/三阶交互与 grand mean 的配对区间长表。

    每个对比先在每个日历上计算 ``(1/4) Σ sign * value``，再对日历值取
    ``t(0.975, n-1)`` 区间；不是用单元格均值的独立区间近似。
    """
    selected = _selected_metrics(metrics)
    _require_columns(df, ("scenario", "seed", *selected))
    formal = _formal_frame(df, require_all=True)

    s1_index = FORMAL_SCENARIO_NAMES.index("S1")
    rows: list[dict[str, object]] = []
    per_calendar_values: dict[tuple[str, str], np.ndarray] = {}
    for metric in selected:
        matrix = _paired_matrix(formal, metric)
        s1_mean = float(matrix[:, s1_index].mean())
        unit = metric_unit(metric)

        for effect in FACTOR_EFFECTS:
            per_calendar = matrix @ _effect_signs(effect) / 4.0
            per_calendar_values[(metric, effect)] = per_calendar
            interval = _interval(per_calendar)
            sd = interval["sd"]
            rows.append(
                {
                    "metric": metric,
                    "effect": effect,
                    "unit": unit,
                    "n": int(interval["n"]),
                    "estimate": interval["mean"],
                    "se": interval["se"],
                    "t_critical": interval["t_critical"],
                    "ci95_low": interval["ci95_low"],
                    "ci95_high": interval["ci95_high"],
                    "std_effect": (
                        interval["mean"] / sd if sd > 0.0 else float("nan")
                    ),
                    "rel_s1_pct": (
                        100.0 * interval["mean"] / s1_mean
                        if s1_mean != 0.0
                        else float("nan")
                    ),
                    "s1_mean": s1_mean,
                }
            )

        grand = matrix.mean(axis=1)
        per_calendar_values[(metric, "grand_mean")] = grand
        interval = _interval(grand)
        rows.append(
            {
                "metric": metric,
                "effect": "grand_mean",
                "unit": unit,
                "n": int(interval["n"]),
                "estimate": interval["mean"],
                "se": interval["se"],
                "t_critical": interval["t_critical"],
                "ci95_low": interval["ci95_low"],
                "ci95_high": interval["ci95_high"],
                "std_effect": float("nan"),
                "rel_s1_pct": (
                    100.0 * interval["mean"] / s1_mean
                    if s1_mean != 0.0
                    else float("nan")
                ),
                "s1_mean": s1_mean,
            }
        )

    result = pd.DataFrame(
        rows,
        columns=(
            "metric",
            "effect",
            "unit",
            "n",
            "estimate",
            "se",
            "t_critical",
            "ci95_low",
            "ci95_high",
            "std_effect",
            "rel_s1_pct",
            "s1_mean",
        ),
    )
    # 同日历上的逐日历对比值只在内存中传递给跨实现配对比较；写盘时不序列化。
    # 存为 Python 元组而不是 ndarray，避免 pandas 在 merge/concat 时比较 attrs
    # 触发数组真值歧义。
    result.attrs["per_calendar"] = {
        key: tuple(float(value) for value in values)
        for key, values in per_calendar_values.items()
    }
    return result


def anova_table(df: pd.DataFrame, metric: str) -> pd.DataFrame:
    """平衡 2×2×2 固定效应 ANOVA 表（残差 df = 总行数 − 8）。"""
    _require_columns(df, ("scenario", "seed", metric))
    formal = _formal_frame(df, require_all=True)
    counts = formal.groupby("scenario", sort=False).size()
    if counts.nunique() != 1 or int(counts.iloc[0]) < 1:
        raise ValueError(f"ANOVA 需要平衡设计，当前各方案行数: {counts.to_dict()}")

    total = len(formal)
    if total <= len(FACTOR_EFFECTS) + 1:
        raise ValueError("ANOVA 观测数不足以估计 8 个参数")

    a = np.asarray([EFFECT_SIGNS[name][0] for name in formal["scenario"]], dtype=float)
    b = np.asarray([EFFECT_SIGNS[name][1] for name in formal["scenario"]], dtype=float)
    c = np.asarray([EFFECT_SIGNS[name][2] for name in formal["scenario"]], dtype=float)
    columns = {
        "fee": a,
        "sigma": b,
        "mix": c,
        "fee:sigma": a * b,
        "fee:mix": a * c,
        "sigma:mix": b * c,
        "fee:sigma:mix": a * b * c,
    }
    design = np.column_stack([np.ones(total), *columns.values()])
    response = formal[metric].to_numpy(dtype=float)
    beta, *_ = np.linalg.lstsq(design, response, rcond=None)
    residual = response - design @ beta
    ss_residual = float(residual @ residual)
    df_residual = total - design.shape[1]
    ms_residual = ss_residual / df_residual

    rows: list[dict[str, object]] = []
    for index, source in enumerate(FACTOR_EFFECTS, start=1):
        column = design[:, index]
        ss = float(beta[index] ** 2 * np.sum(column**2))
        ms = ss  # 每个来源 df = 1
        if ms_residual > 0.0:
            f_value = ms / ms_residual
            p_value = float(stats.f.sf(f_value, 1, df_residual))
        elif ss > 0.0:
            f_value = float("inf")
            p_value = 0.0
        else:
            f_value = 0.0
            p_value = 1.0
        denominator = ss + ss_residual
        partial_eta_sq = ss / denominator if denominator > 0.0 else 0.0
        rows.append(
            {
                "source": source,
                "ss": ss,
                "df": 1,
                "ms": ms,
                "F": f_value,
                "p": p_value,
                "partial_eta_sq": partial_eta_sq,
            }
        )
    rows.append(
        {
            "source": "residual",
            "ss": ss_residual,
            "df": df_residual,
            "ms": ms_residual,
            "F": float("nan"),
            "p": float("nan"),
            "partial_eta_sq": float("nan"),
        }
    )
    return pd.DataFrame(
        rows, columns=("source", "ss", "df", "ms", "F", "p", "partial_eta_sq")
    )


def _tost_welch(
    mean_diff: float, se: float, degrees: float, delta: float
) -> float:
    """返回 Welch TOST 的双单侧 p 值；等价判定另行使用 95% CI。"""
    if se <= 0.0:
        return 0.0 if abs(mean_diff) < delta else 1.0
    p_low = float(stats.t.sf((mean_diff + delta) / se, degrees))
    p_high = float(stats.t.cdf((mean_diff - delta) / se, degrees))
    return max(p_low, p_high)


_WELCH_COLUMNS: tuple[str, ...] = (
    "scenario",
    "metric",
    "unit",
    "n_python",
    "n_simio",
    "python_mean",
    "simio_mean",
    "mean_diff",
    "se",
    "df",
    "t_critical",
    "ci95_low",
    "ci95_high",
    "delta",
    "tost_p",
    "equivalent",
    "verdict",
    "bh_adjusted_p",
    "bh_reject",
)


def welch_unpaired(
    python_ind_df: pd.DataFrame,
    simio_ind_df: pd.DataFrame,
    metric: str,
    reference_means: Mapping[str, float] | None = None,
) -> pd.DataFrame:
    """按 spec §8.2 对正式方案做 Python vs Simio 的非配对 Welch 复核。

    返回每个方案一行。δ 的参考均值按 §8.3 优先取调用方给出的 Simio
    共同日历均值；未提供时退化为 Simio 独立日历均值。
    """
    validator = _selected_metrics([metric])
    assert validator == (metric,)
    _require_columns(python_ind_df, ("scenario", "seed", metric))
    _require_columns(simio_ind_df, ("scenario", "seed", metric))
    python_formal = _formal_frame(python_ind_df, require_all=False)
    simio_formal = _formal_frame(simio_ind_df, require_all=False)

    python_scenarios = set(python_formal["scenario"])
    simio_scenarios = set(simio_formal["scenario"])
    scenarios = [
        name
        for name in FORMAL_SCENARIO_NAMES
        if name in python_scenarios and name in simio_scenarios
    ]
    if not scenarios:
        raise ValueError("Python 与 Simio 独立结果没有共同的正式方案")

    unit = metric_unit(metric)
    rows: list[dict[str, object]] = []
    for scenario in scenarios:
        python_values = python_formal.loc[
            python_formal["scenario"] == scenario, metric
        ].to_numpy(dtype=float)
        simio_values = simio_formal.loc[
            simio_formal["scenario"] == scenario, metric
        ].to_numpy(dtype=float)
        if python_values.size < 2 or simio_values.size < 2:
            raise ValueError(f"方案 {scenario} 的独立样本至少需要 2 个日历")

        n_python = int(python_values.size)
        n_simio = int(simio_values.size)
        python_mean = float(python_values.mean())
        simio_mean = float(simio_values.mean())
        mean_diff = python_mean - simio_mean
        var_python = float(python_values.var(ddof=1))
        var_simio = float(simio_values.var(ddof=1))
        se = math.sqrt(var_python / n_python + var_simio / n_simio)
        if se > 0.0:
            denominator = (var_python / n_python) ** 2 / (n_python - 1) + (
                var_simio / n_simio
            ) ** 2 / (n_simio - 1)
            degrees = se**4 / denominator if denominator > 0.0 else float(n_python + n_simio - 2)
        else:
            degrees = float(n_python + n_simio - 2)
        t_critical = float(stats.t.ppf(1.0 - ALPHA / 2.0, degrees))
        reference_mean = (
            float(reference_means[scenario])
            if reference_means is not None and scenario in reference_means
            else simio_mean
        )
        delta = delta_for(metric, reference_mean)
        tost_p = _tost_welch(mean_diff, se, degrees, delta)
        ci95_low = mean_diff - t_critical * se
        ci95_high = mean_diff + t_critical * se
        if se <= 0.0:
            equivalent = abs(mean_diff) < delta
        else:
            equivalent = bool(
                ci95_low >= -delta and ci95_high <= delta and tost_p <= ALPHA
            )
        if equivalent:
            verdict = "equivalent"
        elif se <= 0.0 or (
            abs(mean_diff) > delta and abs(mean_diff) / se > 3.0
        ):
            verdict = "differs"
        else:
            verdict = "inconclusive"
        rows.append(
            {
                "scenario": scenario,
                "metric": metric,
                "unit": unit,
                "n_python": n_python,
                "n_simio": n_simio,
                "python_mean": python_mean,
                "simio_mean": simio_mean,
                "mean_diff": mean_diff,
                "se": se,
                "df": degrees,
                "t_critical": t_critical,
                "ci95_low": ci95_low,
                "ci95_high": ci95_high,
                "delta": delta,
                "tost_p": tost_p,
                "equivalent": equivalent,
                "verdict": verdict,
                "bh_adjusted_p": float("nan"),
                "bh_reject": False,
            }
        )
    return pd.DataFrame(rows, columns=_WELCH_COLUMNS)


def arb_control_effects(df: pd.DataFrame) -> pd.DataFrame:
    """同一日历配对计算 S1−ArbOffS1、S3−ArbOffS3 的对照效应。"""
    _require_columns(df, ("scenario", "seed", *ARB_METRICS))
    frame = df.copy()
    frame["scenario"] = frame["scenario"].astype(str)
    frame["seed"] = frame["seed"].astype(int)

    rows: list[dict[str, object]] = []
    for treatment, control in ARB_CONTROL_PAIRS:
        treated = frame.loc[frame["scenario"] == treatment]
        controlled = frame.loc[frame["scenario"] == control]
        if treated.empty or controlled.empty:
            continue
        merged = treated.merge(
            controlled,
            on="seed",
            how="inner",
            suffixes=("_treatment", "_control"),
            validate="one_to_one",
        )
        if merged.empty:
            raise ValueError(f"{treatment} 与 {control} 没有同日历配对")
        treated_seeds = validate_seed_pairs(
            treated,
            label=treatment,
            scenarios=[treatment],
            require_same_seeds=False,
        )[treatment]
        control_seeds = validate_seed_pairs(
            controlled,
            label=control,
            scenarios=[control],
            require_same_seeds=False,
        )[control]
        if treated_seeds != control_seeds:
            missing = sorted(control_seeds - treated_seeds)
            extra = sorted(treated_seeds - control_seeds)
            raise ValueError(
                f"{treatment}/{control} 日历不完整：{treatment} 缺失 {missing}，"
                f"{control} 缺失 {extra}"
            )
        for metric in ARB_METRICS:
            treatment_values = merged[f"{metric}_treatment"].to_numpy(dtype=float)
            control_values = merged[f"{metric}_control"].to_numpy(dtype=float)
            diffs = treatment_values - control_values
            interval = _interval(diffs)
            rows.append(
                {
                    "scenario": treatment,
                    "control_scenario": control,
                    "metric": metric,
                    "unit": metric_unit(metric),
                    "n": int(interval["n"]),
                    "mean_treatment": float(treatment_values.mean()),
                    "mean_control": float(control_values.mean()),
                    "mean_diff": interval["mean"],
                    "sd": interval["sd"],
                    "se": interval["se"],
                    "t_critical": interval["t_critical"],
                    "ci95_low": interval["ci95_low"],
                    "ci95_high": interval["ci95_high"],
                }
            )
    if not rows:
        raise ValueError("输入不包含 ArbOffS1/ArbOffS3 对照方案")
    return pd.DataFrame(
        rows,
        columns=(
            "scenario",
            "control_scenario",
            "metric",
            "unit",
            "n",
            "mean_treatment",
            "mean_control",
            "mean_diff",
            "sd",
            "se",
            "t_critical",
            "ci95_low",
            "ci95_high",
        ),
    )


_CROSS_COLUMNS: tuple[str, ...] = (
    "metric",
    "effect",
    "unit",
    "python_estimate",
    "simio_estimate",
    "effect_diff",
    "se",
    "df",
    "t_critical",
    "ci95_low",
    "ci95_high",
    "delta",
    "equivalent",
)


def cross_implementation_effects(
    python_effects: pd.DataFrame, simio_effects: pd.DataFrame
) -> pd.DataFrame:
    """比较 Python 与 Simio 的同一效应，输出效应差、95% CI 与 δ 等价。

    两个效应估计来自同一批共同日历。调用方直接传入 ``factorial_effects``
    的结果时，会利用其内存中的逐日历对比做配对区间；只拿到汇总表时退化为
    两者标准误的 Welch 合成（保守区间）。
    """
    required = ("metric", "effect", "unit", "n", "estimate", "se")
    _require_columns(python_effects, required)
    _require_columns(simio_effects, required)
    merged = python_effects.merge(
        simio_effects,
        on=["metric", "effect"],
        how="inner",
        suffixes=("_python", "_simio"),
        validate="one_to_one",
    )
    merged = merged.sort_values(["metric", "effect"], kind="stable")
    python_per_calendar = python_effects.attrs.get("per_calendar", {})
    simio_per_calendar = simio_effects.attrs.get("per_calendar", {})

    rows: list[dict[str, object]] = []
    for row in merged.itertuples(index=False):
        python_estimate = float(row.estimate_python)
        simio_estimate = float(row.estimate_simio)
        n_python = int(row.n_python)
        n_simio = int(row.n_simio)
        reference_mean = float(getattr(row, "s1_mean_simio", abs(simio_estimate)))
        delta = delta_for(row.metric, reference_mean)

        key = (str(row.metric), str(row.effect))
        if (
            key in python_per_calendar
            and key in simio_per_calendar
            and np.shape(python_per_calendar[key]) == np.shape(simio_per_calendar[key])
        ):
            # 同日历配对：先逐日历做效应差，再取 t 区间。
            per_calendar = np.asarray(python_per_calendar[key], dtype=float) - np.asarray(
                simio_per_calendar[key], dtype=float
            )
            interval = _interval(per_calendar)
            effect_diff = interval["mean"]
            se = interval["se"]
            degrees = float(max(interval["n"] - 1, 1))
            t_critical = interval["t_critical"]
            ci95_low = interval["ci95_low"]
            ci95_high = interval["ci95_high"]
        else:
            # 只有汇总表：两套估计来自不同实现，用 Welch 合成标准误。
            var_python = float(row.se_python) ** 2
            var_simio = float(row.se_simio) ** 2
            effect_diff = python_estimate - simio_estimate
            se = math.sqrt(var_python + var_simio)
            if se > 0.0:
                denominator = var_python**2 / max(n_python - 1, 1) + var_simio**2 / max(
                    n_simio - 1, 1
                )
                degrees = se**4 / denominator if denominator > 0.0 else float(
                    n_python + n_simio - 2
                )
            else:
                degrees = float(n_python + n_simio - 2)
            t_critical = float(stats.t.ppf(1.0 - ALPHA / 2.0, degrees))
            ci95_low = effect_diff - t_critical * se
            ci95_high = effect_diff + t_critical * se

        rows.append(
            {
                "metric": row.metric,
                "effect": row.effect,
                "unit": row.unit_simio,
                "python_estimate": python_estimate,
                "simio_estimate": simio_estimate,
                "effect_diff": effect_diff,
                "se": se,
                "df": degrees,
                "t_critical": t_critical,
                "ci95_low": ci95_low,
                "ci95_high": ci95_high,
                "delta": delta,
                "equivalent": bool(ci95_low >= -delta and ci95_high <= delta),
            }
        )
    return pd.DataFrame(rows, columns=_CROSS_COLUMNS)


@dataclass(frozen=True)
class AnalysisResult:
    """一次完整分析的内存结果（同时已写入 ``output_dir``）。"""

    cell_means: pd.DataFrame
    factorial_effects: pd.DataFrame
    anova: pd.DataFrame
    independent_welch: pd.DataFrame
    arb_control_effects: pd.DataFrame
    cross_implementation_effects: pd.DataFrame
    summary: dict[str, object]
    output_dir: Path


def _load_simio_evidence(
    path: str | Path,
    *,
    calendar_mode: str,
    calendar_dir: str | Path | None = None,
) -> pd.DataFrame:
    """读取 Simio 证据：manifest 必须存在，且模型/日历/结果哈希都必须匹配。"""
    csv_path = Path(path)
    if not csv_path.is_file():
        raise FileNotFoundError(f"Simio 结果 CSV 不存在: {csv_path}")
    manifest_path = csv_path.parent / "manifest.json"
    if not manifest_path.is_file():
        raise ManifestError(f"Simio 证据缺少 manifest.json: {manifest_path}")
    manifest = contract.load_manifest(manifest_path)
    if manifest.calendar_mode != calendar_mode:
        raise ManifestError(
            f"manifest calendar_mode={manifest.calendar_mode!r}，期望 {calendar_mode!r}"
        )
    directory = (
        Path(calendar_dir)
        if calendar_dir is not None
        else (
            DEFAULT_COMMON_CALENDAR_DIR
            if calendar_mode == "common"
            else DEFAULT_INDEPENDENT_CALENDAR_DIR
        )
    )
    contract.validate_manifest(manifest, csv_path, calendar_dir=directory)
    return contract.load_results(csv_path, manifest)


def _load_python_evidence(
    path: str | Path, *, calendar_mode: str
) -> pd.DataFrame:
    """读取 Python 证据；provenance 校验由 ``contract.load_python_results`` 统一完成。"""
    return contract.load_python_results(path, calendar_mode=calendar_mode)


def _validate_common_evidence(
    python_frame: pd.DataFrame, simio_frame: pd.DataFrame
) -> None:
    """共同日历：Python 与 Simio 的 (scenario, seed) 集合必须完全相同。"""
    validate_seed_pairs(
        python_frame,
        label="Python 共同",
        scenarios=FORMAL_SCENARIO_NAMES,
        replications=30,
    )
    validate_seed_pairs(
        simio_frame,
        label="Simio 共同",
        scenarios=FORMAL_SCENARIO_NAMES,
        replications=30,
    )

    def pairs(frame: pd.DataFrame) -> set[tuple[str, int]]:
        return set(
            zip(
                frame["scenario"].astype(str),
                frame["seed"].astype(int),
                strict=True,
            )
        )

    python_pairs = pairs(python_frame)
    simio_pairs = pairs(simio_frame)
    if python_pairs != simio_pairs:
        missing = sorted(simio_pairs - python_pairs)[:5]
        extra = sorted(python_pairs - simio_pairs)[:5]
        raise AlignmentError(
            "共同日历 (scenario, seed) 配对不一致："
            f"Python 缺失 {missing}，Simio 缺失 {extra}"
        )


def _validate_independent_evidence(
    python_frame: pd.DataFrame, simio_frame: pd.DataFrame
) -> None:
    """独立日历：两侧各 30 个指定 seed，且互不相交。"""
    python_seeds = set(seeds_for(CalendarSet.PYTHON_INDEPENDENT))
    simio_seeds = set(seeds_for(CalendarSet.SIMIO_INDEPENDENT))
    if python_seeds & simio_seeds:
        raise AlignmentError("Python 与 Simio 独立日历 seed 集合重叠")
    validate_seed_pairs(
        python_frame,
        label="Python 独立",
        scenarios=FORMAL_SCENARIO_NAMES,
        replications=30,
        expected_seeds=sorted(python_seeds),
    )
    validate_seed_pairs(
        simio_frame,
        label="Simio 独立",
        scenarios=FORMAL_SCENARIO_NAMES,
        replications=30,
        expected_seeds=sorted(simio_seeds),
    )
    if set(python_frame["seed"].astype(int)) != python_seeds:
        raise AlignmentError("Python 独立结果包含非 20271026–20271055 的 seed")
    if set(simio_frame["seed"].astype(int)) != simio_seeds:
        raise AlignmentError("Simio 独立结果包含非 20281026–20281055 的 seed")


def _write_frame(frame: pd.DataFrame, path: Path, columns: Sequence[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if columns is not None:
        frame = frame.reindex(columns=list(columns))
    frame.to_csv(path, index=False, encoding="utf-8-sig", lineterminator="\n")


def _direction(value: float) -> str:
    if not math.isfinite(value) or abs(value) < 1e-12:
        return "zero"
    return "positive" if value > 0.0 else "negative"


def _significant_rows(anova: pd.DataFrame, sources: Sequence[str]) -> list[dict[str, object]]:
    selected = anova.loc[
        anova["source"].isin(sources) & (anova["p"].astype(float) < ALPHA)
    ]
    return [
        {
            "metric": str(row.metric),
            "source": str(row.source),
            "ss": float(row.ss),
            "F": float(row.F),
            "p": float(row.p),
            "partial_eta_sq": float(row.partial_eta_sq),
        }
        for row in selected.itertuples(index=False)
    ]


def _apply_welch_multiplicity(welch: pd.DataFrame) -> pd.DataFrame:
    if welch.empty:
        return welch
    adjusted, reject = bh_fdr(welch["tost_p"].to_numpy(dtype=float))
    result = welch.copy()
    result["bh_adjusted_p"] = adjusted
    result["bh_reject"] = reject
    return result


def analyze_all(
    common_python_csv: str | Path,
    common_simio_csv: str | Path,
    independent_python_csv: str | Path | None,
    independent_simio_csv: str | Path | None,
    output_dir: str | Path = DEFAULT_OUTPUT_DIR,
    *,
    common_calendar_dir: str | Path | None = None,
    independent_calendar_dir: str | Path | None = None,
) -> AnalysisResult:
    """读取共同/独立证据，写出全因子、ANOVA、Welch 与跨实现分析产物。

    主分析使用 Python 共同日历结果；Simio 共同日历结果用于跨实现效应。
    输入证据必须带可校验的 provenance：Simio 侧要求 ``manifest.json`` 与
    模型/日历/结果哈希；Python 侧要求 ``experiment.json`` 的版本、行数与哈希。
    独立日历 Simio 证据缺失时跳过 Welch 复核并在 ``summary.json`` 与
    ``README.md`` 中说明，不伪造任何数值。
    """
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    python_common = _load_python_evidence(common_python_csv, calendar_mode="common")
    simio_common = _load_simio_evidence(
        common_simio_csv,
        calendar_mode="common",
        calendar_dir=common_calendar_dir,
    )
    _validate_common_evidence(python_common, simio_common)

    cell = cell_means(python_common)
    python_effects = factorial_effects(python_common)
    simio_effects = factorial_effects(simio_common)
    anova = pd.concat(
        [
            anova_table(python_common, metric).assign(metric=metric)
            for metric in DEFAULT_METRICS
        ],
        ignore_index=True,
    )
    anova = anova.loc[
        :, ["metric", "source", "ss", "df", "ms", "F", "p", "partial_eta_sq"]
    ]
    arb = arb_control_effects(python_common)
    cross = cross_implementation_effects(python_effects, simio_effects)

    independent_python_path = (
        Path(independent_python_csv) if independent_python_csv is not None else None
    )
    independent_simio_path = (
        Path(independent_simio_csv) if independent_simio_csv is not None else None
    )
    python_independent: pd.DataFrame | None = None
    simio_independent: pd.DataFrame | None = None
    skipped_reasons: list[str] = []
    if independent_python_path is not None and independent_python_path.is_file():
        python_independent = _load_python_evidence(
            independent_python_path, calendar_mode="independent"
        )
    else:
        skipped_reasons.append("缺少 Python 独立日历结果 CSV")
    if independent_simio_path is not None and independent_simio_path.is_file():
        simio_independent = _load_simio_evidence(
            independent_simio_path,
            calendar_mode="independent",
            calendar_dir=independent_calendar_dir,
        )
    else:
        skipped_reasons.append("缺少 Simio 独立日历结果 CSV（T7 证据尚未归档）")

    if python_independent is not None and simio_independent is not None:
        _validate_independent_evidence(python_independent, simio_independent)
        simio_common_means = simio_common.groupby("scenario")[list(DEFAULT_METRICS)].mean()
        welch = pd.concat(
            [
                welch_unpaired(
                    python_independent,
                    simio_independent,
                    metric,
                    reference_means={
                        str(scenario): float(value)
                        for scenario, value in simio_common_means[metric].items()
                    },
                )
                for metric in DEFAULT_METRICS
            ],
            ignore_index=True,
        )
        welch = _apply_welch_multiplicity(welch)
        welch_status = "complete"
        welch_reason = ""
    else:
        welch = pd.DataFrame(columns=_WELCH_COLUMNS)
        welch_status = "skipped"
        welch_reason = "；".join(skipped_reasons)

    _write_frame(cell, output_path / "cell_means.csv")
    _write_frame(python_effects, output_path / "factorial_effects.csv")
    _write_frame(anova, output_path / "anova.csv")
    _write_frame(welch, output_path / "independent_welch.csv", columns=_WELCH_COLUMNS)
    _write_frame(arb, output_path / "arb_control_effects.csv")
    _write_frame(cross, output_path / "cross_implementation_effects.csv")

    interaction_sources = tuple(
        source for source in FACTOR_EFFECTS if ":" in source
    )
    significant_interactions = _significant_rows(anova, interaction_sources)
    significant_main_effects = _significant_rows(anova, ("fee", "sigma", "mix"))

    effect_directions: dict[str, dict[str, str]] = {}
    for metric, group in python_effects.groupby("metric", sort=False):
        effect_directions[str(metric)] = {
            str(row.effect): _direction(float(row.estimate))
            for row in group.itertuples(index=False)
        }

    cross_equivalent = int(cross["equivalent"].sum()) if not cross.empty else 0
    welch_equivalent = int(welch["equivalent"].sum()) if not welch.empty else 0
    welch_ratio = (
        welch_equivalent / len(welch) if not welch.empty else None
    )
    cross_ratio = cross_equivalent / len(cross) if not cross.empty else None
    if not welch.empty:
        point_within_delta = int(
            (welch["mean_diff"].abs() <= welch["delta"]).sum()
        )
        non_equivalent_point_within_delta = int(
            (
                (~welch["equivalent"].astype(bool))
                & (welch["mean_diff"].abs() <= welch["delta"])
            ).sum()
        )
        verdict_counts = {
            verdict: int((welch["verdict"] == verdict).sum())
            for verdict in ("equivalent", "inconclusive", "differs")
        }
        metric_stats = welch.groupby("metric")["equivalent"].agg(["sum", "count"])
        welch_equivalent_metrics = sorted(
            str(metric)
            for metric, row in metric_stats.iterrows()
            if int(row["sum"]) == int(row["count"])
        )
        welch_non_equivalent_metrics = sorted(
            str(metric)
            for metric, row in metric_stats.iterrows()
            if int(row["sum"]) != int(row["count"])
        )
    else:
        welch_equivalent_metrics = []
        welch_non_equivalent_metrics = []
        point_within_delta = 0
        non_equivalent_point_within_delta = 0
        verdict_counts = {"equivalent": 0, "inconclusive": 0, "differs": 0}

    summary: dict[str, object] = {
        "spec_version": contract.SPEC_VERSION,
        "generated_at": datetime.now(UTC).isoformat(),
        "factorial_source": "python_common",
        "inputs": {
            "common_python": Path(common_python_csv).as_posix(),
            "common_simio": Path(common_simio_csv).as_posix(),
            "independent_python": (
                independent_python_path.as_posix()
                if independent_python_path is not None
                else None
            ),
            "independent_simio": (
                independent_simio_path.as_posix()
                if independent_simio_path is not None
                else None
            ),
        },
        "cell_means": {
            "rows": len(cell),
            "metrics": int(cell["metric"].nunique()),
            "scenarios": list(FORMAL_SCENARIO_NAMES),
        },
        "factorial_effects": {
            "rows": len(python_effects),
            "metrics": int(python_effects["metric"].nunique()),
            "effects": list(EFFECT_NAMES),
        },
        "anova": {
            "metrics": int(anova["metric"].nunique()),
            "rows": len(anova),
            "residual_df": int(
                anova.loc[anova["source"] == "residual", "df"].iloc[0]
            ),
            "significant_interactions": significant_interactions,
            "significant_main_effects": significant_main_effects,
        },
        "effect_directions": effect_directions,
        "independent_welch": {
            "status": welch_status,
            "reason": welch_reason,
            "family_size": len(welch),
            "equivalent_count": welch_equivalent,
            "equivalent_ratio": welch_ratio,
            "equivalent_metrics": welch_equivalent_metrics,
            "non_equivalent_metrics": welch_non_equivalent_metrics,
            "point_within_delta_count": point_within_delta,
            "non_equivalent_point_within_delta": non_equivalent_point_within_delta,
            "verdict_counts": verdict_counts,
            "bh_q": 0.05,
            "bh_reject_count": int(welch["bh_reject"].sum()) if not welch.empty else 0,
        },
        "cross_implementation": {
            "rows": len(cross),
            "equivalent_count": cross_equivalent,
            "equivalent_ratio": cross_ratio,
        },
        "arb_control_effects": {
            "rows": len(arb),
            "pairs": [f"{treatment} - {control}" for treatment, control in ARB_CONTROL_PAIRS],
        },
        "limitations": [
            "ANOVA 为平衡设计固定效应模型，假设观测独立同分布；配对稳健性由配对区间单独承担。",
            "跨实现效应在内存中有逐日历对比时用同日历配对区间；只有汇总表时退化为 Welch 合成标准误。",
            "独立 Welch 的 δ 参考均值取 Simio 共同日历均值（§8.3）；独立复核不替代共同日历配对主门槛。",
            "独立 Welch 是异日历非配对复核：对跨日历方差大的指标（如 LPNetIncomeB、PriceRevaluationB、SwapNetB），n=30 下 1% δ 的检验功效有限；未等价不等于实现不一致，需结合共同日历配对主门槛解读。",
            *(
                [f"独立 Welch 未运行：{welch_reason}。"]
                if welch_status == "skipped"
                else []
            ),
        ],
    }
    (output_path / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output_path / "README.md").write_text(
        _render_readme(
            summary,
            cell=cell,
            effects=python_effects,
            anova=anova,
            welch=welch,
            arb=arb,
            cross=cross,
        ),
        encoding="utf-8",
    )

    return AnalysisResult(
        cell_means=cell,
        factorial_effects=python_effects,
        anova=anova,
        independent_welch=welch,
        arb_control_effects=arb,
        cross_implementation_effects=cross,
        summary=summary,
        output_dir=output_path,
    )


def _render_readme(
    summary: dict[str, object],
    *,
    cell: pd.DataFrame,
    effects: pd.DataFrame,
    anova: pd.DataFrame,
    welch: pd.DataFrame,
    arb: pd.DataFrame,
    cross: pd.DataFrame,
) -> str:
    factorial = summary["factorial_effects"]
    anova_summary = summary["anova"]
    independent = summary["independent_welch"]
    cross_summary = summary["cross_implementation"]
    assert isinstance(factorial, dict)
    assert isinstance(anova_summary, dict)
    assert isinstance(independent, dict)
    assert isinstance(cross_summary, dict)

    lines = [
        "# 全因子、ANOVA 与独立复核分析",
        "",
        f"- 生成时间：{summary['generated_at']}",
        f"- 主分析来源：Python 共同日历（`{summary['inputs']['common_python']}`）",
        f"- 跨实现参照：Simio 共同日历（`{summary['inputs']['common_simio']}`）",
        f"- Python 独立：`{summary['inputs']['independent_python']}`",
        f"- Simio 独立：`{summary['inputs']['independent_simio']}`",
        "",
        "## 产出规模",
        "",
        "| 产物 | 行数 | 说明 |",
        "| --- | ---: | --- |",
        f"| `cell_means.csv` | {len(cell)} | 8 方案 × {factorial['metrics']} 指标 |",
        f"| `factorial_effects.csv` | {len(effects)} | 7 个正式对比 + grand mean 参考行 × 指标 |",
        f"| `anova.csv` | {len(anova)} | {anova_summary['metrics']} 指标 × 8 个来源 |",
        f"| `independent_welch.csv` | {len(welch)} | 独立日历 Welch（{independent['status']}） |",
        f"| `arb_control_effects.csv` | {len(arb)} | S1−ArbOffS1 与 S3−ArbOffS3 |",
        f"| `cross_implementation_effects.csv` | {len(cross)} | Python vs Simio 效应差 |",
        "",
        "## 全因子结论",
        "",
        "效应方向按 estimate 的符号汇总在 `summary.json` 的 `effect_directions`。",
        "显著交互（ANOVA p < 0.05）如下：",
        "",
    ]
    if anova_summary["significant_interactions"]:
        lines += ["| 指标 | 来源 | F | p | partial η² |", "| --- | --- | ---: | ---: | ---: |"]
        for row in anova_summary["significant_interactions"]:
            lines.append(
                f"| `{row['metric']}` | `{row['source']}` | {row['F']:.4g} | "
                f"{row['p']:.4g} | {row['partial_eta_sq']:.4g} |"
            )
    else:
        lines.append("无 ANOVA p < 0.05 的交互项。")
    lines += [
        "",
        "主效应显著项：",
        "",
    ]
    if anova_summary["significant_main_effects"]:
        lines += ["| 指标 | 来源 | F | p | partial η² |", "| --- | --- | ---: | ---: | ---: |"]
        for row in anova_summary["significant_main_effects"]:
            lines.append(
                f"| `{row['metric']}` | `{row['source']}` | {row['F']:.4g} | "
                f"{row['p']:.4g} | {row['partial_eta_sq']:.4g} |"
            )
    else:
        lines.append("无 ANOVA p < 0.05 的主效应。")

    lines += [
        "",
        "## 独立日历 Welch 复核",
        "",
    ]
    if independent["status"] == "complete":
        lines += [
            f"- family：{independent['family_size']} 个方案×指标",
            f"- 等价：{independent['equivalent_count']} / {independent['family_size']}",
            f"- 等价比例：{independent['equivalent_ratio']:.4f}",
            f"- BH-FDR 拒绝（q=0.05）：{independent['bh_reject_count']}",
            f"- 点估计落在 δ 内：{independent['point_within_delta_count']} / "
            f"{independent['family_size']}；其中 "
            f"{independent['non_equivalent_point_within_delta']} 个因 95% 区间过宽未判等价。",
            f"- 可解释判定：equivalent {independent['verdict_counts']['equivalent']}，"
            f"inconclusive {independent['verdict_counts']['inconclusive']}，"
            f"differs {independent['verdict_counts']['differs']}。",
            "- n=30 非配对检验对 1% δ 的功效限制；共同日历配对主门槛见 "
            f"`alignment/common/summary.json`；跨实现效应 "
            f"{cross_summary['equivalent_count']}/{cross_summary['rows']} 等价。",
            "",
            "按指标汇总的未等价情况（passed / total）：",
            "",
            "| 指标 | 等价方案数 | 说明 |",
            "| --- | ---: | --- |",
        ]
        metric_stats = welch.groupby("metric")["equivalent"].agg(["sum", "count"])
        failed = metric_stats[metric_stats["sum"] < metric_stats["count"]].sort_values(
            ["sum", "count"], ascending=[True, False]
        )
        for metric, row in failed.iterrows():
            lines.append(
                f"| `{metric}` | {int(row['sum'])} / {int(row['count'])} | 未全部等价 |"
            )
    else:
        lines.append(f"- 状态：跳过。原因：{independent['reason']}。")

    lines += [
        "",
        "## 跨实现效应等价",
        "",
        f"- 效应/指标组合：{cross_summary['rows']}",
        f"- 等价：{cross_summary['equivalent_count']} / {cross_summary['rows']}",
        (
            f"- 等价比例：{cross_summary['equivalent_ratio']:.4f}"
            if cross_summary["equivalent_ratio"] is not None
            else "- 等价比例：无"
        ),
        "",
        "## 关闭套利对照",
        "",
        "| 方案 | 对照 | 指标 | 配对差 | 95% CI |",
        "| --- | --- | --- | ---: | --- |",
    ]
    for row in arb.itertuples(index=False):
        lines.append(
            f"| {row.scenario} | {row.control_scenario} | `{row.metric}` | "
            f"{row.mean_diff:.6g} {row.unit} | "
            f"[{row.ci95_low:.6g}, {row.ci95_high:.6g}] |"
        )

    lines += [
        "",
        "## 已知限制",
        "",
        *[f"- {item}" for item in summary["limitations"]],
        "",
    ]
    return "\n".join(lines)
