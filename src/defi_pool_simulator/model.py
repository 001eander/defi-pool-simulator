"""salabim 离散事件组件：按预生成日历推进四个事件源。

组件内部不抽样：交易、LP 添加、LP 移除与市场时钟都从 ``SeedInputs``
读取预生成事件，只用 ``hold(till=..., priority=...)`` 推进时间。同一时刻
固定顺序为市场 > LP > 普通交易；同优先级内再按 ``calendar.events`` 的
全局行序处理（salabim 的 priority 是浮点数，用 ``BASE + index * 1e-6``
编码行序）。处理时长为 0，无等待队列。

``MarketTicker`` 每小时更新外部价后，若方案开启套利且利润严格大于固定
成本，执行至多一笔套利，再记录快照；t=0 只记录初始快照。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

import salabim as sim

from .amm import ArbitrageQuote, Direction, LiquidityPool
from .calendar import EventKind, SeedInputs
from .metrics import MetricsRecorder, RunResult
from .parameters import DEFAULT_PARAMETERS, Scenario, SimulationParameters

MARKET_PRIORITY = 0
LP_PRIORITY = 1
TRADE_PRIORITY = 2
#: 同一时刻按 `calendar.events` 全局索引编码行序；远小于 1，跨类别顺序不变。
PRIORITY_ROW_STEP = 1e-6


def _row_priority(base: int, index: int) -> float:
    """把全局日历行索引编码进 salabim 的浮点 priority。"""
    return base + index * PRIORITY_ROW_STEP


class OrderOutcome(StrEnum):
    FILLED = "filled"
    SLIPPAGE_REJECTED = "slippage_rejected"
    RESERVE_REJECTED = "reserve_rejected"


@dataclass
class _SimulationState:
    """组件共享的可变仿真状态。"""

    scenario: Scenario
    params: SimulationParameters
    pool: LiquidityPool
    recorder: MetricsRecorder
    external_price: float


def execute_trade(
    pool: LiquidityPool,
    recorder: MetricsRecorder,
    direction: Direction,
    trade_class: int,
    amount_a: float,
    external_price: float,
    params: SimulationParameters = DEFAULT_PARAMETERS,
) -> OrderOutcome:
    """执行一笔普通订单：到达、储备检查、报价与滑点检查、成交或放弃。"""
    recorder.record_order_arrival(trade_class, direction, amount_a)
    if pool.reserve_a <= 0.0 or pool.reserve_b <= 0.0:
        recorder.record_reserve_failure(trade_class)
        return OrderOutcome.RESERVE_REJECTED

    quote = pool.trade_quote(direction, amount_a)
    recorder.record_quote(trade_class, quote.slippage)
    if quote.slippage > params.slippage_tolerance:
        recorder.record_slippage_failure(trade_class)
        return OrderOutcome.SLIPPAGE_REJECTED

    if direction is Direction.A_TO_B:
        delta_a, delta_b = quote.amount_in, -quote.amount_out
    else:
        delta_a, delta_b = -quote.amount_out, quote.amount_in
    pool.apply(delta_a, delta_b)
    recorder.record_normal_fill(
        direction, amount_a, quote, delta_a, delta_b, external_price
    )
    return OrderOutcome.FILLED


def execute_arbitrage(
    pool: LiquidityPool,
    recorder: MetricsRecorder,
    external_price: float,
    params: SimulationParameters = DEFAULT_PARAMETERS,
) -> ArbitrageQuote | None:
    """在利润严格大于固定成本时执行一笔最优套利。

    套利使用与普通成交相同的储备增量方向，但不应用普通订单的滑点阈值；
    25 B 固定成本只影响净收益，不扣减池内储备。
    """
    quote = pool.arbitrage_quote(external_price)
    if quote is None or quote.profit_b <= params.arbitrage_fixed_cost_b:
        return None

    if quote.direction is Direction.A_TO_B:
        delta_a, delta_b = quote.amount_in, -quote.amount_out
    else:
        delta_a, delta_b = -quote.amount_out, quote.amount_in
    pool.apply(delta_a, delta_b)
    recorder.record_arbitrage(
        quote,
        delta_a,
        delta_b,
        external_price,
        params.arbitrage_fixed_cost_b,
    )
    return quote


def execute_lp_add(
    pool: LiquidityPool,
    recorder: MetricsRecorder,
    amount_a: float,
    external_price: float,
) -> None:
    """执行一笔 LP 存入。"""
    recorder.record_lp_add(pool.add_liquidity(amount_a), external_price)


def execute_lp_remove(
    pool: LiquidityPool,
    recorder: MetricsRecorder,
    amount_a: float,
    external_price: float,
) -> None:
    """执行一笔 LP 取出；池内至少保留 1 份。"""
    recorder.record_lp_remove(pool.remove_liquidity(amount_a), external_price)


class TradeArrivals(sim.Component):
    """普通订单事件源：只从日历读取，不抽样。"""

    def setup(self, calendar: SeedInputs, state: _SimulationState) -> None:
        self.calendar = calendar
        self.state = state
        self.events = tuple(
            (index, event)
            for index, event in enumerate(calendar.events)
            if event.kind is EventKind.TRADE
        )

    def process(self) -> None:
        for index, event in self.events:
            self.hold(
                event.time - self.env.now(),
                priority=_row_priority(TRADE_PRIORITY, index),
            )
            trade_class = event.mix_class if self.state.scenario.mix_level else event.trade_class
            amount_a = (
                event.mix_amount_a if self.state.scenario.mix_level else event.amount_a
            )
            execute_trade(
                self.state.pool,
                self.state.recorder,
                Direction.from_code(event.direction),
                trade_class,
                amount_a,
                self.state.external_price,
                self.state.params,
            )


class LpAddArrivals(sim.Component):
    """LP 添加事件源：只从日历读取，不抽样。"""

    def setup(self, calendar: SeedInputs, state: _SimulationState) -> None:
        self.calendar = calendar
        self.state = state
        self.events = tuple(
            (index, event)
            for index, event in enumerate(calendar.events)
            if event.kind is EventKind.ADD
        )

    def process(self) -> None:
        for index, event in self.events:
            self.hold(
                event.time - self.env.now(),
                priority=_row_priority(LP_PRIORITY, index),
            )
            execute_lp_add(
                self.state.pool,
                self.state.recorder,
                event.amount_a,
                self.state.external_price,
            )


class LpRemoveArrivals(sim.Component):
    """LP 移除事件源：只从日历读取，不抽样。"""

    def setup(self, calendar: SeedInputs, state: _SimulationState) -> None:
        self.calendar = calendar
        self.state = state
        self.events = tuple(
            (index, event)
            for index, event in enumerate(calendar.events)
            if event.kind is EventKind.REMOVE
        )

    def process(self) -> None:
        for index, event in self.events:
            self.hold(
                event.time - self.env.now(),
                priority=_row_priority(LP_PRIORITY, index),
            )
            execute_lp_remove(
                self.state.pool,
                self.state.recorder,
                event.amount_a,
                self.state.external_price,
            )


class MarketTicker(sim.Component):
    """市场时钟：t=0 记录初始快照，之后每小时更新外部价并记录快照。"""

    def setup(self, calendar: SeedInputs, state: _SimulationState) -> None:
        self.calendar = calendar
        self.state = state
        self.prices = calendar.prices_for(state.scenario.sigma, state.params)
        needed = state.params.duration_hours + 1
        if len(self.prices) < needed:
            raise ValueError(
                f"价格路径长度 {len(self.prices)} 不足以覆盖 {state.params.duration_hours} 小时"
            )
        # 正式日历每小时都有一个市场事件；合成日历可省略市场事件，此时
        # 退回固定优先级（无同刻市场行序需要区分）。
        self.market_indices = tuple(
            index
            for index, event in enumerate(calendar.events)
            if event.kind is EventKind.MARKET
        )

    def process(self) -> None:
        state = self.state
        state.recorder.record_snapshot(0.0, state.pool, state.external_price, state.params)
        for hour in range(1, state.params.duration_hours + 1):
            index = self.market_indices[hour] if hour < len(self.market_indices) else 0
            self.hold(
                1.0,
                priority=_row_priority(MARKET_PRIORITY, index),
            )
            new_price = self.prices[hour]
            # 先按变动前的储备记录价格重估，再更新外部价。
            state.recorder.record_price_move(state.pool.reserve_a, state.external_price, new_price)
            state.external_price = new_price
            if state.scenario.arbitrage_enabled:
                # 每小时最多一笔；利润必须严格大于固定成本才会成交。
                execute_arbitrage(
                    state.pool,
                    state.recorder,
                    state.external_price,
                    state.params,
                )
            state.recorder.record_snapshot(
                float(hour), state.pool, state.external_price, state.params
            )


def build_simulation(
    scenario: Scenario,
    calendar: SeedInputs,
    params: SimulationParameters = DEFAULT_PARAMETERS,
    *,
    animate: bool = False,
) -> tuple[sim.Environment, _SimulationState, MetricsRecorder]:
    """构造尚未运行的 salabim 环境、共享状态与指标记录器。

    供演示动画复用同一套组件和日历；返回的 ``env`` 由调用方负责 ``run()``。
    构造本身不推进时间，因此不影响任何数值结果。
    """
    pool = LiquidityPool(
        reserve_a=params.initial_reserve_a,
        reserve_b=params.initial_reserve_b,
        shares=params.initial_shares,
        fee_rate=scenario.fee,
    )
    recorder = MetricsRecorder()
    state = _SimulationState(
        scenario=scenario,
        params=params,
        pool=pool,
        recorder=recorder,
        external_price=params.initial_external_price,
    )
    env = sim.Environment(trace=False, time_unit="hours", animate=animate)
    TradeArrivals(env=env, calendar=calendar, state=state)
    LpAddArrivals(env=env, calendar=calendar, state=state)
    LpRemoveArrivals(env=env, calendar=calendar, state=state)
    MarketTicker(env=env, calendar=calendar, state=state)
    return env, state, recorder


def run_once(
    scenario: Scenario,
    calendar: SeedInputs,
    params: SimulationParameters = DEFAULT_PARAMETERS,
    *,
    animate: bool = False,
) -> RunResult:
    """用四个 salabim 组件跑完一个预生成日历，返回指标与 169 条快照。

    ``animate`` 只打开 salabim 的可视化窗口，不改变事件顺序、随机流或任何
    数值结果；默认关闭，测试与批量运行不受影响。
    """
    env, state, recorder = build_simulation(
        scenario, calendar, params, animate=animate
    )
    env.run()
    return recorder.build_result(
        scenario, calendar.seed, calendar.run_id, state.pool, params
    )
