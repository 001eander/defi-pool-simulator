"""X1–X10 极端值场景：共享定义、Python 检查与 Simio 运行包。

极端值是机制与边界验证，不属于统计等价 family：

- 类别型/守恒型结果精确断言（``Success``、``Shares``、``ArbTrades`` 等）；
- 连续型结果用解析不变量或等价区间断言（例如 ``TheoryIL``、储备比例）；
- 每个子场景在 Simio 运行包中占一个 ``RunID``，边界结果独立归档，
  不进入主实验的均值与置信区间。

``X3`` 与 ``X9`` 的边界值在构造场景时用解析式或二分法求出；``X1`` 的
``1e-9`` 与 ``X3`` 的小数订单要求 Simio 输入表的 ``Amount`` 支持实数。
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, cast

import pandas as pd

from .amm import Direction, LiquidityPool, impermanent_loss_pct
from .calendar import (
    EVENT_PRIORITY,
    MARKET_COLUMNS,
    TABLE_COLUMNS,
    TRADE_COLUMNS,
    EventKind,
    InputEvent,
    SeedInputs,
    build_calendar,
)
from .contract import EXPECTED_RESULT_COLUMNS, SPEC_VERSION
from .metrics import RunResult
from .model import run_once
from .parameters import (
    DEFAULT_PARAMETERS,
    CalendarSet,
    Scenario,
    SimulationParameters,
)

#: 极端值场景日历标签块的起始值；RunID 1–16 对应 90000001–90000016。
#: 与导出脚本 ``--seed-base 90000000 --seed-from-calendar-run`` 的
#: ``seed = seed_base + CalendarRun`` 约定一致；Python 与 Simio 两侧 seed 相同。
EXTREME_SEED_BASE = 90_000_000
#: 滑点与套利利润边界使用 1e-9 的等价 epsilon（与规范一致）。
EPSILON = 1e-9
#: 外部价格下限（规范 X6）。
PRICE_FLOOR = 1e-9
#: 套利固定成本 25 B。
ARB_FIXED_COST_B = 25.0
#: 普通订单统一 3% 滑点容忍度。
CUSTOMER_TOLERANCE = 0.03
#: X6 连续断言的保守下界（spec §7）。解析值：p=1e12、初始价 2.0 时约
#: 0.99999717；p=1e-9 时约 0.9999553。0.9999 可被两套实现共同满足。
THEORY_IL_MIN = 0.9999

DEFAULT_EXTREME_PACK_DIR = (
    Path(__file__).resolve().parents[2] / "simio" / "run_pack" / "extreme"
)

_TABLE_ATTRS: dict[str, str] = {
    "TradeInputs": "trade_table",
    "AddInputs": "add_table",
    "RemoveInputs": "remove_table",
    "MarketInputs": "market_table",
}

_CHECK_COLUMNS: tuple[str, ...] = (
    "scenario",
    "check",
    "expected",
    "actual",
    "passed",
    "kind",
)


@dataclass(frozen=True)
class ExtremeControls:
    """一个极端值子场景的 Simio 控制值。

    ``sigma`` 只用于 Python 侧选择低/高波动价格路径，不是 Simio 控制；
    Simio 侧由 ``HighVolatility`` 选择 ``Price`` 或 ``HighVolPrice`` 列。
    """

    fee_rate: float
    high_volatility: int
    high_large_mix: int
    enable_arbitrage: int
    arb_fixed_cost_b: float = ARB_FIXED_COST_B
    customer_tolerance: float = CUSTOMER_TOLERANCE
    sigma: float = DEFAULT_PARAMETERS.base_price_sigma

    def simio_controls(self) -> dict[str, float | int]:
        """返回 ``scenarios.json`` 与 Simio 实验使用的控制字段。"""
        return {
            "FeeRate": float(self.fee_rate),
            "HighVolatility": int(self.high_volatility),
            "HighLargeMix": int(self.high_large_mix),
            "EnableArbitrage": int(self.enable_arbitrage),
            "ArbFixedCostB": float(self.arb_fixed_cost_b),
            "CustomerTolerance": float(self.customer_tolerance),
        }


@dataclass(frozen=True)
class ExtremeEvent:
    """一条极端值输入事件（交易 / LP 添加 / LP 移除）。"""

    time: float
    kind: EventKind
    amount_a: float = 0.0
    direction: int = 0
    trade_class: int = 0
    mix_class: int = 0
    mix_amount_a: float = 0.0


@dataclass(frozen=True)
class ExpectedAssertion:
    """``scenarios.json`` 中的预期断言摘要。"""

    check: str
    kind: str
    expected: str


@dataclass(frozen=True)
class ExtremeScenario:
    """一个极端值子场景；一个子场景对应运行包中的一个 ``RunID``。"""

    name: str
    x_id: str
    run_id: int
    description: str
    controls: ExtremeControls
    events: tuple[ExtremeEvent, ...] = ()
    price_path: tuple[float, ...] | None = None
    source_seed: int | None = None
    expected: tuple[ExpectedAssertion, ...] = ()
    metadata: Mapping[str, float] = field(default_factory=dict, compare=False)

    @property
    def calendar_run(self) -> int:
        return self.run_id

    def python_scenario(self) -> Scenario:
        return Scenario(
            name=self.name,
            fee=self.controls.fee_rate,
            sigma=self.controls.sigma,
            mix_level=self.controls.high_large_mix,
            arbitrage_enabled=bool(self.controls.enable_arbitrage),
        )


@dataclass(frozen=True)
class CheckRow:
    """一条极端值检查结果。"""

    scenario: str
    check: str
    expected: str
    actual: str
    passed: bool
    kind: str


@dataclass(frozen=True)
class ExtremeRun:
    """Python 侧极端值运行结果。"""

    runs_frame: pd.DataFrame = field(repr=False)
    checks_frame: pd.DataFrame = field(repr=False)
    results: Mapping[str, RunResult] = field(repr=False)
    calendars: Mapping[str, SeedInputs] = field(repr=False)
    runs_path: Path
    checks_path: Path


@dataclass(frozen=True)
class ExtremePack:
    """共享 Simio 极端值运行包。"""

    output_dir: Path
    row_counts: dict[str, int]
    scenarios: tuple[ExtremeScenario, ...]
    sha256: dict[str, str]


# ---------------------------------------------------------------------------
# 场景构造
# ---------------------------------------------------------------------------


def flat_price_path(
    price: float = DEFAULT_PARAMETERS.initial_external_price,
    duration_hours: int = DEFAULT_PARAMETERS.duration_hours,
) -> tuple[float, ...]:
    """返回长度为 ``duration_hours + 1`` 的平坦价格路径。"""
    return (float(price),) * (int(duration_hours) + 1)


def _jump_price_path(
    target: float,
    duration_hours: int = DEFAULT_PARAMETERS.duration_hours,
    initial: float = DEFAULT_PARAMETERS.initial_external_price,
) -> tuple[float, ...]:
    """t=0 保持初始价，之后跳到 ``target`` 并保持。"""
    return (float(initial),) + (float(target),) * int(duration_hours)


def _slippage_amount(x: float, target_slippage: float, fee: float) -> float:
    """求 A→B 订单规模，使含费滑点等于 ``target_slippage``。"""
    if not 0.0 < target_slippage < 1.0:
        raise ValueError("目标滑点必须在 (0, 1) 内")
    if not 0.0 <= fee < 1.0:
        raise ValueError("费率必须在 [0, 1) 内")
    if target_slippage <= fee:
        raise ValueError("目标滑点必须大于费率")
    return x * (target_slippage - fee) / ((1.0 - target_slippage) * (1.0 - fee))


def solve_arbitrage_price(
    target_profit_b: float,
    fee_rate: float,
    params: SimulationParameters = DEFAULT_PARAMETERS,
    upper: float = 1_000.0,
) -> float:
    """二分求解 B→A 套利利润等于 ``target_profit_b`` 的外部价格。"""
    if target_profit_b <= 0.0:
        raise ValueError("目标套利利润必须为正")

    def profit_at(price: float) -> float:
        quote = LiquidityPool(
            params.initial_reserve_a,
            params.initial_reserve_b,
            params.initial_shares,
            fee_rate,
        ).arbitrage_quote(price)
        return 0.0 if quote is None else quote.profit_b

    low = params.initial_external_price
    high = upper
    while profit_at(high) < target_profit_b:
        high *= 2.0
    for _ in range(200):
        middle = (low + high) / 2.0
        if profit_at(middle) < target_profit_b:
            low = middle
        else:
            high = middle
    return (low + high) / 2.0


def _expected(check: str, kind: str, expected: str) -> ExpectedAssertion:
    return ExpectedAssertion(check=check, kind=kind, expected=expected)


def _custom_controls(
    fee: float,
    *,
    arb: int = 0,
    mix: int = 0,
    high_volatility: int = 0,
    sigma: float = DEFAULT_PARAMETERS.base_price_sigma,
) -> ExtremeControls:
    return ExtremeControls(
        fee_rate=fee,
        high_volatility=high_volatility,
        high_large_mix=mix,
        enable_arbitrage=arb,
        sigma=sigma,
    )


def build_extreme_scenarios(
    params: SimulationParameters = DEFAULT_PARAMETERS,
) -> tuple[ExtremeScenario, ...]:
    """构造 X1–X10 的全部子场景（按稳定顺序分配 RunID 1..N）。"""
    scenarios: list[ExtremeScenario] = []

    def add(scenario: ExtremeScenario) -> None:
        scenarios.append(scenario)

    x0 = params.initial_reserve_a
    shares0 = params.initial_shares

    add(
        ExtremeScenario(
            name="X1",
            x_id="X1",
            run_id=1,
            description="趋近零交易：费率 0，A→B 输入 1e-9 A。",
            controls=_custom_controls(0.0),
            events=(
                ExtremeEvent(
                    time=0.5,
                    kind=EventKind.TRADE,
                    amount_a=1e-9,
                    direction=1,
                    trade_class=1,
                    mix_class=1,
                    mix_amount_a=1e-9,
                ),
            ),
            price_path=flat_price_path(
                params.initial_external_price, params.duration_hours
            ),
            expected=(
                _expected("success", "categorical", "Success = 1"),
                _expected("slip_reject", "categorical", "SlipReject = 0"),
                _expected("stock_reject", "categorical", "StockReject = 0"),
                _expected("slippage_near_zero", "interval", "|SmallAvgSlip| <= 1e-12"),
                _expected("xy_product", "interval", "|x*y - x0*y0| / (x0*y0) <= 1e-12"),
            ),
            metadata={"amount_a": 1e-9},
        )
    )

    add(
        ExtremeScenario(
            name="X2",
            x_id="X2",
            run_id=2,
            description="超大输入：A→B 输入 5,000,000 A，大于初始 x。",
            controls=_custom_controls(0.003),
            events=(
                ExtremeEvent(
                    time=0.5,
                    kind=EventKind.TRADE,
                    amount_a=5_000_000.0,
                    direction=1,
                    trade_class=3,
                    mix_class=3,
                    mix_amount_a=5_000_000.0,
                ),
            ),
            price_path=flat_price_path(params.initial_external_price, params.duration_hours),
            expected=(
                _expected("success", "categorical", "Success = 0"),
                _expected("slip_reject", "categorical", "SlipReject = 1"),
                _expected("reserve_unchanged", "invariant", "储备保持不变"),
                _expected("slippage_above_tolerance", "interval", "LargeAvgSlip > 0.03"),
                _expected("quote_output_below_reserve", "interval", "报价输出 < 原 y"),
            ),
            metadata={"amount_a": 5_000_000.0},
        )
    )

    slippage_low = CUSTOMER_TOLERANCE - EPSILON
    amount_fill = _slippage_amount(x0, slippage_low, 0.0)
    reserve_after_fill = x0 + amount_fill
    slippage_high = CUSTOMER_TOLERANCE + EPSILON
    amount_reject = _slippage_amount(reserve_after_fill, slippage_high, 0.0)
    add(
        ExtremeScenario(
            name="X3",
            x_id="X3",
            run_id=3,
            description=(
                "3% 容忍度边界：费率 0，两笔 A→B 订单的滑点分别为 "
                "0.03-1e-9（成交）与 0.03+1e-9（拒绝）。"
            ),
            controls=_custom_controls(0.0),
            events=(
                ExtremeEvent(
                    time=0.5,
                    kind=EventKind.TRADE,
                    amount_a=amount_fill,
                    direction=1,
                    trade_class=1,
                    mix_class=1,
                    mix_amount_a=amount_fill,
                ),
                ExtremeEvent(
                    time=1.5,
                    kind=EventKind.TRADE,
                    amount_a=amount_reject,
                    direction=1,
                    trade_class=2,
                    mix_class=2,
                    mix_amount_a=amount_reject,
                ),
            ),
            price_path=flat_price_path(params.initial_external_price, params.duration_hours),
            expected=(
                _expected("success", "categorical", "Success = 1"),
                _expected("slip_reject", "categorical", "SlipReject = 1"),
                _expected("small_slippage_below_tolerance", "interval", "SmallAvgSlip <= 0.03"),
                _expected("medium_slippage_above_tolerance", "interval", "MediumAvgSlip > 0.03"),
                _expected(
                    "reserve_matches_out_formula",
                    "interval",
                    "成交后储备与 out 公式相对误差 <= 1e-9",
                ),
            ),
            metadata={
                "amount_fill": amount_fill,
                "amount_reject": amount_reject,
                "reserve_after_fill": reserve_after_fill,
                "fee": 0.0,
            },
        )
    )

    add(
        ExtremeScenario(
            name="X4",
            x_id="X4",
            run_id=4,
            description="超额撤出：远大于 x 的移除请求后保留 1 份，随后一笔普通订单。",
            controls=_custom_controls(0.003),
            events=(
                ExtremeEvent(time=1.5, kind=EventKind.REMOVE, amount_a=2_000_000.0),
                ExtremeEvent(
                    time=2.5,
                    kind=EventKind.TRADE,
                    amount_a=100.0,
                    direction=1,
                    trade_class=1,
                    mix_class=1,
                    mix_amount_a=100.0,
                ),
            ),
            price_path=flat_price_path(params.initial_external_price, params.duration_hours),
            expected=(
                _expected("shares_at_floor", "categorical", "Shares == 1"),
                _expected("lp_removes_one", "categorical", "LPRemoves = 1"),
                _expected("lp_shortfall_positive", "invariant", "LPShortfall > 0"),
                _expected(
                    "post_removal_reserves_proportional",
                    "interval",
                    "移除后 x = x0/s0、y = y0/s0，容差 1e-9",
                ),
                _expected("post_removal_shares_one", "categorical", "移除后 Shares == 1"),
                _expected("reserves_positive", "invariant", "x > 0 且 y > 0（不出现 x=y=0）"),
                _expected("reserve_errors", "interval", "|ReserveErrorA/B| <= 1e-6"),
            ),
            metadata={"requested_a": 2_000_000.0, "snapshot_time": 2.0},
        )
    )

    add(
        ExtremeScenario(
            name="X5",
            x_id="X5",
            run_id=5,
            description="零波动率：平坦价格路径，套利开启。",
            controls=_custom_controls(0.003, arb=1, sigma=0.0),
            events=(
                ExtremeEvent(
                    time=0.5,
                    kind=EventKind.TRADE,
                    amount_a=100.0,
                    direction=1,
                    trade_class=1,
                    mix_class=1,
                    mix_amount_a=100.0,
                ),
            ),
            price_path=flat_price_path(params.initial_external_price, params.duration_hours),
            expected=(
                _expected("external_price_flat", "categorical", "ExternalPrice = 2.0"),
                _expected("arb_trades_zero", "categorical", "ArbTrades = 0"),
                _expected("loss_zero", "interval", "LossB = TheoryIL = 0"),
                _expected("snapshots_flat", "invariant", "169 条快照 external_price 恒为 2.0"),
            ),
        )
    )

    add(
        ExtremeScenario(
            name="X6a",
            x_id="X6",
            run_id=6,
            description="价格趋近下限：原始输入 1e-12 被钳制到 1e-9。",
            controls=_custom_controls(0.003),
            price_path=_jump_price_path(PRICE_FLOOR, params.duration_hours),
            expected=(
                _expected("external_price_floor", "invariant", "ExternalPrice >= 1e-9"),
                _expected("external_price_expected", "categorical", "ExternalPrice = 1e-9"),
                _expected(
                    "theory_il_analytic",
                    "interval",
                    "TheoryIL 与解析值相对误差 <= 1e-12",
                ),
                _expected("theory_il_high", "interval", f"{THEORY_IL_MIN} <= TheoryIL < 1"),
                _expected("ideal_pool_finite", "invariant", "IdealPoolB 有限且非负"),
                _expected("passive_share_finite", "invariant", "PassiveShareB 有限且非负"),
                _expected("reserves_positive", "invariant", "x > 0 且 y > 0"),
            ),
            metadata={"price": PRICE_FLOOR, "raw_input": 1e-12},
        )
    )

    add(
        ExtremeScenario(
            name="X6b",
            x_id="X6",
            run_id=7,
            description="价格极大值：外部价格 1e12。",
            controls=_custom_controls(0.003),
            price_path=_jump_price_path(1e12, params.duration_hours),
            expected=(
                _expected("external_price_floor", "invariant", "ExternalPrice >= 1e-9"),
                _expected("external_price_expected", "categorical", "ExternalPrice = 1e12"),
                _expected(
                    "theory_il_analytic",
                    "interval",
                    "TheoryIL 与解析值相对误差 <= 1e-12",
                ),
                _expected("theory_il_high", "interval", f"{THEORY_IL_MIN} <= TheoryIL < 1"),
                _expected("ideal_pool_finite", "invariant", "IdealPoolB 有限且非负"),
                _expected("passive_share_finite", "invariant", "PassiveShareB 有限且非负"),
                _expected("reserves_positive", "invariant", "x > 0 且 y > 0"),
            ),
            metadata={"price": 1e12},
        )
    )

    add(
        ExtremeScenario(
            name="X7",
            x_id="X7",
            run_id=8,
            description="份额下限后的再次撤出：第一次撤到 1 份，第二次被跳过。",
            controls=_custom_controls(0.003),
            events=(
                ExtremeEvent(time=1.5, kind=EventKind.REMOVE, amount_a=2_000_000.0),
                ExtremeEvent(time=2.5, kind=EventKind.REMOVE, amount_a=1_000_000.0),
            ),
            price_path=flat_price_path(params.initial_external_price, params.duration_hours),
            expected=(
                _expected("shares_at_floor", "categorical", "Shares == 1"),
                _expected("lp_removes_one", "categorical", "LPRemoves = 1"),
                _expected("lp_skipped_one", "categorical", "LPSkipped = 1"),
                _expected(
                    "second_removal_no_reserve_change",
                    "invariant",
                    "第二次移除前后储备不变",
                ),
                _expected(
                    "lp_shortfall_accumulated",
                    "interval",
                    "LPShortfall = 第一次缺口 + 第二次请求量",
                ),
                _expected("reserve_errors", "interval", "|ReserveErrorA/B| <= 1e-6"),
            ),
            metadata={
                "requested_first": 2_000_000.0,
                "requested_second": 1_000_000.0,
                "amount_removed_first": x0 - x0 / shares0,
            },
        )
    )

    add(
        ExtremeScenario(
            name="X8base",
            x_id="X8",
            run_id=9,
            description="高大单守恒基准版：同一基准日历，HighLargeMix = 0。",
            controls=_custom_controls(0.003, arb=1, mix=0),
            source_seed=20261026,
            expected=(
                _expected(
                    "order_demand_conserved",
                    "invariant",
                    "base 与 mix 的 OrderDemandA 相等",
                ),
                _expected(
                    "order_demand_atob_conserved",
                    "invariant",
                    "base 与 mix 的 OrderDemandAtoB 相等",
                ),
                _expected("arrivals_conserved", "invariant", "base 与 mix 的 Arrivals 相等"),
            ),
        )
    )

    add(
        ExtremeScenario(
            name="X8mix",
            x_id="X8",
            run_id=10,
            description="高大单守恒变换版：同一基准日历，HighLargeMix = 1。",
            controls=_custom_controls(0.003, arb=1, mix=1),
            source_seed=20261026,
            expected=(
                _expected(
                    "nominal_totals_conserved",
                    "invariant",
                    "每方向 Amount 与 HighMixAmount 总和相等",
                ),
                _expected(
                    "large_count_formula",
                    "categorical",
                    "每方向大单数 = round(0.20 * N)",
                ),
                _expected(
                    "promoted_sizes_in_range",
                    "invariant",
                    "被提升大单规模落在 [10000, 14000]",
                ),
            ),
        )
    )

    profit_low = ARB_FIXED_COST_B - EPSILON
    profit_high = ARB_FIXED_COST_B + EPSILON
    price_low = solve_arbitrage_price(profit_low, 0.003, params)
    price_high = solve_arbitrage_price(profit_high, 0.003, params)

    add(
        ExtremeScenario(
            name="X9a",
            x_id="X9",
            run_id=11,
            description="套利固定成本边界：profit = 25 - 1e-9，不套利。",
            controls=_custom_controls(0.003, arb=1),
            price_path=_jump_price_path(price_low, params.duration_hours),
            expected=(
                _expected("arb_trades_expected", "categorical", "ArbTrades = 0"),
                _expected("t0_no_arb", "invariant", "t=0 不套利"),
                _expected("profit_boundary", "interval", "profit < 25 且 |profit-25| <= 1e-6"),
                _expected("at_most_one_per_hour", "invariant", "每小时至多一笔套利"),
            ),
            metadata={"profit_target": profit_low, "price": price_low},
        )
    )

    add(
        ExtremeScenario(
            name="X9b",
            x_id="X9",
            run_id=12,
            description="套利固定成本边界：profit = 25 + 1e-9，执行一笔套利。",
            controls=_custom_controls(0.003, arb=1),
            price_path=_jump_price_path(price_high, params.duration_hours),
            expected=(
                _expected("arb_trades_expected", "categorical", "ArbTrades = 1"),
                _expected("t0_no_arb", "invariant", "t=0 不套利"),
                _expected("profit_boundary", "interval", "profit > 25 且 |profit-25| <= 1e-6"),
                _expected("gap_narrowed", "interval", "执行后 |q-p| 严格小于执行前"),
                _expected("at_most_one_per_hour", "invariant", "每小时至多一笔套利"),
            ),
            metadata={"profit_target": profit_high, "price": price_high},
        )
    )

    add(
        ExtremeScenario(
            name="X10S1on",
            x_id="X10",
            run_id=13,
            description="关闭套利对照：同一标准日历，S1（低波动）套利开启。",
            controls=_custom_controls(0.003, arb=1, high_volatility=0, sigma=0.02),
            source_seed=20261026,
            expected=(
                _expected("arb_trades_positive", "categorical", "ArbTrades > 0"),
            ),
        )
    )
    add(
        ExtremeScenario(
            name="X10S1off",
            x_id="X10",
            run_id=14,
            description="关闭套利对照：同一标准日历，S1（低波动）套利关闭。",
            controls=_custom_controls(0.003, arb=0, high_volatility=0, sigma=0.02),
            source_seed=20261026,
            expected=(
                _expected("arb_trades_zero", "categorical", "ArbTrades = 0"),
                _expected(
                    "off_volume_equal",
                    "invariant",
                    "S1 与 S3 关闭套利时 VolumeA 相等",
                ),
                _expected(
                    "off_reserves_equal",
                    "invariant",
                    "S1 与 S3 关闭套利时 ReserveA/ReserveB 相等",
                ),
            ),
        )
    )
    add(
        ExtremeScenario(
            name="X10S3on",
            x_id="X10",
            run_id=15,
            description="关闭套利对照：同一标准日历，S3（高波动）套利开启。",
            controls=_custom_controls(0.003, arb=1, high_volatility=1, sigma=0.05),
            source_seed=20261026,
            expected=(
                _expected("arb_trades_positive", "categorical", "ArbTrades > 0"),
            ),
        )
    )
    add(
        ExtremeScenario(
            name="X10S3off",
            x_id="X10",
            run_id=16,
            description="关闭套利对照：同一标准日历，S3（高波动）套利关闭。",
            controls=_custom_controls(0.003, arb=0, high_volatility=1, sigma=0.05),
            source_seed=20261026,
            expected=(
                _expected("arb_trades_zero", "categorical", "ArbTrades = 0"),
            ),
        )
    )
    return tuple(scenarios)


# ---------------------------------------------------------------------------
# 日历与运行包表格
# ---------------------------------------------------------------------------


def _retag_table(frame: pd.DataFrame | None, run_id: int) -> pd.DataFrame:
    if frame is None:
        raise ValueError("标准日历缺少输入表")
    retagged = frame.copy()
    retagged["RunID"] = run_id
    return retagged


def _custom_tables(
    scenario: ExtremeScenario,
    price_path: tuple[float, ...],
    run_id: int,
) -> dict[str, pd.DataFrame]:
    events = sorted(
        scenario.events,
        key=lambda event: (event.time, EVENT_PRIORITY[event.kind]),
    )
    trade_rows = [
        {
            "Time": event.time,
            "RunID": run_id,
            "Class": event.trade_class,
            "Direction": event.direction,
            "Amount": event.amount_a,
            "Price": 0.0,
            "HighMixClass": event.mix_class or event.trade_class,
            "HighMixAmount": event.mix_amount_a or event.amount_a,
        }
        for event in events
        if event.kind is EventKind.TRADE
    ]
    add_rows = [
        {
            "Time": event.time,
            "RunID": run_id,
            "Class": 0,
            "Direction": 0,
            "Amount": event.amount_a,
            "Price": 0.0,
        }
        for event in events
        if event.kind is EventKind.ADD
    ]
    remove_rows = [
        {
            "Time": event.time,
            "RunID": run_id,
            "Class": 0,
            "Direction": 0,
            "Amount": event.amount_a,
            "Price": 0.0,
        }
        for event in events
        if event.kind is EventKind.REMOVE
    ]
    market_rows = [
        {
            "Time": float(hour),
            "RunID": run_id,
            "Class": 0,
            "Direction": 0,
            "Amount": 0,
            "Price": price_path[hour],
            "HighVolPrice": price_path[hour],
        }
        for hour in range(len(price_path))
    ]
    return {
        "TradeInputs": pd.DataFrame(trade_rows, columns=list(TRADE_COLUMNS)),
        "AddInputs": pd.DataFrame(add_rows, columns=list(TABLE_COLUMNS)),
        "RemoveInputs": pd.DataFrame(remove_rows, columns=list(TABLE_COLUMNS)),
        "MarketInputs": pd.DataFrame(market_rows, columns=list(MARKET_COLUMNS)),
    }


def scenario_tables(
    scenario: ExtremeScenario,
    params: SimulationParameters = DEFAULT_PARAMETERS,
) -> dict[str, pd.DataFrame]:
    """返回一个子场景的四张运行包表格（列顺序与 T5 运行包一致）。"""
    if scenario.source_seed is not None:
        base = build_calendar(scenario.source_seed, CalendarSet.COMMON, params)
        return {
            table: _retag_table(getattr(base, attr, None), scenario.run_id)
            for table, attr in _TABLE_ATTRS.items()
        }
    price_path = scenario.price_path or flat_price_path(
        params.initial_external_price, params.duration_hours
    )
    return _custom_tables(scenario, price_path, scenario.run_id)


def scenario_calendar(
    scenario: ExtremeScenario,
    params: SimulationParameters = DEFAULT_PARAMETERS,
) -> SeedInputs:
    """返回一个子场景的 ``SeedInputs``；标准日历场景只改 RunID 与种子标签。"""
    seed_label = EXTREME_SEED_BASE + scenario.run_id
    if scenario.source_seed is not None:
        base = build_calendar(scenario.source_seed, CalendarSet.COMMON, params)
        tables = scenario_tables(scenario, params)
        return replace(
            base,
            seed=seed_label,
            run_id=scenario.run_id,
            trade_table=tables["TradeInputs"],
            add_table=tables["AddInputs"],
            remove_table=tables["RemoveInputs"],
            market_table=tables["MarketInputs"],
        )

    price_path = scenario.price_path or flat_price_path(
        params.initial_external_price, params.duration_hours
    )
    events = tuple(
        InputEvent(
            time=event.time,
            kind=event.kind,
            run_id=scenario.run_id,
            trade_class=event.trade_class,
            direction=event.direction,
            amount_a=event.amount_a,
            price=0.0,
            mix_class=event.mix_class or event.trade_class,
            mix_amount_a=event.mix_amount_a or event.amount_a,
            high_vol_price=0.0,
        )
        for event in sorted(
            scenario.events,
            key=lambda event: (event.time, EVENT_PRIORITY[event.kind]),
        )
    )
    tables = _custom_tables(scenario, price_path, scenario.run_id)
    return SeedInputs(
        seed=seed_label,
        run_id=scenario.run_id,
        events=events,
        low_prices=price_path,
        high_prices=price_path,
        calendar_set=CalendarSet.COMMON,
        trade_table=tables["TradeInputs"],
        add_table=tables["AddInputs"],
        remove_table=tables["RemoveInputs"],
        market_table=tables["MarketInputs"],
    )


# ---------------------------------------------------------------------------
# 检查
# ---------------------------------------------------------------------------


def _format(value: object) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e15:
            return str(int(value))
        return repr(value)
    return str(value)


def _close(left: float, right: float, rel_tol: float = 1e-9, abs_tol: float = 1e-9) -> bool:
    return math.isclose(left, right, rel_tol=rel_tol, abs_tol=abs_tol)


def _snapshot(result: RunResult, time_h: float) -> pd.Series:
    matches = result.snapshots.loc[result.snapshots["time_h"] == time_h]
    if matches.empty:
        raise KeyError(f"{result.scenario.name} 缺少 t={time_h} 的快照")
    return matches.iloc[0]


def _check(
    rows: list[CheckRow],
    scenario: ExtremeScenario,
    name: str,
    expected: object,
    actual: object,
    passed: bool,
    kind: str,
) -> None:
    rows.append(
        CheckRow(
            scenario=scenario.name,
            check=name,
            expected=_format(expected),
            actual=_format(actual),
            passed=bool(passed),
            kind=kind,
        )
    )


def _evaluate_all(
    scenarios: Iterable[ExtremeScenario],
    results: Mapping[str, RunResult],
    calendars: Mapping[str, SeedInputs],
    params: SimulationParameters,
) -> list[CheckRow]:
    rows: list[CheckRow] = []
    scenario_list = list(scenarios)
    by_name = {scenario.name: scenario for scenario in scenario_list}
    x0 = params.initial_reserve_a
    y0 = params.initial_reserve_b
    shares0 = params.initial_shares

    for scenario in scenario_list:
        result = results[scenario.name]
        _check(
            rows,
            scenario,
            "snapshots",
            "169",
            result["Snapshots"],
            result["Snapshots"] == 169.0,
            "invariant",
        )

    def metric(scenario_name: str, name: str) -> float:
        return float(results[scenario_name][name])

    # X1 -----------------------------------------------------------------
    scenario = by_name["X1"]
    result = results[scenario.name]
    _check(rows, scenario, "success", 1, result["Success"], result["Success"] == 1.0, "categorical")
    _check(
        rows,
        scenario,
        "slip_reject",
        0,
        result["SlipReject"],
        result["SlipReject"] == 0.0,
        "categorical",
    )
    _check(
        rows,
        scenario,
        "stock_reject",
        0,
        result["StockReject"],
        result["StockReject"] == 0.0,
        "categorical",
    )
    _check(
        rows,
        scenario,
        "slippage_near_zero",
        "<= 1e-12",
        result["SmallAvgSlip"],
        abs(result["SmallAvgSlip"]) <= 1e-12,
        "interval",
    )
    initial_product = x0 * y0
    final_product = result["ReserveA"] * result["ReserveB"]
    relative_error = abs(final_product - initial_product) / initial_product
    _check(
        rows,
        scenario,
        "xy_product",
        "<= 1e-12",
        relative_error,
        relative_error <= 1e-12,
        "interval",
    )

    # X2 -----------------------------------------------------------------
    scenario = by_name["X2"]
    result = results[scenario.name]
    _check(rows, scenario, "success", 0, result["Success"], result["Success"] == 0.0, "categorical")
    _check(
        rows,
        scenario,
        "slip_reject",
        1,
        result["SlipReject"],
        result["SlipReject"] == 1.0,
        "categorical",
    )
    _check(
        rows,
        scenario,
        "stock_reject",
        0,
        result["StockReject"],
        result["StockReject"] == 0.0,
        "categorical",
    )
    _check(
        rows,
        scenario,
        "reserve_unchanged",
        "x0, y0",
        f"{result['ReserveA']:.12g}, {result['ReserveB']:.12g}",
        _close(result["ReserveA"], x0, abs_tol=1e-9)
        and _close(result["ReserveB"], y0, abs_tol=1e-9),
        "invariant",
    )
    _check(
        rows,
        scenario,
        "slippage_above_tolerance",
        "> 0.03",
        result["LargeAvgSlip"],
        result["LargeAvgSlip"] > CUSTOMER_TOLERANCE,
        "interval",
    )
    pool = LiquidityPool(x0, y0, shares0, scenario.controls.fee_rate)
    quote = pool.trade_quote(
        Direction.A_TO_B, float(scenario.metadata["amount_a"])
    )
    _check(
        rows,
        scenario,
        "quote_output_below_reserve",
        f"< {y0}",
        quote.amount_out,
        quote.amount_out < y0,
        "interval",
    )

    # X3 -----------------------------------------------------------------
    scenario = by_name["X3"]
    result = results[scenario.name]
    _check(rows, scenario, "success", 1, result["Success"], result["Success"] == 1.0, "categorical")
    _check(
        rows,
        scenario,
        "slip_reject",
        1,
        result["SlipReject"],
        result["SlipReject"] == 1.0,
        "categorical",
    )
    _check(
        rows,
        scenario,
        "small_slippage_below_tolerance",
        "<= 0.03",
        result["SmallAvgSlip"],
        result["SmallAvgSlip"] <= CUSTOMER_TOLERANCE,
        "interval",
    )
    _check(
        rows,
        scenario,
        "medium_slippage_above_tolerance",
        "> 0.03",
        result["MediumAvgSlip"],
        result["MediumAvgSlip"] > CUSTOMER_TOLERANCE,
        "interval",
    )
    fill_amount = float(scenario.metadata["amount_fill"])
    fill_fee = float(scenario.metadata["fee"])
    effective_in = fill_amount * (1.0 - fill_fee)
    expected_a = x0 + fill_amount
    expected_b = y0 - y0 * effective_in / (x0 + effective_in)
    formula_error = max(
        abs(result["ReserveA"] - expected_a) / expected_a,
        abs(result["ReserveB"] - expected_b) / expected_b,
    )
    _check(
        rows,
        scenario,
        "reserve_matches_out_formula",
        "<= 1e-9",
        formula_error,
        formula_error <= 1e-9,
        "interval",
    )

    # X4 -----------------------------------------------------------------
    scenario = by_name["X4"]
    result = results[scenario.name]
    _check(
        rows,
        scenario,
        "shares_at_floor",
        1,
        result["Shares"],
        _close(result["Shares"], 1.0, rel_tol=0.0, abs_tol=1e-12),
        "categorical",
    )
    _check(
        rows,
        scenario,
        "lp_removes_one",
        1,
        result["LPRemoves"],
        result["LPRemoves"] == 1.0,
        "categorical",
    )
    _check(
        rows,
        scenario,
        "lp_shortfall_positive",
        "> 0",
        result["LPShortfall"],
        result["LPShortfall"] > 0.0,
        "invariant",
    )
    snapshot = _snapshot(result, float(scenario.metadata["snapshot_time"]))
    proportional_error = max(
        abs(snapshot["reserve_a"] - x0 / shares0) / (x0 / shares0),
        abs(snapshot["reserve_b"] - y0 / shares0) / (y0 / shares0),
    )
    _check(
        rows,
        scenario,
        "post_removal_reserves_proportional",
        "<= 1e-9",
        proportional_error,
        proportional_error <= 1e-9,
        "interval",
    )
    _check(
        rows,
        scenario,
        "post_removal_shares_one",
        1,
        snapshot["shares"],
        _close(float(snapshot["shares"]), 1.0, rel_tol=0.0, abs_tol=1e-12),
        "categorical",
    )
    _check(
        rows,
        scenario,
        "reserves_positive",
        "x > 0, y > 0",
        f"{result['ReserveA']:.12g}, {result['ReserveB']:.12g}",
        result["ReserveA"] > 0.0 and result["ReserveB"] > 0.0,
        "invariant",
    )
    _check(
        rows,
        scenario,
        "reserve_errors",
        "<= 1e-6",
        max(abs(result["ReserveErrorA"]), abs(result["ReserveErrorB"])),
        abs(result["ReserveErrorA"]) <= 1e-6 and abs(result["ReserveErrorB"]) <= 1e-6,
        "interval",
    )

    # X5 -----------------------------------------------------------------
    scenario = by_name["X5"]
    result = results[scenario.name]
    _check(
        rows,
        scenario,
        "external_price_flat",
        params.initial_external_price,
        result["ExternalPrice"],
        result["ExternalPrice"] == params.initial_external_price,
        "categorical",
    )
    _check(
        rows,
        scenario,
        "arb_trades_zero",
        0,
        result["ArbTrades"],
        result["ArbTrades"] == 0.0,
        "categorical",
    )
    _check(
        rows,
        scenario,
        "loss_zero",
        0,
        result["LossB"],
        abs(result["LossB"]) <= 1e-12,
        "interval",
    )
    _check(
        rows,
        scenario,
        "theory_il_zero",
        0,
        result["TheoryIL"],
        abs(result["TheoryIL"]) <= 1e-12,
        "interval",
    )
    flat = bool(
        (result.snapshots["external_price"] == params.initial_external_price).all()
    )
    _check(
        rows,
        scenario,
        "snapshots_flat",
        "all == 2.0",
        "all flat" if flat else "non-flat",
        flat,
        "invariant",
    )

    # X6 -----------------------------------------------------------------
    for name in ("X6a", "X6b"):
        scenario = by_name[name]
        result = results[scenario.name]
        target_price = float(scenario.metadata["price"])
        _check(
            rows,
            scenario,
            "external_price_floor",
            ">= 1e-9",
            result["ExternalPrice"],
            result["ExternalPrice"] >= PRICE_FLOOR,
            "invariant",
        )
        _check(
            rows,
            scenario,
            "external_price_expected",
            target_price,
            result["ExternalPrice"],
            _close(result["ExternalPrice"], target_price, rel_tol=1e-12, abs_tol=1e-15),
            "categorical",
        )
        analytic = impermanent_loss_pct(target_price / params.initial_external_price)
        _check(
            rows,
            scenario,
            "theory_il_analytic",
            analytic,
            result["TheoryIL"],
            _close(result["TheoryIL"], analytic, rel_tol=1e-12, abs_tol=1e-15),
            "interval",
        )
        _check(
            rows,
            scenario,
            "theory_il_high",
            f"{THEORY_IL_MIN} <= TheoryIL < 1",
            result["TheoryIL"],
            THEORY_IL_MIN <= result["TheoryIL"] < 1.0,
            "interval",
        )
        _check(
            rows,
            scenario,
            "ideal_pool_finite",
            "finite, >= 0",
            result["IdealPoolB"],
            math.isfinite(result["IdealPoolB"]) and result["IdealPoolB"] >= 0.0,
            "invariant",
        )
        _check(
            rows,
            scenario,
            "passive_share_finite",
            "finite, >= 0",
            result["PassiveShareB"],
            math.isfinite(result["PassiveShareB"]) and result["PassiveShareB"] >= 0.0,
            "invariant",
        )
        _check(
            rows,
            scenario,
            "reserves_positive",
            "x > 0, y > 0",
            f"{result['ReserveA']:.12g}, {result['ReserveB']:.12g}",
            result["ReserveA"] > 0.0 and result["ReserveB"] > 0.0,
            "invariant",
        )

    # X7 -----------------------------------------------------------------
    scenario = by_name["X7"]
    result = results[scenario.name]
    _check(
        rows,
        scenario,
        "shares_at_floor",
        1,
        result["Shares"],
        _close(result["Shares"], 1.0, rel_tol=0.0, abs_tol=1e-12),
        "categorical",
    )
    _check(
        rows,
        scenario,
        "lp_removes_one",
        1,
        result["LPRemoves"],
        result["LPRemoves"] == 1.0,
        "categorical",
    )
    _check(
        rows,
        scenario,
        "lp_skipped_one",
        1,
        result["LPSkipped"],
        result["LPSkipped"] == 1.0,
        "categorical",
    )
    before = _snapshot(result, 2.0)
    after = _snapshot(result, 3.0)
    unchanged = _close(before["reserve_a"], after["reserve_a"], abs_tol=1e-9) and _close(
        before["reserve_b"], after["reserve_b"], abs_tol=1e-9
    )
    _check(
        rows,
        scenario,
        "second_removal_no_reserve_change",
        "unchanged",
        f"{after['reserve_a']:.12g}, {after['reserve_b']:.12g}",
        unchanged,
        "invariant",
    )
    expected_shortfall = (
        float(scenario.metadata["requested_first"])
        - float(scenario.metadata["amount_removed_first"])
        + float(scenario.metadata["requested_second"])
    )
    _check(
        rows,
        scenario,
        "lp_shortfall_accumulated",
        expected_shortfall,
        result["LPShortfall"],
        _close(result["LPShortfall"], expected_shortfall, rel_tol=1e-9, abs_tol=1e-9),
        "interval",
    )
    _check(
        rows,
        scenario,
        "reserve_errors",
        "<= 1e-6",
        max(abs(result["ReserveErrorA"]), abs(result["ReserveErrorB"])),
        abs(result["ReserveErrorA"]) <= 1e-6 and abs(result["ReserveErrorB"]) <= 1e-6,
        "interval",
    )

    # X8 -----------------------------------------------------------------
    mix_scenario = by_name["X8mix"]
    mix_calendar = calendars[mix_scenario.name]
    table = mix_calendar.trade_table
    assert table is not None
    conserved = True
    detail: dict[int, tuple[int, int]] = {}
    for direction, group in table.groupby("Direction"):
        amount_total = int(group["Amount"].sum())
        mix_total = int(group["HighMixAmount"].sum())
        detail[int(cast(int, direction))] = (amount_total, mix_total)
        conserved = conserved and amount_total == mix_total
    _check(
        rows,
        mix_scenario,
        "nominal_totals_conserved",
        "Amount == HighMixAmount",
        str(detail),
        conserved,
        "invariant",
    )
    large_ok = True
    large_detail: dict[int, tuple[int, int]] = {}
    for direction, group in table.groupby("Direction"):
        expected_large = round(len(group) * float(params.high_mix_target))
        actual_large = int((group["HighMixClass"] == 3).sum())
        large_detail[int(cast(int, direction))] = (expected_large, actual_large)
        large_ok = large_ok and expected_large == actual_large
    _check(
        rows,
        mix_scenario,
        "large_count_formula",
        "round(0.20 * N)",
        str(large_detail),
        large_ok,
        "categorical",
    )
    promoted = table.loc[(table["Class"] != 3) & (table["HighMixClass"] == 3)]
    lower, upper = params.high_mix_amount_a
    promoted_ok = bool(
        promoted["HighMixAmount"].between(lower, upper, inclusive="both").all()
    )
    _check(
        rows,
        mix_scenario,
        "promoted_sizes_in_range",
        f"[{lower}, {upper}]",
        (
            f"{int(promoted['HighMixAmount'].min())}..{int(promoted['HighMixAmount'].max())}"
            if not promoted.empty
            else "empty"
        ),
        promoted_ok,
        "invariant",
    )

    base_scenario = by_name["X8base"]
    _check(
        rows,
        base_scenario,
        "order_demand_conserved",
        metric("X8base", "OrderDemandA"),
        metric("X8mix", "OrderDemandA"),
        _close(metric("X8base", "OrderDemandA"), metric("X8mix", "OrderDemandA")),
        "invariant",
    )
    _check(
        rows,
        base_scenario,
        "order_demand_atob_conserved",
        metric("X8base", "OrderDemandAtoB"),
        metric("X8mix", "OrderDemandAtoB"),
        _close(
            metric("X8base", "OrderDemandAtoB"),
            metric("X8mix", "OrderDemandAtoB"),
        ),
        "invariant",
    )
    _check(
        rows,
        base_scenario,
        "arrivals_conserved",
        metric("X8base", "Arrivals"),
        metric("X8mix", "Arrivals"),
        metric("X8base", "Arrivals") == metric("X8mix", "Arrivals"),
        "invariant",
    )

    # X9 -----------------------------------------------------------------
    for name, expect_trades in (("X9a", 0), ("X9b", 1)):
        scenario = by_name[name]
        result = results[scenario.name]
        _check(
            rows,
            scenario,
            "arb_trades_expected",
            expect_trades,
            result["ArbTrades"],
            result["ArbTrades"] == float(expect_trades),
            "categorical",
        )
        t0 = _snapshot(result, 0.0)
        _check(
            rows,
            scenario,
            "t0_no_arb",
            0,
            t0["arb_trades"],
            float(t0["arb_trades"]) == 0.0,
            "invariant",
        )
        target_price = float(scenario.metadata["price"])
        _check(
            rows,
            scenario,
            "external_price_at_target",
            target_price,
            result["ExternalPrice"],
            _close(result["ExternalPrice"], target_price, rel_tol=1e-12, abs_tol=0.0),
            "categorical",
        )
        arb_quote = LiquidityPool(
            x0, y0, shares0, scenario.controls.fee_rate
        ).arbitrage_quote(target_price)
        profit = 0.0 if arb_quote is None else arb_quote.profit_b
        boundary_ok = (
            abs(profit - ARB_FIXED_COST_B) <= 1e-6
            and profit < ARB_FIXED_COST_B
            if name == "X9a"
            else abs(profit - ARB_FIXED_COST_B) <= 1e-6
            and profit > ARB_FIXED_COST_B
        )
        _check(
            rows,
            scenario,
            "profit_boundary",
            f"{'<' if name == 'X9a' else '>'} 25",
            profit,
            boundary_ok,
            "interval",
        )
        increments = result.snapshots["arb_trades"].diff().dropna()
        hourly_ok = bool(((increments >= 0) & (increments <= 1)).all())
        _check(
            rows,
            scenario,
            "at_most_one_per_hour",
            "0 <= delta <= 1",
            int(increments.max()) if len(increments) else 0,
            hourly_ok,
            "invariant",
        )
        if name == "X9b":
            after = _snapshot(result, 1.0)
            before_gap = abs(params.initial_external_price - target_price)
            after_gap = abs(float(after["pool_price"]) - float(after["external_price"]))
            _check(
                rows,
                scenario,
                "gap_narrowed",
                f"< {before_gap:.12g}",
                after_gap,
                after_gap < before_gap,
                "interval",
            )

    # X10 ----------------------------------------------------------------
    for name in ("X10S1on", "X10S3on"):
        scenario = by_name[name]
        result = results[scenario.name]
        _check(
            rows,
            scenario,
            "arb_trades_positive",
            "> 0",
            result["ArbTrades"],
            result["ArbTrades"] > 0.0,
            "categorical",
        )
    for name in ("X10S1off", "X10S3off"):
        scenario = by_name[name]
        result = results[scenario.name]
        _check(
            rows,
            scenario,
            "arb_trades_zero",
            0,
            result["ArbTrades"],
            result["ArbTrades"] == 0.0,
            "categorical",
        )
    off_s1 = by_name["X10S1off"]
    _check(
        rows,
        off_s1,
        "off_volume_equal",
        metric("X10S1off", "VolumeA"),
        metric("X10S3off", "VolumeA"),
        _close(metric("X10S1off", "VolumeA"), metric("X10S3off", "VolumeA")),
        "invariant",
    )
    reserves_ok = _close(
        metric("X10S1off", "ReserveA"), metric("X10S3off", "ReserveA")
    ) and _close(metric("X10S1off", "ReserveB"), metric("X10S3off", "ReserveB"))
    _check(
        rows,
        off_s1,
        "off_reserves_equal",
        f"{metric('X10S1off', 'ReserveA'):.12g}, {metric('X10S1off', 'ReserveB'):.12g}",
        f"{metric('X10S3off', 'ReserveA'):.12g}, {metric('X10S3off', 'ReserveB'):.12g}",
        reserves_ok,
        "invariant",
    )
    return rows


# ---------------------------------------------------------------------------
# 公共入口
# ---------------------------------------------------------------------------


def run_extreme_python(
    output_dir: str | Path,
    params: SimulationParameters = DEFAULT_PARAMETERS,
) -> ExtremeRun:
    """运行全部极端值子场景，写出 ``extreme_runs.csv`` 与 ``extreme_checks.csv``。"""
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    scenarios = build_extreme_scenarios(params)
    calendars = {scenario.name: scenario_calendar(scenario, params) for scenario in scenarios}
    results = {
        scenario.name: run_once(scenario.python_scenario(), calendars[scenario.name], params)
        for scenario in scenarios
    }
    runs_frame = pd.DataFrame(
        [result.row() for result in results.values()],
        columns=list(EXPECTED_RESULT_COLUMNS),
    )
    checks = _evaluate_all(scenarios, results, calendars, params)
    checks_frame = pd.DataFrame(
        [check.__dict__ for check in checks], columns=list(_CHECK_COLUMNS)
    )

    runs_path = target / "extreme_runs.csv"
    checks_path = target / "extreme_checks.csv"
    runs_frame.to_csv(runs_path, index=False, encoding="utf-8-sig", lineterminator="\n")
    checks_frame.to_csv(
        checks_path, index=False, encoding="utf-8-sig", lineterminator="\n"
    )
    return ExtremeRun(
        runs_frame=runs_frame,
        checks_frame=checks_frame,
        results=results,
        calendars=calendars,
        runs_path=runs_path,
        checks_path=checks_path,
    )


def _scenarios_manifest(
    scenarios: Iterable[ExtremeScenario],
    params: SimulationParameters,
) -> dict[str, Any]:
    payload: list[dict[str, Any]] = []
    for scenario in tuple(scenarios):
        source = (
            f"seed:{scenario.source_seed}"
            if scenario.source_seed is not None
            else "custom extreme calendar"
        )
        payload.append(
            {
                "name": scenario.name,
                "x_id": scenario.x_id,
                "run_id": scenario.run_id,
                "calendar_run": scenario.calendar_run,
                "experiment": f"Revised_{scenario.name}",
                "description": scenario.description,
                "source": source,
                "controls": scenario.controls.simio_controls(),
                "events": [
                    {
                        "time": event.time,
                        "kind": event.kind.value,
                        "amount_a": event.amount_a,
                        "direction": event.direction,
                        "trade_class": event.trade_class,
                    }
                    for event in scenario.events
                ],
                "expected": [
                    {
                        "check": assertion.check,
                        "kind": assertion.kind,
                        "expected": assertion.expected,
                    }
                    for assertion in scenario.expected
                ],
                "metadata": dict(scenario.metadata),
            }
        )
    return {
        "pack": "extreme",
        "spec_version": SPEC_VERSION,
        "duration_hours": params.duration_hours,
        "initial_reserve_a": params.initial_reserve_a,
        "initial_reserve_b": params.initial_reserve_b,
        "initial_shares": params.initial_shares,
        "epsilon": {
            "slippage": EPSILON,
            "arbitrage_profit": EPSILON,
            "price_floor": PRICE_FLOOR,
        },
        "notes": [
            "边界场景独立归档，不进入主实验均值/置信区间。",
            "seed 是日历标签，不是 Simio 随机数种子。",
            "X1 的 1e-9 与 X3 的小数订单要求 Amount 列支持实数。",
            "X6 的 TheoryIL 下界使用 0.9999（保守下界）：p=1e12、初始价 2.0 时"
            "解析值约 0.99999717；p=1e-9 时约 0.9999553。",
        ],
        "scenarios": payload,
    }


def _readme(scenarios: Iterable[ExtremeScenario]) -> str:
    scenario_list = tuple(scenarios)
    scenario_rows = "\n".join(
        f"| {scenario.name} | {scenario.x_id} | {scenario.run_id} | "
        f"{scenario.description} |"
        for scenario in scenario_list
    )
    return f"""# Simio 极端值运行包（X1–X10）

本运行包冻结 X1–X10 的共享输入，用于 Simio 与 Python 两侧独立运行。
边界场景**独立归档**，不与主实验 240/300 次运行混合，也不进入主实验均值与
95% 置信区间。

## 文件

| 文件 | 说明 |
| --- | --- |
| `TradeInputs.csv` | 交易表，8 列，含 `HighMixClass, HighMixAmount` |
| `AddInputs.csv` | LP 添加表，6 列 |
| `RemoveInputs.csv` | LP 移除表，6 列 |
| `MarketInputs.csv` | 市场表，7 列，含 `HighVolPrice` |
| `scenarios.json` | 每个子场景的 `CalendarRun`、控制值、X 编号与预期断言 |
| `SHA256SUMS` | 四张表、`scenarios.json` 与 `README.md` 的哈希 |

`seed` 是日历标签（calendar label），不是 Simio 随机数种子。每个子场景在
表中占一个 `RunID`；Simio 实验场景的 `CalendarRun` 必须等于
`scenarios.json` 中的 `calendar_run`。两侧统一标定为
`seed = 90000000 + CalendarRun`（1–16 → 90000001–90000016）。

## 在 Simio 中导入与运行

1. 先备份当前模型（仓库外保留副本），不要修改业务逻辑。
2. 用 `set_table_data` 分批写入四张表（`clearExisting=true`、`startRow=0`）：
   - `TradeInputs` 8 列，含 `HighMixClass/HighMixAmount`；
   - `MarketInputs` 7 列，含 `HighVolPrice`。
3. 建议为每个子场景建一个实验，命名为 `Revised_X1`、`Revised_X2` …（见
   `scenarios.json` 的 `experiment` 字段，共 {len(scenario_list)} 个）。每个实验
   只放一个场景（场景名任意，例如 `SeedExtreme`）。这样现有
   `export_simio_results.py` 会把实验名去掉 `Revised_` 前缀后作为结果
   `scenario`，与 Python 的 `extreme_runs.csv` 对齐。
4. 对每个场景设置 `CalendarRun = calendar_run`，以及 `FeeRate`、
   `HighVolatility`、`HighLargeMix`、`EnableArbitrage`、`ArbFixedCostB`、
   `CustomerTolerance` 六项控制值；`ReplicationsRequired = 1`、`Active = true`。
5. 依次运行全部实验并导出 67 项响应，归档到
   `simio/results/revised/extreme/simio/`，不要覆盖主实验归档。
   也可以用一个 `Extreme` 实验承载 16 个场景；但现有导出脚本以实验名作为
   结果 `scenario`，此时需按场景拆分导出或扩展导出器，避免 16 行同名。

## 边界输入注意事项

- **实数 Amount**：X1 的 `1e-9 A` 与 X3 的小数订单要求 `Amount` 列支持实数；
  若表格被定义为整数，必须先修正表类型再导入，不能四舍五入。
- **X3 滑点边界**：费率 0，第一笔滑点为 `0.03-1e-9`（成交），第二笔为
  `0.03+1e-9`（拒绝）；两张订单都使用 A→B。
- **X9 套利边界**：外部价分别令套利利润为 `25-1e-9`（不成交）与
  `25+1e-9`（成交一笔）；价格必须保留完整精度。
- **X6 价格下限**：原始输入 `1e-12` 已按规范钳制为 `1e-9` 后写入市场表。
- **X5 零波动**：市场表 `Price` 恒为 2.0；套利开启但利润不足以覆盖 25 B。

## 导出示例

```bash
EXPERIMENTS=$(python -c "import json; print(','.join( \\
  s['experiment'] for s in json.load( \\
    open('simio/run_pack/extreme/scenarios.json', encoding='utf-8') \\
  )['scenarios']))")

python simio/run_pack/export_simio_results.py \\
  --experiments "$EXPERIMENTS" \\
  --mode common \\
  --seed-from-calendar-run --seed-base 90000000 \\
  --calendar-dir simio/run_pack/extreme \\
  --output simio/results/revised/extreme/simio/Simio逐次运行结果.csv \\
  --manifest simio/results/revised/extreme/simio/manifest.json
```

`--mode common` 只是沿用现有 manifest 字段；`calendar_mode` 的语义仍是
“边界场景独立归档”。导出后请用 `contract.validate_manifest` 校验行数、
唯一键与哈希。若 `set_table_data` 失败、实验未完成或响应不可用：立即停止，
保留运行包与错误报告，不伪造结果。

## 子场景清单

| 场景 | X 编号 | RunID | 说明 |
| --- | --- | --- | --- |
{scenario_rows}
"""


def _write_sha256sums(directory: Path, names: Iterable[str]) -> dict[str, str]:
    digests: dict[str, str] = {}
    lines: list[str] = []
    for name in names:
        digest = hashlib.sha256((directory / name).read_bytes()).hexdigest()
        digests[name] = digest
        lines.append(f"{digest}  {name}")
    (directory / "SHA256SUMS").write_bytes(
        ("\n".join(lines) + "\n").encode("utf-8")
    )
    return digests


def write_extreme_pack(
    output_dir: str | Path | None = None,
    params: SimulationParameters = DEFAULT_PARAMETERS,
) -> ExtremePack:
    """写出四张表、``scenarios.json``、``README.md`` 与 ``SHA256SUMS``。"""
    target = (
        Path(output_dir) if output_dir is not None else DEFAULT_EXTREME_PACK_DIR
    )
    target.mkdir(parents=True, exist_ok=True)
    scenarios = build_extreme_scenarios(params)

    row_counts: dict[str, int] = {}
    tables = {scenario.name: scenario_tables(scenario, params) for scenario in scenarios}
    for table_name in ("TradeInputs", "AddInputs", "RemoveInputs", "MarketInputs"):
        frames = [tables[scenario.name][table_name] for scenario in scenarios]
        merged = pd.concat(frames, ignore_index=True)
        merged.to_csv(
            target / f"{table_name}.csv",
            index=False,
            encoding="utf-8-sig",
            lineterminator="\n",
        )
        row_counts[table_name] = int(len(merged))

    (target / "scenarios.json").write_bytes(
        (
            json.dumps(
                _scenarios_manifest(scenarios, params),
                ensure_ascii=False,
                indent=2,
            )
            + "\n"
        ).encode("utf-8")
    )
    (target / "README.md").write_bytes(_readme(scenarios).encode("utf-8"))
    digests = _write_sha256sums(
        target,
        (
            "TradeInputs.csv",
            "AddInputs.csv",
            "RemoveInputs.csv",
            "MarketInputs.csv",
            "scenarios.json",
            "README.md",
        ),
    )
    return ExtremePack(
        output_dir=target,
        row_counts=row_counts,
        scenarios=scenarios,
        sha256=digests,
    )


__all__ = [
    "ARB_FIXED_COST_B",
    "EPSILON",
    "EXTREME_SEED_BASE",
    "PRICE_FLOOR",
    "THEORY_IL_MIN",
    "CheckRow",
    "ExpectedAssertion",
    "ExtremeControls",
    "ExtremeEvent",
    "ExtremePack",
    "ExtremeRun",
    "ExtremeScenario",
    "build_extreme_scenarios",
    "flat_price_path",
    "run_extreme_python",
    "scenario_calendar",
    "scenario_tables",
    "solve_arbitrage_price",
    "write_extreme_pack",
]
