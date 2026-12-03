"""中立输入日历：四张表、共享随机流、波动路径与高大单预处理。

基准日历严格按参考规范，用同一个 ``random.Random(seed)`` 依次生成到达
时间、规模、方向与低波动价格路径。任何额外抽样都会破坏共同日历口径，
因此高大单与高波动路径都只在基准事件之上做确定性预处理，不再消耗该流。

四张表共用 ``Time, RunID, Class, Direction, Amount, Price`` 列；交易表额外
携带高大单档 ``HighMixClass, HighMixAmount``，市场表额外携带 ``HighVolPrice``。
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from enum import StrEnum
from functools import lru_cache

import pandas as pd

from .parameters import (
    DEFAULT_PARAMETERS,
    CalendarSet,
    SimulationParameters,
    normalise_calendar_set,
)

TABLE_COLUMNS: tuple[str, ...] = ("Time", "RunID", "Class", "Direction", "Amount", "Price")
TRADE_COLUMNS: tuple[str, ...] = (*TABLE_COLUMNS, "HighMixClass", "HighMixAmount")
MARKET_COLUMNS: tuple[str, ...] = (*TABLE_COLUMNS, "HighVolPrice")

MIX_SEED_OFFSET = 500_000_000
MIX_DIRECTION_OFFSET = 10_000_000


class EventKind(StrEnum):
    """输入事件的类别。"""

    MARKET = "market"
    TRADE = "trade"
    ADD = "add"
    REMOVE = "remove"


# 同一时刻的固定处理顺序：市场 > LP > 普通交易（数值越小越先）。
EVENT_PRIORITY: dict[EventKind, int] = {
    EventKind.MARKET: 0,
    EventKind.ADD: 1,
    EventKind.REMOVE: 1,
    EventKind.TRADE: 2,
}


@dataclass(frozen=True, slots=True)
class InputEvent:
    """一条按时间推进的输入事件；价格路径随事件一起保存。"""

    time: float
    kind: EventKind
    run_id: int
    trade_class: int = 0
    direction: int = 0
    amount_a: float = 0.0
    price: float = 0.0
    mix_class: int = 0
    mix_amount_a: float = 0.0
    high_vol_price: float = 0.0


@dataclass(frozen=True, eq=False)
class SeedInputs:
    """一个种子的完整输入日历。"""

    seed: int
    run_id: int
    events: tuple[InputEvent, ...]
    low_prices: tuple[float, ...]
    high_prices: tuple[float, ...]
    calendar_set: CalendarSet = CalendarSet.COMMON
    trade_table: pd.DataFrame | None = field(default=None, repr=False, compare=False)
    add_table: pd.DataFrame | None = field(default=None, repr=False, compare=False)
    remove_table: pd.DataFrame | None = field(default=None, repr=False, compare=False)
    market_table: pd.DataFrame | None = field(default=None, repr=False, compare=False)

    def prices_for(self, sigma: float, params: SimulationParameters) -> tuple[float, ...]:
        """按方案的小时波动率选择低波动或高波动价格路径。"""
        if sigma == 0.0:
            return (params.initial_external_price,) * len(self.low_prices)
        if math.isclose(sigma, params.base_price_sigma, rel_tol=1e-12):
            return self.low_prices
        if math.isclose(sigma, params.high_price_sigma, rel_tol=1e-12):
            return self.high_prices
        raise ValueError(
            f"不支持的小时波动率 {sigma}；可用 0、{params.base_price_sigma} "
            f"或 {params.high_price_sigma}"
        )


@dataclass(slots=True)
class _Draft:
    """生成阶段的单条事件；高大单字段可变，便于原地预处理。"""

    time: float
    kind: EventKind
    trade_class: int = 0
    direction: int = 0
    amount_a: float = 0.0
    price: float = 0.0
    mix_class: int = 0
    mix_amount_a: float = 0.0


def _sample_trade_class(u: float, params: SimulationParameters) -> int:
    cumulative = 0.0
    for trade_class in params.trade_classes:
        cumulative += trade_class.probability
        if u < cumulative:
            return trade_class.code
    return params.trade_classes[-1].code


def _generate_base_events(
    seed: int, params: SimulationParameters
) -> tuple[list[_Draft], list[float]]:
    """严格按规范顺序消耗一根共享随机流，生成基准事件与低波动价格。"""
    rng = random.Random(seed)
    rates = (
        ("trade", params.trade_arrival_rate, EventKind.TRADE),
        ("add", params.lp_add_rate, EventKind.ADD),
        ("remove", params.lp_remove_rate, EventKind.REMOVE),
    )
    kind_by_name = {name: kind for name, _, kind in rates}
    rate_by_name = {name: rate for name, rate, _ in rates}
    # 调用顺序锁定为 trade, add, remove，然后才是市场路径的 gauss。
    next_time = {name: rng.expovariate(rate) for name, rate in rate_by_name.items()}
    next_time["market"] = 1.0

    price = params.initial_external_price
    low_prices = [price]
    drafts: list[_Draft] = [_Draft(time=0.0, kind=EventKind.MARKET, price=price)]

    while True:
        name = min(next_time, key=lambda item: next_time[item])
        time = next_time[name]
        if time > params.duration_hours:
            break

        if name == "market":
            price = max(1e-9, price * (1.0 + rng.gauss(0.0, params.base_price_sigma)))
            low_prices.append(price)
            drafts.append(_Draft(time=time, kind=EventKind.MARKET, price=price))
            next_time[name] = time + 1.0
            continue

        trade_class = direction = 0
        amount = 0.0
        if name == "trade":
            trade_class = _sample_trade_class(rng.random(), params)
            direction = 1 if rng.random() < 0.5 else 2
            spec = params.trade_class(trade_class)
            amount = float(rng.randint(spec.min_amount_a, spec.max_amount_a))
        elif name == "add":
            amount = float(rng.randint(*params.lp_add_amount_a))
        else:
            amount = float(rng.randint(*params.lp_remove_amount_a))

        drafts.append(
            _Draft(
                time=time,
                kind=kind_by_name[name],
                trade_class=trade_class,
                direction=direction,
                amount_a=amount,
            )
        )
        next_time[name] = time + rng.expovariate(rate_by_name[name])

    return drafts, low_prices


def _high_price_path(low_prices: list[float], params: SimulationParameters) -> list[float]:
    """把每个低波动小时冲击放大 2.5 倍，并沿高波动路径自身递推。"""
    high_prices = [params.initial_external_price]
    previous = params.initial_external_price
    for hour in range(1, len(low_prices)):
        shock = low_prices[hour] / low_prices[hour - 1] - 1.0
        previous = max(1e-9, previous * (1.0 + shock * params.high_vol_multiplier))
        high_prices.append(previous)
    return high_prices


def _rebalance(
    orders: list[_Draft], seed: int, direction: int, params: SimulationParameters
) -> None:
    """把一个方向的订单提升到大单档，并从其他订单扣回同一名义总量。

    传入的 ``orders`` 必须保持到达时间顺序：列表顺序参与 ``rng.sample``
    的取样以及整数余数的逐笔分摊，因此不能重排。
    """
    rng = random.Random(seed + MIX_SEED_OFFSET + MIX_DIRECTION_OFFSET * direction)
    large_target = round(len(orders) * params.high_mix_target)
    existing_large = sum(order.trade_class == 3 for order in orders)
    needed = max(0, large_target - existing_large)
    small_orders = [order for order in orders if order.trade_class == 1]
    if needed > len(small_orders):
        raise ValueError(f"种子 {seed} 方向 {direction} 的小额订单不足以提升 {needed} 笔大单")

    promoted = rng.sample(small_orders, needed)
    for order in orders:
        order.mix_class = order.trade_class
        order.mix_amount_a = int(order.amount_a)
    for order in promoted:
        order.mix_class = 3
        order.mix_amount_a = rng.randint(*params.high_mix_amount_a)

    gap = sum(order.mix_amount_a - int(order.amount_a) for order in promoted)
    donors = [order for order in orders if order.trade_class == order.mix_class]

    def lower_bound(order: _Draft) -> int:
        return params.trade_class(order.mix_class).min_amount_a

    capacity = sum(order.mix_amount_a - lower_bound(order) for order in donors)
    taken = 0
    for order in donors:
        headroom = order.mix_amount_a - lower_bound(order)
        debit = gap * headroom // max(capacity, 1)
        order.mix_amount_a -= debit
        taken += debit
    remainder = gap - taken
    for order in donors:
        if remainder and order.mix_amount_a > lower_bound(order):
            order.mix_amount_a -= 1
            remainder -= 1

    if sum(order.mix_amount_a for order in orders) != sum(
        int(order.amount_a) for order in orders
    ):
        raise ValueError(f"种子 {seed} 方向 {direction} 的高大单名义总量未能守恒")


def _trade_table(drafts: list[_Draft], run_id: int) -> pd.DataFrame:
    rows = [
        {
            "Time": draft.time,
            "RunID": run_id,
            "Class": draft.trade_class,
            "Direction": draft.direction,
            "Amount": int(draft.amount_a),
            "Price": 0.0,
            "HighMixClass": draft.mix_class,
            "HighMixAmount": draft.mix_amount_a,
        }
        for draft in sorted(drafts, key=lambda item: item.time)
    ]
    return pd.DataFrame(rows, columns=list(TRADE_COLUMNS))


def _lp_table(drafts: list[_Draft], run_id: int) -> pd.DataFrame:
    rows = [
        {
            "Time": draft.time,
            "RunID": run_id,
            "Class": 0,
            "Direction": 0,
            "Amount": int(draft.amount_a),
            "Price": 0.0,
        }
        for draft in sorted(drafts, key=lambda item: item.time)
    ]
    return pd.DataFrame(rows, columns=list(TABLE_COLUMNS))


def _market_table(
    drafts: list[_Draft], run_id: int, high_prices: list[float]
) -> pd.DataFrame:
    rows = [
        {
            "Time": draft.time,
            "RunID": run_id,
            "Class": 0,
            "Direction": 0,
            "Amount": 0,
            "Price": draft.price,
            "HighVolPrice": high_prices[int(round(draft.time))],
        }
        for draft in sorted(drafts, key=lambda item: item.time)
    ]
    return pd.DataFrame(rows, columns=list(MARKET_COLUMNS))


def _event_sort_key(event: _Draft) -> tuple[float, int]:
    return event.time, EVENT_PRIORITY[event.kind]


@lru_cache(maxsize=128)
def _build_calendar_cached(
    seed: int,
    calendar_set: CalendarSet,
    params: SimulationParameters,
) -> SeedInputs:
    run_id = params.run_id(seed, calendar_set)
    drafts, low_prices = _generate_base_events(seed, params)

    trades = sorted(
        (draft for draft in drafts if draft.kind is EventKind.TRADE),
        key=lambda item: item.time,
    )
    for direction in (1, 2):
        _rebalance(
            [draft for draft in trades if draft.direction == direction],
            seed,
            direction,
            params,
        )

    high_prices = _high_price_path(low_prices, params)
    ordered = sorted(drafts, key=_event_sort_key)

    def high_price_for(time: float) -> float:
        return high_prices[int(round(time))]

    events = tuple(
        InputEvent(
            time=draft.time,
            kind=draft.kind,
            run_id=run_id,
            trade_class=draft.trade_class,
            direction=draft.direction,
            amount_a=draft.amount_a,
            price=draft.price,
            mix_class=draft.mix_class or draft.trade_class,
            mix_amount_a=draft.mix_amount_a or draft.amount_a,
            high_vol_price=(
                high_price_for(draft.time) if draft.kind is EventKind.MARKET else 0.0
            ),
        )
        for draft in ordered
    )

    trade_drafts = [draft for draft in drafts if draft.kind is EventKind.TRADE]
    add_drafts = [draft for draft in drafts if draft.kind is EventKind.ADD]
    remove_drafts = [draft for draft in drafts if draft.kind is EventKind.REMOVE]
    market_drafts = [draft for draft in drafts if draft.kind is EventKind.MARKET]

    return SeedInputs(
        seed=seed,
        run_id=run_id,
        events=events,
        low_prices=tuple(low_prices),
        high_prices=tuple(high_prices),
        calendar_set=calendar_set,
        trade_table=_trade_table(trade_drafts, run_id),
        add_table=_lp_table(add_drafts, run_id),
        remove_table=_lp_table(remove_drafts, run_id),
        market_table=_market_table(market_drafts, run_id, high_prices),
    )


def build_calendar(
    seed: int,
    calendar_set: CalendarSet | str = CalendarSet.COMMON,
    params: SimulationParameters = DEFAULT_PARAMETERS,
) -> SeedInputs:
    """生成并缓存一个种子的四张输入表与两条价格路径。

    同一 ``(seed, calendar_set, params)`` 返回同一对象，可复现。
    """
    normalised = normalise_calendar_set(calendar_set)
    return _build_calendar_cached(seed, normalised, params)
