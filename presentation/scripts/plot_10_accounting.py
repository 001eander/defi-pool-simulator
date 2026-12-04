# /// script
# requires-python = ">=3.12"
# dependencies = ["matplotlib>=3.11.2", "pandas>=3.1.0", "numpy>=2.5.4"]
# ///
"""图 10：LP 净收益会计分解（价格重估 + 成交净变动 + 留池手续费）。"""

from __future__ import annotations

import _plot_common as pc
import matplotlib.pyplot as plt
import numpy as np

COMPONENTS = [
    ("PriceRevaluationB", "价格重估", pc.BLUE),
    ("SwapNonFeeValueB", "成交净变动（剔除手续费）", pc.ORANGE),
    ("MarketFeeB", "留池手续费", pc.AQUA),
]


def main() -> None:
    pc.setup_style()
    args = pc.parse_args("LP 净收益会计分解", "fig10_accounting.png")
    frame = pc.read_data(args.data_dir, "accounting_decomposition.csv")
    defaults = [f"S{index}" for index in range(1, 9)]
    scenarios = pc.select_scenarios(defaults, args.scenarios, default=defaults)
    frame = frame.set_index("scenario").loc[scenarios].reset_index()

    fig, axis = plt.subplots(figsize=(11.0, 5.6))
    x = np.arange(len(frame))
    positive_bottom = np.zeros(len(frame))
    negative_bottom = np.zeros(len(frame))
    for column, label, color in COMPONENTS:
        values = frame[column].to_numpy(dtype=float)
        draw_color = args.color or color
        positive = np.maximum(values, 0.0)
        negative = np.minimum(values, 0.0)
        axis.bar(
            x,
            positive,
            bottom=positive_bottom,
            color=draw_color,
            label=label,
            width=0.62,
            zorder=2,
        )
        axis.bar(
            x,
            negative,
            bottom=negative_bottom,
            color=draw_color,
            width=0.62,
            zorder=2,
        )
        positive_bottom += positive
        negative_bottom += negative

    total = frame["LPNetIncomeB"].to_numpy(dtype=float)
    axis.plot(
        x,
        total,
        linestyle="none",
        marker="D",
        markersize=8,
        color=pc.INK,
        label="LPNetIncomeB（合计）",
        zorder=4,
    )
    for xpos, value in zip(x, total, strict=False):
        axis.text(
            xpos,
            value + (8_000 if value >= 0 else -8_000),
            f"{value / 1000:,.1f}k",
            ha="center",
            va="bottom" if value >= 0 else "top",
            fontsize=8.6,
            color=pc.INK,
        )

    pc.zero_line(axis)
    axis.set_xticks(x)
    axis.set_xticklabels(frame["scenario"])
    axis.set_ylabel("枚 B")
    axis.set_title(
        args.title or "LP 净收益 = 价格重估 + 成交净变动 + 留池手续费",
        loc="left",
    )
    axis.legend(loc="upper left", ncol=2)
    pc.style_axes(axis)

    residual = frame["AccountingErrorB"].abs().max()
    fig.text(
        0.01,
        0.015,
        f"恒等式 LPNetIncomeB = PriceRevaluationB + SwapNonFeeValueB + MarketFeeB；"
        f"期末核账残差 |AccountingErrorB| 最大 {residual:.2e} B（阈值 1e-6）。"
        "数据：accounting_decomposition.csv。",
        ha="left",
        va="bottom",
        fontsize=8.7,
        color=pc.MUTED,
    )
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    pc.save(fig, args.out)


if __name__ == "__main__":
    main()
