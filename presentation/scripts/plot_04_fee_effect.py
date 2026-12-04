# /// script
# requires-python = ">=3.12"
# dependencies = ["matplotlib>=3.11.2", "pandas>=3.1.0", "numpy>=2.5.4"]
# ///
"""图 4：费率 0.3% → 0.5% 的同日历配对差与 95% CI。"""

from __future__ import annotations

import _plot_common as pc
import matplotlib.pyplot as plt
import numpy as np

METRICS = [
    ("MarketFeeB", "留池手续费 MarketFeeB（枚 B）", pc.BLUE),
    ("PassiveVsHoldPct", "PassiveVsHoldPct（百分点）", pc.ORANGE),
]


def main() -> None:
    pc.setup_style()
    args = pc.parse_args("费率效应：同日历配对差", "fig04_fee_effect.png")
    effects = pc.read_data(args.data_dir, "paired_effects.csv")
    frame = effects.loc[effects["factor"] == "fee"].copy()
    if args.scenarios:
        wanted = {item.strip() for item in args.scenarios.split(",") if item.strip()}
        frame = frame.loc[frame["pair_lo"].isin(wanted) & frame["pair_hi"].isin(wanted)]

    fig, axes = plt.subplots(1, 2, figsize=(11.8, 4.8))
    for axis, (metric, label, color) in zip(axes, METRICS, strict=False):
        subset = frame.loc[frame["metric"] == metric].copy()
        subset = subset.sort_values("pair_lo")
        y_positions = np.arange(len(subset))[::-1]
        draw_color = args.color or color
        for y, row in zip(y_positions, subset.itertuples(), strict=False):
            highlight = row.pair == "S1→S5"
            axis.errorbar(
                row.mean_diff,
                y,
                xerr=[[row.mean_diff - row.ci95_low], [row.ci95_high - row.mean_diff]],
                fmt="D" if highlight else "o",
                markersize=9 if highlight else 7,
                color=draw_color,
                ecolor=draw_color,
                elinewidth=2.4 if highlight else 1.8,
                capsize=4,
                alpha=1.0 if highlight else 0.82,
                zorder=3,
            )
            axis.text(
                row.ci95_high + (abs(row.ci95_high) * 0.015 + 1e-9),
                y,
                f"{row.mean_diff:+,.2f}",
                va="center",
                ha="left",
                fontsize=8.8,
                color=pc.INK if highlight else pc.INK_SECONDARY,
                fontweight="bold" if highlight else "normal",
            )
        mean_effect = float(subset["mean_diff"].mean())
        axis.axvline(mean_effect, color=pc.AXIS, linestyle="--", linewidth=1.1, zorder=1)
        axis.text(
            mean_effect,
            1.02,
            f"四组平均 {mean_effect:+,.2f}",
            transform=axis.get_xaxis_transform(),
            ha="center",
            va="bottom",
            fontsize=8.6,
            color=pc.MUTED,
        )
        pc.zero_line(axis, vertical=True)
        axis.set_yticks(y_positions)
        axis.set_yticklabels(subset["pair"])
        axis.set_xlabel(label)
        axis.set_title(metric, loc="left", fontsize=11.5)
        pc.style_axes(axis)

    fig.suptitle(
        args.title or "提高费率：手续费显著上升，入池相对持币的改善幅度有限",
        fontsize=14,
        fontweight="bold",
        x=0.01,
        ha="left",
    )
    fig.tight_layout(rect=(0, 0.03, 1, 0.94))
    pc.footer(
        fig,
        "同日历配对差（高费率 − 低费率），n=30，t(0.975,29) 区间；"
        "S1→S5 为主对比，另三组为稳健性。数据：paired_effects.csv。",
    )
    pc.save(fig, args.out)


if __name__ == "__main__":
    main()
