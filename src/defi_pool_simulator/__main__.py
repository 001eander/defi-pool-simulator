"""命令行入口：``python -m defi_pool_simulator run ...``。"""

from __future__ import annotations

import argparse
import sys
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

    validate = subparsers.add_parser(
        "validate", help="共同输入统计等价：校验 manifest/schema 并生成对齐报告"
    )
    validate.add_argument("--python", type=Path, required=True, help="Python 逐次结果 CSV")
    validate.add_argument("--simio", type=Path, required=True, help="Simio 逐次结果 CSV")
    validate.add_argument("--manifest", type=Path, required=True, help="Simio manifest JSON")
    validate.add_argument(
        "--calendar-dir", type=Path, required=True, help="共同日历目录（四个 CSV）"
    )
    validate.add_argument(
        "--output-dir",
        type=Path,
        default=Path("simio/results/revised/alignment/common"),
        help="对齐报告输出目录",
    )
    validate.add_argument(
        "--scenarios",
        default=None,
        help="逗号分隔的正式方案子集；默认 S1–S8",
    )

    extreme = subparsers.add_parser(
        "extreme", help="运行 X1–X10 极端值场景并写出运行表与检查表"
    )
    extreme.add_argument(
        "--output-dir",
        type=Path,
        default=Path("simio/results/revised/extreme/python"),
        help="极端值 Python 结果输出目录",
    )

    sensitivity = subparsers.add_parser(
        "sensitivity", help="参数灵敏度与套利关闭对照效应"
    )
    sensitivity.add_argument(
        "--output-dir",
        type=Path,
        default=Path("simio/results/revised/extreme/sensitivity"),
        help="灵敏度表输出目录",
    )
    sensitivity.add_argument(
        "--python", type=Path, default=None, help="Python 共同日历逐次结果 CSV"
    )
    sensitivity.add_argument(
        "--simio", type=Path, default=None, help="Simio 共同日历逐次结果 CSV"
    )

    analyze = subparsers.add_parser(
        "analyze",
        help="全因子效应、ANOVA、独立 Welch 与跨实现效应分析",
    )
    analyze.add_argument(
        "--common-python", type=Path, required=True, help="Python 共同日历逐次结果 CSV"
    )
    analyze.add_argument(
        "--common-simio", type=Path, required=True, help="Simio 共同日历逐次结果 CSV"
    )
    analyze.add_argument(
        "--independent-python",
        type=Path,
        default=None,
        help="Python 独立日历逐次结果 CSV（可选；缺失则跳过 Welch）",
    )
    analyze.add_argument(
        "--independent-simio",
        type=Path,
        default=None,
        help="Simio 独立日历逐次结果 CSV（可选；缺失则跳过 Welch）",
    )
    analyze.add_argument(
        "--common-calendar-dir",
        type=Path,
        default=None,
        help="共同日历目录（默认 simio/run_pack/common）",
    )
    analyze.add_argument(
        "--independent-calendar-dir",
        type=Path,
        default=None,
        help="独立日历目录（默认 simio/run_pack/independent）",
    )
    analyze.add_argument(
        "--output-dir",
        type=Path,
        default=Path("simio/results/revised/analysis"),
        help="分析产物输出目录",
    )

    presentation = subparsers.add_parser(
        "presentation",
        help="构建 presentation 交付包：数据、表、图、动画、README、闭环表",
    )
    presentation.add_argument(
        "--results-dir",
        type=Path,
        default=Path("simio/results/revised"),
        help="归档结果根目录（默认 simio/results/revised）",
    )
    presentation.add_argument(
        "--out-dir",
        type=Path,
        default=Path("presentation"),
        help="交付包输出目录",
    )
    presentation.add_argument(
        "--skip-animation",
        action="store_true",
        help="跳过 GIF 与动画素材，便于快速测试",
    )
    presentation.add_argument(
        "--skip-figures",
        action="store_true",
        help="只生成数据、表与文档，不运行画图脚本",
    )
    return parser


def _parse_validate_scenarios(text: str | None) -> list[str] | None:
    if text is None:
        return None
    names = [name.strip() for name in text.split(",") if name.strip()]
    return names or None


def main(argv: Sequence[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "analyze":
        from . import contract
        from .factorial import analyze_all

        try:
            result = analyze_all(
                args.common_python,
                args.common_simio,
                args.independent_python,
                args.independent_simio,
                args.output_dir,
                common_calendar_dir=args.common_calendar_dir,
                independent_calendar_dir=args.independent_calendar_dir,
            )
        except (contract.ContractError, ValueError, FileNotFoundError) as error:
            print(f"分析失败：{error}", file=sys.stderr)
            raise SystemExit(1) from error

        independent = result.summary["independent_welch"]
        assert isinstance(independent, dict)
        cross = result.summary["cross_implementation"]
        assert isinstance(cross, dict)
        print(f"单元格均值行数：{len(result.cell_means)}")
        print(f"全因子效应行数：{len(result.factorial_effects)}")
        print(f"ANOVA 指标数：{result.anova['metric'].nunique()}")
        print(
            "独立 Welch："
            f"{independent['status']}，"
            f"等价 {independent['equivalent_count']}/{independent['family_size']}"
        )
        print(
            "跨实现效应："
            f"等价 {cross['equivalent_count']}/{cross['rows']}"
        )
        print(f"分析目录：{args.output_dir}")
        return

    if args.command == "validate":
        from .validation import compare_common

        report = compare_common(
            args.python,
            args.simio,
            args.manifest,
            args.calendar_dir,
            args.output_dir,
            scenarios=_parse_validate_scenarios(args.scenarios),
        )
        print(f"正式方案：{', '.join(report.formal_scenarios)}")
        print(f"控制方案（仅不变量）：{', '.join(report.control_scenarios) or '无'}")
        print(f"等价通过：{report.equivalent_count}/{report.family_size}")
        print(f"BH-FDR 拒绝：{len(report.bh_reject_rows)}")
        print(f"Bonferroni 失败：{len(report.bonferroni_failed)}")
        print(
            "不变量："
            f"Python {'通过' if report.python_invariants.passed else '失败'}，"
            f"Simio {'通过' if report.simio_invariants.passed else '失败'}"
        )
        print(f"总体：{'通过' if report.passed else '失败'}")
        print(f"报告目录：{args.output_dir}")
        if not report.passed:
            raise SystemExit(1)
        return

    if args.command == "extreme":
        from .extreme import run_extreme_python

        result = run_extreme_python(args.output_dir)
        failed = result.checks_frame.loc[~result.checks_frame["passed"]]
        print(f"极端值子场景：{len(result.runs_frame)}")
        print(f"检查项：{len(result.checks_frame)}，失败：{len(failed)}")
        print(f"结果目录：{args.output_dir}")
        if not failed.empty:
            print(failed.to_string(index=False))
            raise SystemExit(1)
        return

    if args.command == "sensitivity":
        from .sensitivity import run_sensitivity

        result = run_sensitivity(
            args.output_dir, python_csv=args.python, simio_csv=args.simio
        )
        print(f"OFAT 效应行数：{len(result.sensitivity)}")
        print(f"套利关闭对照行数：{len(result.arb_control_effects)}")
        print(f"结果目录：{args.output_dir}")
        return

    if args.command == "presentation":
        from .presentation import build_presentation_kit

        build_presentation_kit(
            args.results_dir,
            args.out_dir,
            skip_animation=args.skip_animation,
            skip_figures=args.skip_figures,
        )
        print(f"交付包目录：{args.out_dir}")
        return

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
