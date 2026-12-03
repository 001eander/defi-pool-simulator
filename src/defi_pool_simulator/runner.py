"""实验运行器：方案 × 日历，输出逐次、快照、汇总与实验清单。"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .calendar import build_calendar
from .metrics import METRIC_COLUMNS, RunResult
from .model import run_once
from .parameters import (
    ALL_SCENARIOS,
    DEFAULT_PARAMETERS,
    FORMAL_SCENARIOS,
    SCENARIOS_BY_NAME,
    CalendarSet,
    Scenario,
    SimulationParameters,
    normalise_calendar_set,
    seeds_for,
)

CONTROL_COLUMNS: tuple[str, ...] = (
    "scenario",
    "seed",
    "input_id",
    "fee",
    "sigma",
    "mix_level",
    "arbitrage_enabled",
)

# 95% 双侧 t 分位数（df = 1..30），与修订说明的配对区间口径一致。
_T975 = {
    1: 12.706,
    2: 4.303,
    3: 3.182,
    4: 2.776,
    5: 2.571,
    6: 2.447,
    7: 2.365,
    8: 2.306,
    9: 2.262,
    10: 2.228,
    11: 2.201,
    12: 2.179,
    13: 2.160,
    14: 2.145,
    15: 2.131,
    16: 2.120,
    17: 2.110,
    18: 2.101,
    19: 2.093,
    20: 2.086,
    21: 2.080,
    22: 2.074,
    23: 2.069,
    24: 2.064,
    25: 2.060,
    26: 2.056,
    27: 2.052,
    28: 2.048,
    29: 2.045,
    30: 2.042,
}


def t_critical_95(degrees_of_freedom: int) -> float:
    """返回 95% 双侧 t 临界值；大样本用 Cornish–Fisher 近似。"""
    if degrees_of_freedom < 1:
        raise ValueError("自由度必须为正")
    if degrees_of_freedom in _T975:
        return _T975[degrees_of_freedom]
    z = 1.959963984540054
    nu = float(degrees_of_freedom)
    return (
        z
        + (z**3 + z) / (4.0 * nu)
        + (5.0 * z**5 + 16.0 * z**3 + 3.0 * z) / (96.0 * nu**2)
        + (3.0 * z**7 + 19.0 * z**5 + 17.0 * z**3 - 15.0 * z) / (384.0 * nu**3)
    )


@dataclass(frozen=True, eq=False)
class ExperimentResult:
    parameters: SimulationParameters
    calendar_set: CalendarSet
    seeds: tuple[int, ...]
    runs: tuple[RunResult, ...]
    runs_frame: pd.DataFrame = field(repr=False, compare=False)
    summary: pd.DataFrame = field(repr=False, compare=False)
    snapshots: pd.DataFrame = field(repr=False, compare=False)


def runs_frame(results: Sequence[RunResult]) -> pd.DataFrame:
    columns = [*CONTROL_COLUMNS, *METRIC_COLUMNS]
    return pd.DataFrame([result.row() for result in results], columns=columns)


def summary_frame(results: Sequence[RunResult]) -> pd.DataFrame:
    frame = runs_frame(results)
    rows: list[dict[str, float | int | str]] = []
    for scenario, group in frame.groupby("scenario", sort=False):
        count = len(group)
        degrees_of_freedom = count - 1
        for metric in METRIC_COLUMNS:
            values = group[metric].astype(float)
            mean = float(values.mean())
            std = float(values.std(ddof=1)) if count > 1 else 0.0
            rows.append(
                {
                    "scenario": str(scenario),
                    "metric": metric,
                    "n": count,
                    "mean": mean,
                    "std": std,
                    "ci95": (
                        t_critical_95(degrees_of_freedom) * std / math.sqrt(count)
                        if count > 1
                        else 0.0
                    ),
                    "min": float(values.min()),
                    "max": float(values.max()),
                }
            )
    return pd.DataFrame(rows)


def snapshots_frame(results: Sequence[RunResult]) -> pd.DataFrame:
    if not results:
        return pd.DataFrame()
    frames = [
        result.snapshots.assign(scenario=result.scenario.name, seed=result.seed)
        for result in results
    ]
    return pd.concat(frames, ignore_index=True)


def run_experiment(
    scenarios: Iterable[Scenario] = FORMAL_SCENARIOS,
    seeds: Iterable[int] | None = None,
    calendar_set: CalendarSet | str = CalendarSet.COMMON,
    params: SimulationParameters = DEFAULT_PARAMETERS,
) -> ExperimentResult:
    """运行方案 × 种子网格；同一日历在各方案之间共享。"""
    normalised = normalise_calendar_set(calendar_set)
    selected_scenarios = tuple(scenarios)
    selected_seeds = tuple(seeds) if seeds is not None else seeds_for(normalised)
    calendars = {
        seed: build_calendar(seed, normalised, params) for seed in selected_seeds
    }
    runs = tuple(
        run_once(scenario, calendars[seed], params)
        for scenario in selected_scenarios
        for seed in selected_seeds
    )
    return ExperimentResult(
        parameters=params,
        calendar_set=normalised,
        seeds=selected_seeds,
        runs=runs,
        runs_frame=runs_frame(runs),
        summary=summary_frame(runs),
        snapshots=snapshots_frame(runs),
    )


def write_outputs(experiment: ExperimentResult, output_dir: str | Path) -> None:
    """写出逐次 CSV、快照 CSV、方案汇总与实验清单 JSON。"""
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    runs_path = target / "Python逐次运行结果.csv"
    snapshots_path = target / "snapshots.csv"
    summary_path = target / "方案汇总.csv"
    manifest_path = target / "experiment.json"

    experiment.runs_frame.to_csv(runs_path, index=False, encoding="utf-8-sig")
    experiment.snapshots.to_csv(snapshots_path, index=False, encoding="utf-8-sig")
    experiment.summary.to_csv(summary_path, index=False, encoding="utf-8-sig")

    calendar_mode = (
        "common" if experiment.calendar_set is CalendarSet.COMMON else "independent"
    )
    manifest = {
        "spec_version": "1.0.0",
        "calendar_mode": calendar_mode,
        "calendar_set": experiment.calendar_set.value,
        "seeds": list(experiment.seeds),
        "run_ids": {
            str(seed): experiment.parameters.run_id(seed, experiment.calendar_set)
            for seed in experiment.seeds
        },
        "scenarios": [
            {
                "name": scenario.name,
                "fee": scenario.fee,
                "sigma": scenario.sigma,
                "mix_level": scenario.mix_level,
                "arbitrage_enabled": scenario.arbitrage_enabled,
            }
            for scenario in dict.fromkeys(
                result.scenario for result in experiment.runs
            )
        ],
        "duration_hours": experiment.parameters.duration_hours,
        "slippage_tolerance": experiment.parameters.slippage_tolerance,
        "arbitrage_fixed_cost_b": experiment.parameters.arbitrage_fixed_cost_b,
        "snapshot_rows": len(experiment.snapshots),
        "results_sha256": hashlib.sha256(runs_path.read_bytes()).hexdigest(),
        "rows": len(experiment.runs_frame),
        "seed_semantics": "calendar label",
        "seed_semantics_note": "种子是日历标签，不是引擎随机数种子；组件内部不抽样",
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def key_means(experiment: ExperimentResult) -> dict[str, float]:
    """命令行展示用的关键指标均值。"""
    wanted = (
        "Arrivals",
        "Success",
        "SlipReject",
        "VolumeA",
        "LPAdds",
        "LPRemoves",
        "Snapshots",
    )
    return {metric: float(experiment.runs_frame[metric].mean()) for metric in wanted}


def scenario_by_name(name: str) -> Scenario:
    try:
        return SCENARIOS_BY_NAME[name]
    except KeyError as error:
        raise ValueError(f"未知方案 {name}") from error


def parse_scenario_names(spec: str) -> tuple[Scenario, ...]:
    """把 ``all`` 或逗号分隔的方案名解析为方案对象。"""
    if spec.strip().lower() == "all":
        return ALL_SCENARIOS
    names = [name.strip() for name in spec.split(",") if name.strip()]
    if not names:
        raise ValueError("至少需要一个方案名")
    return tuple(scenario_by_name(name) for name in names)


def parse_seed_spec(
    spec: str,
    calendar_set: CalendarSet | str,
    params: SimulationParameters = DEFAULT_PARAMETERS,
) -> tuple[int, ...]:
    """解析 ``all``、种子标签或输入表 RunID 的逗号列表。"""
    normalised = normalise_calendar_set(calendar_set)
    available = seeds_for(normalised)
    if spec.strip().lower() == "all":
        return available

    run_id_to_seed = {params.run_id(seed, normalised): seed for seed in available}
    seed_text = {str(seed): seed for seed in available}
    selected: list[int] = []
    for token in (item.strip() for item in spec.split(",")):
        if not token:
            continue
        if token in seed_text:
            seed = seed_text[token]
        elif token.isdigit() and int(token) in run_id_to_seed:
            seed = run_id_to_seed[int(token)]
        else:
            raise ValueError(f"无法把 {token!r} 解析为 {normalised.value} 的种子或 RunID")
        if seed not in selected:
            selected.append(seed)
    if not selected:
        raise ValueError("至少需要一个种子")
    return tuple(selected)
