# /// script
# requires-python = ">=3.12"
# dependencies = ["matplotlib>=3.11.2", "pandas>=3.1.0", "numpy>=2.5.4"]
# ///
"""图 3：固定 1 份份额的入池 vs 持币（点估计与 95% CI）。"""

from __future__ import annotations

import _plot_common as pc
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D

FEE_BY_SCENARIO = {
    "S1": "费率 0.3%",
    "S2": "费率 0.3%",
    "S3": "费率 0.3%",
    "S4": "费率 0.3%",
    "S5": "费率 0.5%",
    "S6": "费率 0.5%",
    "S7": "费率 0.5%",
    "S8": "费率 0.5%",
    "ArbOffS1": "费率 0.3%・无套利",
    "ArbOffS3": "费率 0.3%・无套利",
}


def main() -> None:
    pc.setup_style()
    args = pc.parse_args("PassiveVsHoldPct 点估计与 95% CI", "fig03_passive_vs_hold.png")
    cell = pc.read_data(args.data_dir, "cell_means.csv")
    frame = cell.loc[cell["metric"] == "PassiveVsHoldPct"].copy()
    available = [name for name in pc.SCENARIO_ORDER if name in set(frame["scenario"])]
    scenarios = pc.select_scenarios(available, args.scenarios, default=[f"S{i}" for i in range(1, 9)])
    frame = frame.set_index("scenario").loc[scenarios].reset_index()

    fig, axis = plt.subplots(figsize=(10.6, 5.6))
    y_positions = np.arange(len(frame))[::-1]

    for y, row in zip(y_positions, frame.itertuples(), strict=False):
        color = args.color or pc.scenario_color(row.scenario)
        axis.errorbar(
            row.mean,
            y,
            xerr=[[row.mean - row.ci95_low], [row.ci95_high - row.mean]],
            fmt="o",
            markersize=8,
            color=color,
            ecolor=color,
            elinewidth=2.0,
            capsize=4,
            zorder=3,
        )
        axis.text(
            row.ci95_high + 0.10,
            y,
            f"{row.mean:+.2f} pp",
            va="center",
            ha="left",
            fontsize=9.3,
            color=pc.INK_SECONDARY,
        )

    pc.zero_line(axis, vertical=True)
    axis.set_yticks(y_positions)
    axis.set_yticklabels([pc.SCENARIO_LABELS.get(name, name) for name in frame["scenario"]])
    axis.set_xlabel("PassiveVsHoldPct（百分点；负值 = 入池期末价值低于持币）")
    axis.set_title(
        args.title or "固定 1 份份额：入池 vs 持币（期末，95% CI）",
        loc="left",
    )
    axis.set_xlim(
        min(-0.6, float(frame["ci95_low"].min()) - 0.6),
        float(frame["ci95_high"].max()) + 1.7,
    )
    pc.style_axes(axis)

    handles = [
        Line2D([0], [0], marker="o", color="none", markerfacecolor=pc.BLUE,
               markersize=8, label="费率 0.3%"),
        Line2D([0], [0], marker="o", color="none", markerfacecolor=pc.ORANGE,
               markersize=8, label="费率 0.5%"),
    ]
    if not args.color:
        axis.legend(handles=handles, loc="lower right")

    fig.tight_layout()
    pc.footer(
        fig,
        "Python 共同日历 n=30 的单元格均值与 t(0.975, 29) 区间；"
        "高波动方案（S3/S4/S7/S8）入池明显少于持币。",
    )
    pc.save(fig, args.out)


if __name__ == "__main__":
    main()
