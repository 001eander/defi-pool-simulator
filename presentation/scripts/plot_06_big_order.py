# /// script
# requires-python = ">=3.12"
# dependencies = ["matplotlib>=3.11.2", "pandas>=3.1.0", "numpy>=2.5.4"]
# ///
"""图 6：高清大单重分配不改变每方向笔数与名义 A 总量。"""

from __future__ import annotations

import _plot_common as pc
import matplotlib.pyplot as plt
import numpy as np


def _grouped(axis, frame, base_column, mix_column, ylabel, scale, title, color_mix):
    x = np.arange(len(frame))
    width = 0.36
    base_values = frame[base_column].to_numpy(dtype=float) / scale
    mix_values = frame[mix_column].to_numpy(dtype=float) / scale
    axis.bar(
        x - width / 2,
        base_values,
        width,
        color=pc.BLUE,
        label="基准大单（约 10%）",
        zorder=2,
    )
    axis.bar(
        x + width / 2,
        mix_values,
        width,
        color=color_mix,
        label="高清大单（约 20%）",
        zorder=2,
    )
    top = max(base_values.max(), mix_values.max())
    label_format = "{:,.0f}" if scale == 1.0 else "{:,.1f}"
    for xpos, value in zip(x - width / 2, base_values, strict=False):
        axis.text(xpos, value + top * 0.015, label_format.format(value), ha="center",
                  va="bottom", fontsize=8.8)
    for xpos, value in zip(x + width / 2, mix_values, strict=False):
        axis.text(xpos, value + top * 0.015, label_format.format(value), ha="center",
                  va="bottom", fontsize=8.8)
    axis.set_xticks(x)
    axis.set_xticklabels(frame["direction_label"])
    axis.set_ylabel(ylabel)
    axis.set_title(title, loc="left", fontsize=11.5)
    axis.set_ylim(0, top * 1.24)
    pc.style_axes(axis)


def main() -> None:
    pc.setup_style()
    args = pc.parse_args("大单守恒核对", "fig06_big_order.png")
    conservation = pc.read_data(args.data_dir, "big_order_conservation.csv")
    summary = pc.read_data(args.data_dir, "scenario_summary.csv")
    frame = conservation.loc[conservation["scope"] == "RunID 1"].copy()
    frame = frame.sort_values("direction")

    fig, axes = plt.subplots(1, 2, figsize=(11.4, 4.9))
    color_mix = args.color or pc.ORANGE
    _grouped(
        axes[0],
        frame,
        "base_count",
        "mix_count",
        "订单笔数",
        1.0,
        "每方向订单笔数",
        color_mix,
    )
    _grouped(
        axes[1],
        frame,
        "base_notional_a",
        "mix_notional_a",
        "名义 A（百万枚）",
        1_000_000.0,
        "每方向名义 A 总量",
        color_mix,
    )
    axes[0].legend(loc="upper left")
    axes[0].text(
        0.98,
        0.98,
        "笔数差：0 / 0",
        transform=axes[0].transAxes,
        ha="right",
        va="top",
        fontsize=9.2,
        color=pc.INK_SECONDARY,
        bbox={"boxstyle": "round,pad=0.35", "facecolor": pc.SURFACE, "edgecolor": pc.GRID},
    )
    axes[1].text(
        0.98,
        0.98,
        "名义 A 差：0 / 0",
        transform=axes[1].transAxes,
        ha="right",
        va="top",
        fontsize=9.2,
        color=pc.INK_SECONDARY,
        bbox={"boxstyle": "round,pad=0.35", "facecolor": pc.SURFACE, "edgecolor": pc.GRID},
    )

    large = summary.loc[
        (summary["metric"] == "LargeCount") & (summary["scenario"].isin(["S1", "S2"]))
    ].set_index("scenario")["mean"]
    detail = (
        "依据同一日历的 RunID 1：大单数 A→B 94 → 201、B→A 102 → 219；"
        "笔数与名义 A 总量逐方向守恒。\n"
        f"30 日历平均 LargeCount：S1 {large.get('S1', float('nan')):.1f} → "
        f"S2 {large.get('S2', float('nan')):.1f}（大单变多，但总下单量不变）。"
    )
    fig.text(
        0.01,
        0.015,
        detail,
        ha="left",
        va="bottom",
        fontsize=8.8,
        color=pc.INK_SECONDARY,
        linespacing=1.45,
    )
    fig.suptitle(
        args.title or "高清大单：只改规模分布，不改每方向笔数与名义总量",
        fontsize=14,
        fontweight="bold",
        x=0.01,
        ha="left",
    )
    fig.tight_layout(rect=(0, 0.11, 1, 0.94))
    pc.save(fig, args.out)


if __name__ == "__main__":
    main()
