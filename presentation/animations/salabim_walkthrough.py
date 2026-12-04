# /// script
# requires-python = ">=3.12"
# dependencies = [
#   "defi-pool-simulator",
#   "salabim>=26.0.8",
#   "pandas>=3.1.0",
#   "numpy>=2.5.4",
# ]
#
# [tool.uv.sources]
# defi-pool-simulator = { path = "../../" }
# ///
"""salabim 过程动画演示脚本。

用共同日历的一个代表性种子跑 S3（5% 波动、套利开启），并打开 salabim 的
可视化窗口。``animate`` 只影响显示，不改变事件顺序、随机流或任何数值结果。

用法::

    uv run --script presentation/animations/salabim_walkthrough.py
    uv run --script presentation/animations/salabim_walkthrough.py --no-animate
    uv run --script presentation/animations/salabim_walkthrough.py --scenario S1 --seed 20261026

讲解要点：

1. 四个事件源组件（交易 / LP 添加 / LP 移除 / 市场时钟）都从预生成日历读取事件，
   组件内部不抽样。
2. 同一时刻固定顺序：市场更新（含套利）> LP 添加 / 移除 > 普通交易。
3. 所有处理时长为 0，不形成等待队列；池状态与指标由普通 Python 对象维护。
4. 市场时钟每小时更新外部价、执行至多一笔套利（利润严格 > 25 B），并记录快照。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from defi_pool_simulator.calendar import build_calendar  # noqa: E402
from defi_pool_simulator.model import run_once  # noqa: E402
from defi_pool_simulator.parameters import (  # noqa: E402
    SCENARIOS_BY_NAME,
    CalendarSet,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="salabim DeFi 池过程动画")
    parser.add_argument("--scenario", default="S3", help="方案名，默认 S3")
    parser.add_argument("--seed", type=int, default=20261026, help="共同日历种子标签")
    parser.add_argument(
        "--no-animate",
        action="store_true",
        help="关闭可视化窗口，仅跑一次并打印结果（用于无 GUI 环境）",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        scenario = SCENARIOS_BY_NAME[args.scenario]
    except KeyError as error:
        choices = ", ".join(sorted(SCENARIOS_BY_NAME))
        raise SystemExit(f"未知方案 {args.scenario}；可用：{choices}") from error

    calendar = build_calendar(args.seed, CalendarSet.COMMON)
    print(
        f"日历种子 {calendar.seed}（RunID {calendar.run_id}）："
        f"{len(calendar.events)} 个事件，"
        f"低/高波动价格路径各 {len(calendar.low_prices)} 个时点。"
    )
    print("打开 salabim 动画窗口（关闭窗口或等待运行结束即退出）……")
    result = run_once(scenario, calendar, animate=not args.no_animate)
    metrics = result.metrics
    print("运行完成：")
    print(f"  方案 {scenario.name}：费率 {scenario.fee:.3%}，波动 {scenario.sigma:.1%}")
    print(f"  Snapshots：{metrics['Snapshots']:.0f}（应为 169）")
    print(f"  普通订单 Arrivals / Success：{metrics['Arrivals']:.0f} / {metrics['Success']:.0f}")
    print(f"  套利 ArbTrades：{metrics['ArbTrades']:.0f}")
    print(f"  期末储备 A / B：{metrics['ReserveA']:,.0f} / {metrics['ReserveB']:,.0f}")
    print(f"  PassiveVsHoldPct：{metrics['PassiveVsHoldPct']:+.2f} 百分点")
    print(f"  LPNetIncomeB：{metrics['LPNetIncomeB']:,.0f} B")
    print(f"  AccountingErrorB：{metrics['AccountingErrorB']:.2e} B")


if __name__ == "__main__":
    main()
