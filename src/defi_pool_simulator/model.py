"""salabim 离散事件组件：按预生成日历推进四个事件源。

组件内部不抽样：交易、LP 添加、LP 移除与市场时钟都从 ``SeedInputs``
读取预生成事件，只用 ``hold(till=..., priority=...)`` 推进时间。同一时刻
固定顺序为市场（0）> LP（1）> 普通交易（2），处理时长为 0，无等待队列。

T1 不含每小时套利；``MarketTicker`` 保留套利插入点，由 T2 扩展。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

import salabim as sim

from .amm import Direction, LiquidityPool
from .calendar import EventKind, SeedInputs
from .metrics import MetricsRecorder, RunResult
from .parameters import DEFAULT_PARAMETERS, Scenario, SimulationParameters

MARKET_PRIORITY = 0
LP_PRIORITY = 1
TRADE_PRIORITY = 2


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
    recorder.record_normal_fill(direction, amount_a, quote, delta_a, delta_b)
    return OrderOutcome.FILLED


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
            event for event in calendar.events if event.kind is EventKind.TRADE
        )

    def process(self) -> None:
        for event in self.events:
            self.hold(event.time - self.env.now(), priority=TRADE_PRIORITY)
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
        self.events = tuple(event for event in calendar.events if event.kind is EventKind.ADD)

    def process(self) -> None:
        for event in self.events:
            self.hold(event.time - self.env.now(), priority=LP_PRIORITY)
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
            event for event in calendar.events if event.kind is EventKind.REMOVE
        )

    def process(self) -> None:
        for event in self.events:
            self.hold(event.time - self.env.now(), priority=LP_PRIORITY)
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

    def process(self) -> None:
        state = self.state
        state.recorder.record_snapshot(0.0, state.pool, state.external_price, state.params)
        for hour in range(1, state.params.duration_hours + 1):
            self.hold(1.0, priority=MARKET_PRIORITY)
            state.external_price = self.prices[hour]
            # T2 将在这里于价格更新后、快照前执行每小时套利。
            state.recorder.record_snapshot(
                float(hour), state.pool, state.external_price, state.params
            )


def run_once(
    scenario: Scenario,
    calendar: SeedInputs,
    params: SimulationParameters = DEFAULT_PARAMETERS,
) -> RunResult:
    """用四个 salabim 组件跑完一个预生成日历，返回指标与 169 条快照。"""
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
    env = sim.Environment(trace=False, time_unit="hours")
    TradeArrivals(env=env, calendar=calendar, state=state)
    LpAddArrivals(env=env, calendar=calendar, state=state)
    LpRemoveArrivals(env=env, calendar=calendar, state=state)
    MarketTicker(env=env, calendar=calendar, state=state)
    env.run()
    return recorder.build_result(scenario, calendar.seed, calendar.run_id, pool, params)
