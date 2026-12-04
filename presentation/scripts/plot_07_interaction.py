# /// script
# requires-python = ">=3.12"
# dependencies = ["matplotlib>=3.11.2", "pandas>=3.1.0", "numpy>=2.5.4"]
# ///
"""图 7：费率 × 波动 2×2 交互（PassiveVsHoldPct）。"""

from __future__ import annotations

import _plot_common as pc
import matplotlib.pyplot as plt

CELLS = {
    # (fee, sigma): scenario
    (0.003, 0.02): "S1",
    (0.003, 0.05): "S3",
    (0.005, 0.02): "S5",
    (0.005, 0.05): "S7",
}
FEE_TICKS = [0.003, 0.005]
FEE_LABELS = ["费率 0.3%", "费率 0.5%"]
SIGMA_SERIES = [(0.02, "波动 2%", pc.BLUE), (0.05, "波动 5%", pc.ORANGE)]


def main() -> None:
    pc.setup_style()
    args = pc.parse_args("费率 × 波动交互", "fig07_interaction.png")
    cell = pc.read_data(args.data_dir, "cell_means.csv")
    cell = cell.loc[(cell["metric"] == "PassiveVsHoldPct")].set_index("scenario")
    effects = pc.read_data(args.data_dir, "factorial_effects.csv")
    interaction = effects.loc[
        (effects["metric"] == "PassiveVsHoldPct") & (effects["effect"] == "fee:sigma")
    ].iloc[0]

    fig, axis = plt.subplots(figsize=(8.6, 5.4))
    x = list(range(len(FEE_TICKS)))
    for sigma, label, color in SIGMA_SERIES:
        means = [cell.loc[CELLS[(fee, sigma)], "mean"] for fee in FEE_TICKS]
        lows = [cell.loc[CELLS[(fee, sigma)], "ci95_low"] for fee in FEE_TICKS]
        highs = [cell.loc[CELLS[(fee, sigma)], "ci95_high"] for fee in FEE_TICKS]
        draw_color = args.color or color
        axis.errorbar(
            x,
            means,
            yerr=[
                [mean - low for mean, low in zip(means, lows, strict=False)],
                [high - mean for mean, high in zip(means, highs, strict=False)],
            ],
            fmt="o-",
            markersize=8,
            linewidth=2.0,
            capsize=4,
            color=draw_color,
            ecolor=draw_color,
            label=label,
            zorder=3,
        )
        for xpos, fee, mean in zip(x, FEE_TICKS, means, strict=False):
            scenario = CELLS[(fee, sigma)]
            label_x = xpos - 0.06 if xpos == 0 else xpos + 0.06
            axis.text(
                label_x,
                mean,
                f"{scenario}: {mean:+.2f}",
                va="center",
                ha="right" if xpos == 0 else "left",
                fontsize=9.0,
                color=pc.INK_SECONDARY,
            )

    pc.zero_line(axis)
    axis.set_xticks(x)
    axis.set_xticklabels(FEE_LABELS)
    axis.set_xlim(-0.55, 1.45)
    axis.set_ylabel("PassiveVsHoldPct（百分点）")
    axis.set_title(
        args.title or "费率 × 波动交互：高波动主导，费率只带来有限改善",
        loc="left",
    )
    axis.legend(loc="lower left")
    pc.style_axes(axis)

    ci_low = float(interaction["ci95_low"])
    ci_high = float(interaction["ci95_high"])
    anova = pc.read_data(args.data_dir, "anova.csv")
    anova_row = anova.loc[
        (anova["metric"] == "PassiveVsHoldPct") & (anova["source"] == "fee:sigma")
    ].iloc[0]
    verdict = "配对区间 CI 不含 0" if not (ci_low <= 0 <= ci_high) else "配对区间 CI 含 0"
    fig.text(
        0.01,
        0.015,
        f"2×2 单元格为 mix=0 的 S1/S3/S5/S7；同日历配对交互项 fee×sigma = "
        f"{float(interaction['estimate']):+.3f} pp，95% CI "
        f"[{ci_low:+.3f}, {ci_high:+.3f}]（{verdict}）；\n"
        f"经典 ANOVA 未利用配对（p={float(anova_row['p']):.3f}），幅度远小于波动主效应。"
        "数据：cell_means / factorial_effects / anova。",
        ha="left",
        va="bottom",
        fontsize=8.3,
        color=pc.MUTED,
        linespacing=1.35,
    )
    fig.tight_layout(rect=(0, 0.09, 1, 1))
    pc.save(fig, args.out)


if __name__ == "__main__":
    main()
