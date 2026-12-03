"""命令行入口：``python -m defi_pool_simulator run ...``。"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from .parameters import DEFAULT_PARAMETERS, CalendarSet
from .runner import (
    key_means,
    parse_scenario_names,
    parse_seed_spec,
    run_experiment,
    write_outputs,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="DeFi 流动性池离散事件仿真")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run = subparsers.add_parser("run", help="按方案 × 日历运行实验并写出结果")
    run.add_argument(
        "--calendar",
        choices=[item.value for item in CalendarSet],
        default=CalendarSet.COMMON.value,
        help="日历集合：共同 / Python 独立 / Simio 独立",
    )
    run.add_argument(
        "--scenarios",
        default="S1",
        help="逗号分隔的方案名或 all，例如 S1、S1,S2 或 all",
    )
    run.add_argument(
        "--seeds",
        default="all",
        help="逗号分隔的种子标签或 RunID；all 表示整个日历集合",
    )
    run.add_argument(
        "--output-dir",
        type=Path,
        default=Path("results"),
        help="结果输出目录",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command != "run":  # pragma: no cover - argparse 已限制
        parser.error(f"未知命令 {args.command}")

    calendar_set = CalendarSet(args.calendar)
    params = DEFAULT_PARAMETERS
    scenarios = parse_scenario_names(args.scenarios)
    seeds = parse_seed_spec(args.seeds, calendar_set, params)
    experiment = run_experiment(
        scenarios=scenarios,
        seeds=seeds,
        calendar_set=calendar_set,
        params=params,
    )
    write_outputs(experiment, args.output_dir)

    print(f"日历集合：{calendar_set.value}")
    print(f"方案：{', '.join(scenario.name for scenario in scenarios)}")
    print(f"种子数：{len(seeds)}")
    for name, value in key_means(experiment).items():
        print(f"{name}: {value:.4f}")
    print(f"结果目录：{args.output_dir}")


if __name__ == "__main__":
    main()
