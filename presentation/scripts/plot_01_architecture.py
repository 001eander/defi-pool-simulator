# /// script
# requires-python = ">=3.12"
# dependencies = ["matplotlib>=3.11.2", "pandas>=3.1.0"]
# ///
"""图 1：双实现与规范架构示意；验收数字从 data 目录读取，缺失时用通用表述。"""

from __future__ import annotations

import json
from pathlib import Path

import _plot_common as pc
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch


def _acceptance_lines(data_dir: Path) -> tuple[str, str]:
    """从归档摘要读取验收数字；数据缺失时返回不写死数字的通用表述。"""
    alignment_path = data_dir / "alignment_summary.json"
    welch_path = data_dir / "independent_welch_summary.csv"
    if alignment_path.is_file() and welch_path.is_file():
        alignment = json.loads(alignment_path.read_text(encoding="utf-8"))
        welch = pc.read_data(data_dir, "independent_welch_summary.csv")
        overall = welch.loc[welch["scope"] == "overall"].iloc[0]
        gate = (
            "主门槛：共同日历配对 "
            f"{int(alignment['equivalent_count'])}/{int(alignment['family_size'])} 等价"
        )
        review = (
            "复核：独立 Welch "
            f"{int(overall['equivalent'])} 等价 / "
            f"{int(overall['inconclusive'])} 不确定 / "
            f"{int(overall['differs'])} 不同"
        )
        return gate, review
    return "主门槛：共同日历配对统计等价", "复核：独立日历非配对 Welch"


def _box(axis, x, y, w, h, title, body, color):
    patch = FancyBboxPatch(
        (x - w / 2, y - h / 2),
        w,
        h,
        boxstyle="round,pad=0.012,rounding_size=0.05",
        linewidth=2.0,
        edgecolor=color,
        facecolor=color,
        alpha=0.10,
        zorder=2,
    )
    axis.add_patch(patch)
    axis.text(
        x,
        y + h / 2 - 0.045,
        title,
        ha="center",
        va="top",
        fontsize=12.5,
        fontweight="bold",
        color=pc.INK,
        zorder=3,
    )
    axis.text(
        x,
        y + h / 2 - 0.095,
        body,
        ha="center",
        va="top",
        fontsize=9.4,
        color=pc.INK_SECONDARY,
        linespacing=1.45,
        zorder=3,
    )


def _arrow(axis, start, end, color):
    axis.add_patch(
        FancyArrowPatch(
            start,
            end,
            arrowstyle="-|>",
            mutation_scale=17,
            linewidth=1.8,
            color=color,
            shrinkA=4,
            shrinkB=4,
            zorder=1,
        )
    )


def main() -> None:
    pc.setup_style()
    args = pc.parse_args("双实现与规范架构示意", "fig01_architecture.png")

    gate, review = _acceptance_lines(Path(args.data_dir))
    fig, axis = plt.subplots(figsize=(11.2, 6.8))
    axis.set_xlim(0, 1)
    axis.set_ylim(0, 1)
    axis.axis("off")

    spec_color = pc.VIOLET if not args.color else args.color
    _box(
        axis,
        0.5,
        0.85,
        0.66,
        0.18,
        "实现中立的建模规范（唯一真相）",
        "docs/modeling-spec.md：实体 / 事件顺序 / 交易与套利公式\n"
        "67 项指标 / 2×2×2 方案网格 / 极端值 / 统计验收",
        spec_color,
    )
    _box(
        axis,
        0.20,
        0.55,
        0.34,
        0.27,
        "Python + salabim",
        "四个事件源组件按预生成日历推进\n"
        "交易 / LP 添加 / LP 移除 / 市场时钟\n"
        "67 项指标 + 169 条小时快照",
        pc.BLUE,
    )
    _box(
        axis,
        0.5,
        0.55,
        0.22,
        0.24,
        "输入日历",
        "共同日历 30 份（两套共用）\n独立日历各 30 份\n互不重叠",
        pc.AQUA,
    )
    _box(
        axis,
        0.80,
        0.55,
        0.34,
        0.27,
        "Simio 修订版",
        "DeFiPool_Revised_20261127.spfx\n"
        "10 个实验 × 30 份日历\n"
        "67 项响应宽表 + manifest",
        pc.ORANGE,
    )
    _box(
        axis,
        0.5,
        0.16,
        0.78,
        0.22,
        "统计等价验收",
        f"{gate}\n{review}\n极端值 X1–X10：Python 与 Simio 双侧通过",
        pc.GREEN,
    )

    _arrow(axis, (0.36, 0.76), (0.24, 0.69), spec_color)
    _arrow(axis, (0.64, 0.76), (0.76, 0.69), spec_color)
    _arrow(axis, (0.37, 0.55), (0.39, 0.55), pc.AQUA)
    _arrow(axis, (0.61, 0.55), (0.63, 0.55), pc.AQUA)
    _arrow(axis, (0.22, 0.41), (0.34, 0.28), pc.BLUE)
    _arrow(axis, (0.78, 0.41), (0.66, 0.28), pc.ORANGE)

    axis.text(
        0.5,
        0.985,
        "双实现 · 一份规范 · 统计等价",
        ha="center",
        va="top",
        fontsize=17,
        fontweight="bold",
        color=pc.INK,
    )
    pc.footer(
        fig,
        "来源：docs/modeling-spec.md §8 / §10；共同配对与独立 Welch "
        "见 simio/results/revised/alignment 与 analysis。",
    )
    pc.save(fig, args.out)


if __name__ == "__main__":
    main()
