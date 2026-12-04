# /// script
# requires-python = ">=3.12"
# dependencies = ["matplotlib>=3.11.2", "pandas>=3.1.0", "numpy>=2.5.4"]
# ///
"""图 2：S1 / S3 外部价与池内价（168 小时，套利影响）。"""

from __future__ import annotations

import _plot_common as pc
import matplotlib.pyplot as plt


def main() -> None:
    pc.setup_style()
    args = pc.parse_args("S1/S3 外部价与池内价", "fig02_price_paths.png")
    snaps = pc.read_data(args.data_dir, "snapshots_representative.csv")
    scenarios = pc.select_scenarios(["S1", "S3"], args.scenarios, default=["S1", "S3"])

    fig, axes = plt.subplots(1, len(scenarios), figsize=(6.4 * len(scenarios), 4.6), squeeze=False)
    for axis, scenario in zip(axes[0], scenarios, strict=False):
        frame = snaps.loc[snaps["scenario"] == scenario].sort_values("time_h")
        external = frame["external_price"].to_numpy()
        pool = frame["pool_price"].to_numpy()
        time = frame["time_h"].to_numpy()
        gap = abs(external - pool)
        arb_trades = int(round(float(frame["arb_trades"].iloc[-1])))

        axis.plot(
            time,
            external,
            color=pc.INK_SECONDARY,
            linewidth=1.8,
            label="外部参照价",
        )
        axis.plot(
            time,
            pool,
            color=args.color or pc.BLUE,
            linewidth=2.0,
            label="池内价（y / x）",
        )
        axis.fill_between(
            time,
            external,
            pool,
            color=args.color or pc.BLUE,
            alpha=0.10,
            linewidth=0,
        )
        axis.set_title(
            pc.SCENARIO_LABELS.get(scenario, scenario),
            loc="left",
            fontsize=12,
        )
        axis.set_xlabel("小时")
        axis.set_ylabel("价格（B / A）")
        axis.set_xlim(0, 168)
        axis.legend(loc="upper left")
        axis.text(
            0.98,
            0.04,
            f"平均价差 {gap.mean():.4f} B/A\n期末套利累计 {arb_trades} 笔",
            transform=axis.transAxes,
            ha="right",
            va="bottom",
            fontsize=9.2,
            color=pc.INK_SECONDARY,
            bbox={
                "boxstyle": "round,pad=0.35",
                "facecolor": pc.SURFACE,
                "edgecolor": pc.GRID,
            },
        )
        pc.style_axes(axis)

    fig.suptitle(
        args.title or "套利把池内价拉回外部价：S1（2% 波动）与 S3（5% 波动）",
        fontsize=14,
        fontweight="bold",
        x=0.01,
        ha="left",
    )
    fig.tight_layout(rect=(0, 0.03, 1, 0.95))
    pc.footer(
        fig,
        "代表性单日历 seed 20261026；每小时外部价更新后至多执行一笔套利，"
        "利润严格 > 25 B 才成交。数据：snapshots_representative.csv。",
    )
    pc.save(fig, args.out)


if __name__ == "__main__":
    main()
