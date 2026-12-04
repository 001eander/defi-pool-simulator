# /// script
# requires-python = ">=3.12"
# dependencies = ["matplotlib>=3.11.2", "pandas>=3.1.0", "numpy>=2.5.4"]
# ///
"""图 8：等价检验——共同日历配对主门槛与独立 Welch 复核。"""

from __future__ import annotations

import json
from pathlib import Path

import _plot_common as pc
import matplotlib.pyplot as plt


def main() -> None:
    pc.setup_style()
    args = pc.parse_args("等价检验", "fig08_equivalence.png")
    data_dir = Path(args.data_dir)
    alignment = json.loads((data_dir / "alignment_summary.json").read_text(encoding="utf-8"))
    welch = pc.read_data(args.data_dir, "independent_welch_summary.csv")
    overall = welch.loc[welch["scope"] == "overall"].iloc[0]

    fig, (main_axis, welch_axis) = plt.subplots(
        1,
        2,
        figsize=(12.0, 5.2),
        gridspec_kw={"width_ratios": [1.0, 1.55]},
    )

    equivalent = int(alignment["equivalent_count"])
    family = int(alignment["family_size"])
    not_equivalent = family - equivalent
    main_axis.barh([0], [equivalent], color=args.color or pc.BLUE, height=0.46, zorder=2)
    if not_equivalent:
        main_axis.barh(
            [0], [not_equivalent], left=[equivalent], color=pc.RED, height=0.46, zorder=2
        )
    main_axis.text(
        equivalent / 2,
        0,
        f"{equivalent} / {family}\n等价",
        ha="center",
        va="center",
        color="white",
        fontsize=15,
        fontweight="bold",
        zorder=3,
    )
    main_axis.set_yticks([0])
    main_axis.set_yticklabels(["共同日历\n配对 TOST"])
    main_axis.set_xlim(0, family)
    main_axis.set_xlabel("方案 × 指标组合数")
    main_axis.set_title(
        f"主门槛：{equivalent}/{family} 等价", loc="left", fontsize=12
    )
    main_axis.grid(True, axis="x", color=pc.GRID, linewidth=0.8)
    main_axis.set_axisbelow(True)
    main_axis.text(
        0.5,
        -0.34,
        f"8 个正式方案 × 60 项指标 = {family}\nBH-FDR q=0.05 拒绝 {alignment['bh_reject_count']}；"
        "Bonferroni 关键指标 0 失败",
        transform=main_axis.transAxes,
        ha="center",
        va="top",
        fontsize=9.0,
        color=pc.INK_SECONDARY,
    )

    verdicts = [
        ("等价", int(overall["equivalent"]), pc.BLUE),
        ("不确定", int(overall["inconclusive"]), pc.MUTED),
        ("判为不同", int(overall["differs"]), pc.RED),
    ]
    y_positions = list(range(len(verdicts)))[::-1]
    for y, (label, value, color) in zip(y_positions, verdicts, strict=False):
        welch_axis.barh([y], [value], color=color, height=0.5, zorder=2)
        welch_axis.text(
            value + 6,
            y,
            f"{value}  ({value / family:.1%})",
            va="center",
            ha="left",
            fontsize=10.5,
            color=pc.INK,
            fontweight="bold" if label == "判为不同" else "normal",
        )
    welch_axis.set_yticks(y_positions)
    welch_axis.set_yticklabels([label for label, _, _ in verdicts])
    welch_axis.set_xlim(0, family * 1.12)
    welch_axis.set_xlabel(f"方案 × 指标组合数（共 {family}）")
    welch_axis.set_title("复核：独立日历非配对 Welch（n=30）", loc="left", fontsize=12)
    welch_axis.grid(True, axis="x", color=pc.GRID, linewidth=0.8)
    welch_axis.set_axisbelow(True)
    welch_axis.text(
        0.0,
        -0.30,
        f"{int(overall['differs'])} 项判为不同 → 无系统性差异证据；点估计落在 δ 内 "
        f"{int(overall['point_within_delta'])} / {family}；\n"
        "其余因 95% 区间过宽未判等价 → 这是 n=30 非配对检验对 1% δ 的功效限制。",
        transform=welch_axis.transAxes,
        ha="left",
        va="top",
        fontsize=9.0,
        color=pc.INK_SECONDARY,
        linespacing=1.5,
    )

    fig.suptitle(
        args.title or "统计等价：共同配对主门槛与独立复核",
        fontsize=14,
        fontweight="bold",
        x=0.01,
        ha="left",
    )
    fig.tight_layout(rect=(0, 0.12, 1, 0.94))
    pc.footer(
        fig,
        "独立 Welch 只作复核，不替代共同日历配对主门槛；"
        f"未等价不等于实现不一致，须结合 {equivalent}/{family} 主门槛与跨实现效应解读。",
    )
    pc.save(fig, args.out)


if __name__ == "__main__":
    main()
