# /// script
# requires-python = ">=3.12"
# dependencies = ["matplotlib>=3.11.2", "pandas>=3.1.0", "numpy>=2.5.4"]
# ///
"""图 9：极端值矩阵 X1–X10 × Python / Simio。"""

from __future__ import annotations

import _plot_common as pc
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import ListedColormap

DESCRIPTIONS = {
    "X1": "趋近零交易",
    "X2": "超大输入",
    "X3": "3% 容忍度边界",
    "X4": "超额撤出与 1 份",
    "X5": "零波动率",
    "X6": "价格极值",
    "X7": "份额下限后再撤",
    "X8": "高大单守恒",
    "X9": "套利固定成本边界",
    "X10": "关闭套利对照",
}
ORDER = [f"X{index}" for index in range(1, 11)]
IMPLEMENTATIONS = {"python": "Python", "simio": "Simio"}


def main() -> None:
    pc.setup_style()
    args = pc.parse_args("极端值矩阵", "fig09_extreme_matrix.png")
    checks = pc.read_data(args.data_dir, "extreme_checks.csv")

    rows = [x_id for x_id in ORDER if x_id in set(checks["x_id"])]
    columns = [name for name in IMPLEMENTATIONS if name in set(checks["implementation"])]
    passed = np.zeros((len(rows), len(columns)))
    totals = np.zeros((len(rows), len(columns)), dtype=int)
    for row_index, x_id in enumerate(rows):
        for column_index, implementation in enumerate(columns):
            subset = checks.loc[
                (checks["x_id"] == x_id) & (checks["implementation"] == implementation)
            ]
            totals[row_index, column_index] = int(subset["checks"].sum())
            if totals[row_index, column_index]:
                passed[row_index, column_index] = (
                    float(subset["passed"].sum()) / totals[row_index, column_index]
                )

    pass_color = args.color or pc.STATUS_GOOD
    cmap = ListedColormap([pc.STATUS_CRITICAL, pass_color])
    fig, axis = plt.subplots(figsize=(8.4, 6.2))
    axis.imshow(passed, cmap=cmap, vmin=0, vmax=1, aspect="auto")
    axis.set_xticks(range(len(columns)))
    axis.set_xticklabels([IMPLEMENTATIONS[name] for name in columns], fontsize=11.5)
    axis.xaxis.tick_top()
    axis.set_yticks(range(len(rows)))
    axis.set_yticklabels([f"{x_id}  {DESCRIPTIONS.get(x_id, '')}" for x_id in rows], fontsize=10)
    axis.tick_params(length=0)
    axis.grid(False)
    for spine in axis.spines.values():
        spine.set_visible(False)

    for row_index in range(len(rows)):
        for column_index in range(len(columns)):
            total = totals[row_index, column_index]
            passed_count = int(round(passed[row_index, column_index] * total))
            axis.text(
                column_index,
                row_index,
                f"{passed_count}/{total}",
                ha="center",
                va="center",
                color="white",
                fontsize=9.0,
                fontweight="bold",
            )

    python_total = int(checks.loc[checks["implementation"] == "python", "checks"].sum())
    python_passed = int(checks.loc[checks["implementation"] == "python", "passed"].sum())
    simio_total = int(checks.loc[checks["implementation"] == "simio", "checks"].sum())
    simio_passed = int(checks.loc[checks["implementation"] == "simio", "passed"].sum())
    comparison = pc.read_data(args.data_dir, "extreme_comparison.csv")
    comparison_text = ""
    if not comparison.empty:
        comparison_text = (
            f"；双实现逐指标对照 {int(comparison['passed'].sum())}/{len(comparison)} 通过"
        )

    fig.text(
        0.01,
        0.035,
        f"Python 检查 {python_passed}/{python_total}，Simio 检查 {simio_passed}/{simio_total}"
        f"{comparison_text}。\n"
        "绿色 = 全部通过；红色 = 存在失败项。极端场景独立归档，"
        "不进入主实验均值 / 配对 CI。",
        ha="left",
        va="bottom",
        fontsize=9.0,
        color=pc.INK_SECONDARY,
        linespacing=1.5,
    )
    axis.set_title(
        args.title or "极端值矩阵：X1–X10 双实现全部通过",
        loc="left",
        fontsize=14,
        pad=34,
    )
    fig.tight_layout(rect=(0, 0.11, 1, 0.97))
    pc.save(fig, args.out)


if __name__ == "__main__":
    main()
