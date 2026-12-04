# /// script
# requires-python = ">=3.12"
# dependencies = ["matplotlib>=3.11.2", "pandas>=3.1.0", "numpy>=2.5.4"]
# ///
"""图 5：波动率 2% → 5% 的同日历配对差（PassiveVsHoldPct / TheoryIL）。"""

from __future__ import annotations

import _plot_common as pc
import matplotlib.pyplot as plt
import numpy as np

METRICS = [
    ("PassiveVsHoldPct", "PassiveVsHoldPct 变化（百分点）", 1.0, pc.BLUE),
    ("TheoryIL", "TheoryIL 变化（百分点）", 100.0, pc.ORANGE),
]


def main() -> None:
    pc.setup_style()
    args = pc.parse_args("波动效应：同日历配对差", "fig05_volatility_effect.png")
    effects = pc.read_data(args.data_dir, "paired_effects.csv")
    frame = effects.loc[effects["factor"] == "volatility"].copy()
    if args.scenarios:
        wanted = {item.strip() for item in args.scenarios.split(",") if item.strip()}
        frame = frame.loc[frame["pair_lo"].isin(wanted) & frame["pair_hi"].isin(wanted)]

    fig, axes = plt.subplots(1, 2, figsize=(11.8, 4.8))
    for axis, (metric, label, scale, color) in zip(axes, METRICS, strict=False):
        subset = frame.loc[frame["metric"] == metric].copy().sort_values("pair_lo")
        y_positions = np.arange(len(subset))[::-1]
        draw_color = args.color or color
        means = subset["mean_diff"] * scale
        lows = subset["ci95_low"] * scale
        highs = subset["ci95_high"] * scale
        for y, pair, mean, low, high in zip(
            y_positions, subset["pair"], means, lows, highs, strict=False
        ):
            highlight = pair == "S1→S3"
            axis.errorbar(
                mean,
                y,
                xerr=[[mean - low], [high - mean]],
                fmt="D" if highlight else "o",
                markersize=9 if highlight else 7,
                color=draw_color,
                ecolor=draw_color,
                elinewidth=2.4 if highlight else 1.8,
                capsize=4,
                alpha=1.0 if highlight else 0.82,
                zorder=3,
            )
            span = abs(high - low) if high != low else abs(high) * 0.02 + 1e-9
            axis.text(
                high + span * 0.06,
                y,
                f"{mean:+,.2f}",
                va="center",
                ha="left",
                fontsize=8.8,
                color=pc.INK if highlight else pc.INK_SECONDARY,
                fontweight="bold" if highlight else "normal",
            )
        pc.zero_line(axis, vertical=True)
        axis.set_yticks(y_positions)
        axis.set_yticklabels(subset["pair"])
        axis.set_xlabel(label)
        axis.set_title(metric if metric != "TheoryIL" else "TheoryIL ×100", loc="left", fontsize=11.5)
        pc.style_axes(axis)

    fig.suptitle(
        args.title or "波动率从 2% 升到 5%：同日历下入池相对持币明显恶化",
        fontsize=14,
        fontweight="bold",
        x=0.01,
        ha="left",
    )
    fig.tight_layout(rect=(0, 0.03, 1, 0.94))
    pc.footer(
        fig,
        "同日历配对差（高波动 − 低波动），n=30；TheoryIL 原为比率，乘 100 显示为百分点。"
        "数据：paired_effects.csv。",
    )
    pc.save(fig, args.out)


if __name__ == "__main__":
    main()
