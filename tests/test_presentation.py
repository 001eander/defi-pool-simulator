"""T11：presentation 交付包构建器与独立画图脚本。

这些测试只走公共 seam：``build_presentation_kit`` 与 ``presentation/scripts`` 下
带 PEP 723 元数据的独立脚本。断言产物存在、非空、表头可用；不验证像素内容。
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
PRESENTATION = REPO_ROOT / "presentation"
RESULTS = REPO_ROOT / "simio" / "results" / "revised"

EXPECTED_FIGURES = [
    "fig01_architecture.png",
    "fig02_price_paths.png",
    "fig03_passive_vs_hold.png",
    "fig04_fee_effect.png",
    "fig05_volatility_effect.png",
    "fig06_big_order.png",
    "fig07_interaction.png",
    "fig08_equivalence.png",
    "fig09_extreme_matrix.png",
    "fig10_accounting.png",
]

EXPECTED_TABLES = [
    "key_metrics.csv",
    "factorial_effects.csv",
    "anova_key.csv",
    "independent_welch_summary.csv",
    "extreme_checks.csv",
    "teacher_feedback_closure.csv",
]


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    from defi_pool_simulator.presentation import build_presentation_kit

    out_dir = tmp_path_factory.mktemp("presentation_kit")
    build_presentation_kit(RESULTS, out_dir, skip_animation=True)
    return out_dir


def test_builder_creates_figures_tables_readme_and_closure(built: Path) -> None:
    for name in EXPECTED_FIGURES:
        figure = built / "figures" / name
        assert figure.exists(), f"缺少图表 {name}"
        assert figure.stat().st_size > 5_000, f"图表 {name} 过小"

    for name in EXPECTED_TABLES:
        table = built / "tables" / name
        assert table.exists(), f"缺少表格 {name}"
        assert table.stat().st_size > 0, f"表格 {name} 为空"
        pd.read_csv(table)

    readme = built / "README.md"
    assert readme.exists() and readme.stat().st_size > 1_000
    closure = built / "teacher_feedback_closure.md"
    assert closure.exists() and closure.stat().st_size > 1_000


def test_builder_copies_minimal_plot_data(built: Path) -> None:
    data = built / "data"
    for name in [
        "scenario_summary.csv",
        "snapshots_representative.csv",
        "snapshots_mean.csv",
        "factorial_effects.csv",
        "anova.csv",
        "independent_welch.csv",
        "cell_means.csv",
        "paired_effects.csv",
        "big_order_conservation.csv",
        "accounting_decomposition.csv",
        "extreme_checks_python.csv",
        "extreme_checks_simio.csv",
        "alignment_summary.json",
    ]:
        path = data / name
        assert path.exists(), f"缺少画图数据 {name}"
        assert path.stat().st_size > 0


def test_key_metrics_cover_formal_scenarios_and_slide_metrics(built: Path) -> None:
    frame = pd.read_csv(built / "tables" / "key_metrics.csv")
    assert {f"S{index}" for index in range(1, 9)} <= set(frame["scenario"])
    for column in [
        "Arrivals",
        "Success",
        "VolumeA",
        "MarketFeeB",
        "ArbTrades",
        "PassiveVsHoldPct",
        "LPNetIncomeB",
        "TheoryIL",
    ]:
        assert column in frame.columns
    assert (frame["n"] == 30).all()


def test_independent_welch_summary_reports_verdicts_not_all_pass(built: Path) -> None:
    frame = pd.read_csv(built / "tables" / "independent_welch_summary.csv")
    overall = frame.loc[frame["scope"] == "overall"].iloc[0]
    assert int(overall["equivalent"]) == 82
    assert int(overall["inconclusive"]) == 398
    assert int(overall["differs"]) == 0
    assert int(overall["total"]) == 480


def test_teacher_feedback_closure_has_five_rows(built: Path) -> None:
    frame = pd.read_csv(built / "tables" / "teacher_feedback_closure.csv")
    assert len(frame) == 5
    for column in ["feedback", "revision", "key_metrics", "artifacts", "actual_result"]:
        assert column in frame.columns
    assert frame["actual_result"].str.len().min() > 10


@pytest.mark.parametrize(
    "script_name",
    ["plot_02_price_paths.py", "plot_03_passive_vs_hold.py"],
)
def test_plot_scripts_run_standalone(
    built: Path, tmp_path: Path, script_name: str
) -> None:
    data_dir = built / "data"
    output = tmp_path / script_name.replace(".py", ".png")
    script = PRESENTATION / "scripts" / script_name

    uv = shutil.which("uv")
    commands: list[list[str]] = []
    if uv:
        commands.append(
            [
                uv,
                "run",
                "--script",
                str(script),
                "--data-dir",
                str(data_dir),
                "--out",
                str(output),
            ]
        )
    # 网络或 uv 缓存不可用时，退回当前 venv 运行；脚本自身带 PEP 723 元数据。
    commands.append(
        [
            sys.executable,
            str(script),
            "--data-dir",
            str(data_dir),
            "--out",
            str(output),
        ]
    )

    last_error: subprocess.CalledProcessError | None = None
    for command in commands:
        try:
            completed = subprocess.run(
                command,
                check=True,
                capture_output=True,
                text=True,
                timeout=300,
            )
        except (FileNotFoundError, subprocess.CalledProcessError) as error:
            last_error = error if isinstance(error, subprocess.CalledProcessError) else None
            continue
        assert completed.returncode == 0
        break
    else:  # pragma: no cover - 失败时给出可诊断信息
        detail = last_error.stderr if last_error else "uv 与当前解释器均不可用"
        raise AssertionError(f"{script_name} 无法独立运行：{detail}")

    assert output.exists(), f"{script_name} 未生成 {output.name}"
    assert output.stat().st_size > 1_000
