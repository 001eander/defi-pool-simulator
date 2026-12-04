"""画图脚本共享样式、配色、CLI 与数据读取工具。

本文件不是独立入口；``plot_*.py`` 通过同目录导入使用它。每个入口脚本仍然
各自带 PEP 723 inline metadata，可用 ``uv run --script`` 单独执行。
"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib import font_manager

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_SECONDARY = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"

# 已用 dataviz validate_palette.js 验证的固定顺序分类色（浅色背景）。
PALETTE = [
    "#2a78d6",  # 1 蓝
    "#eb6834",  # 2 橙
    "#1baf7a",  # 3 青
    "#eda100",  # 4 黄
    "#e87ba4",  # 5 品红
    "#008300",  # 6 绿
    "#6250d6",  # 7 紫
    "#e34948",  # 8 红
]
BLUE, ORANGE, AQUA, YELLOW, MAGENTA, GREEN, VIOLET, RED = PALETTE
STATUS_GOOD = "#0ca30c"
STATUS_CRITICAL = "#d03b3b"

FONT_CANDIDATES = [
    Path("C:/Windows/Fonts/msyh.ttc"),
    Path("C:/Windows/Fonts/simhei.ttf"),
]

SCENARIO_ORDER = [
    "S1",
    "S2",
    "S3",
    "S4",
    "S5",
    "S6",
    "S7",
    "S8",
    "ArbOffS1",
    "ArbOffS3",
]

SCENARIO_LABELS = {
    "S1": "S1 费率 0.3%・波动 2%・基准大单",
    "S2": "S2 费率 0.3%・波动 2%・高清大单",
    "S3": "S3 费率 0.3%・波动 5%・基准大单",
    "S4": "S4 费率 0.3%・波动 5%・高清大单",
    "S5": "S5 费率 0.5%・波动 2%・基准大单",
    "S6": "S6 费率 0.5%・波动 2%・高清大单",
    "S7": "S7 费率 0.5%・波动 5%・基准大单",
    "S8": "S8 费率 0.5%・波动 5%・高清大单",
    "ArbOffS1": "ArbOffS1 关闭套利・0.3%・2%",
    "ArbOffS3": "ArbOffS3 关闭套利・0.3%・5%",
}

SCENARIO_SHORT = {
    "S1": "S1",
    "S2": "S2",
    "S3": "S3",
    "S4": "S4",
    "S5": "S5",
    "S6": "S6",
    "S7": "S7",
    "S8": "S8",
    "ArbOffS1": "S1 无套利",
    "ArbOffS3": "S3 无套利",
}


def setup_style() -> None:
    """注册 Windows 中文字体并设置统一画布样式。"""
    for path in FONT_CANDIDATES:
        if not path.exists():
            continue
        try:
            font_manager.fontManager.addfont(str(path))
        except Exception:  # pragma: no cover - 字体文件异常时继续回退
            continue
    plt.rcParams.update(
        {
            "font.sans-serif": [
                "Microsoft YaHei",
                "SimHei",
                "DejaVu Sans",
            ],
            "font.family": "sans-serif",
            "axes.unicode_minus": False,
            "figure.facecolor": SURFACE,
            "axes.facecolor": SURFACE,
            "savefig.facecolor": SURFACE,
            "axes.edgecolor": AXIS,
            "axes.labelcolor": INK_SECONDARY,
            "text.color": INK,
            "xtick.color": MUTED,
            "ytick.color": MUTED,
            "grid.color": GRID,
            "grid.linewidth": 0.8,
            "axes.grid": True,
            "axes.axisbelow": True,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.titleweight": "bold",
            "axes.titlesize": 13,
            "axes.labelsize": 10.5,
            "xtick.labelsize": 9.5,
            "ytick.labelsize": 9.5,
            "legend.frameon": False,
            "legend.fontsize": 9.5,
            "lines.linewidth": 2.0,
            "lines.markersize": 6.5,
        }
    )


def presentation_root() -> Path:
    return Path(__file__).resolve().parents[1]


def parse_args(description: str, default_name: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=presentation_root() / "data",
        help="presentation/data 目录（不重新跑仿真）",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=presentation_root() / "figures" / default_name,
        help="输出 PNG 路径",
    )
    parser.add_argument(
        "--scenarios",
        default=None,
        help="逗号分隔的方案子集，例如 S1,S3,S5,S7；默认按图内置",
    )
    parser.add_argument(
        "--color",
        default=None,
        help="覆盖主系列颜色（十六进制，如 #2a78d6）",
    )
    parser.add_argument("--title", default=None, help="覆盖默认标题")
    return parser.parse_args()


def read_data(data_dir: str | Path, name: str) -> pd.DataFrame:
    return pd.read_csv(Path(data_dir) / name, encoding="utf-8-sig")


def select_scenarios(
    scenarios: list[str], requested: str | None, *, default: list[str] | None = None
) -> list[str]:
    if requested is None:
        return default if default is not None else scenarios
    wanted = [item.strip() for item in requested.split(",") if item.strip()]
    unknown = [item for item in wanted if item not in scenarios]
    if unknown:
        raise SystemExit(f"未知方案：{', '.join(unknown)}；可用：{', '.join(scenarios)}")
    return wanted


def scenario_color(scenario: str, override: str | None = None) -> str:
    if override:
        return override
    if scenario in {"S1", "S2", "S3", "S4", "ArbOffS1"}:
        return BLUE
    return ORANGE


def style_axes(axis) -> None:
    axis.grid(True, axis="y", linestyle="-", linewidth=0.8, color=GRID)
    axis.set_axisbelow(True)


def zero_line(axis, *, vertical: bool = False) -> None:
    if vertical:
        axis.axvline(0, color=AXIS, linewidth=1.2, zorder=1)
    else:
        axis.axhline(0, color=AXIS, linewidth=1.2, zorder=1)


def footer(fig, text: str) -> None:
    fig.text(
        0.01,
        0.005,
        text,
        ha="left",
        va="bottom",
        fontsize=8.2,
        color=MUTED,
    )


def save(fig, out: str | Path) -> Path:
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=200, bbox_inches="tight", facecolor=SURFACE)
    plt.close(fig)
    print(path)
    return path
