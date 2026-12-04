"""salabim 组件驱动、事件顺序、成交/拒绝、守恒与快照的行为测试。"""

import pytest

from defi_pool_simulator.amm import Direction, LiquidityPool
from defi_pool_simulator.calendar import EventKind, InputEvent, SeedInputs, build_calendar
from defi_pool_simulator.model import run_once
from defi_pool_simulator.parameters import FORMAL_SCENARIOS, SimulationParameters

S1 = FORMAL_SCENARIOS[0]
S2 = FORMAL_SCENARIOS[1]


def event(
    time: float,
    kind: EventKind,
    *,
    trade_class: int = 0,
    direction: int = 0,
    amount_a: float = 0.0,
    mix_class: int = 0,
    mix_amount_a: float = 0.0,
) -> InputEvent:
    return InputEvent(
        time=time,
        kind=kind,
        run_id=1,
        trade_class=trade_class,
        direction=direction,
        amount_a=amount_a,
        mix_class=mix_class,
        mix_amount_a=mix_amount_a,
    )


def synthetic_calendar(
    events: list[InputEvent],
    *,
    duration_hours: int = 1,
    prices: tuple[float, ...] | None = None,
) -> SeedInputs:
    path = prices or (2.0,) * (duration_hours + 1)
    ordered = tuple(sorted(events, key=lambda item: (item.time, item.kind.value)))
    return SeedInputs(
        seed=1,
        run_id=1,
        events=ordered,
        low_prices=path,
        high_prices=path,
    )


def test_same_timestamp_order_is_market_then_lp_then_trade() -> None:
    # LP 注入后池深翻倍，50000 A 的订单才低于 3% 滑点；若交易先于 LP 会被拒绝。
    calendar = synthetic_calendar(
        [
            event(1.0, EventKind.ADD, amount_a=1_000_000.0),
            event(1.0, EventKind.TRADE, trade_class=3, direction=1, amount_a=50_000.0),
        ]
    )

    result = run_once(S1, calendar, SimulationParameters(duration_hours=1))

    assert result["Success"] == 1
    assert result["SlipReject"] == 0
    # 市场快照先于 LP 与交易，所以 t=1 的快照仍是初始储备。
    assert result.snapshots.loc[1, "reserve_a"] == pytest.approx(1_000_000.0)
    assert result["ReserveA"] > 1_000_000.0
    assert result["Snapshots"] == 2


def test_unified_three_percent_tolerance_rejects_a_large_order() -> None:
    calendar = synthetic_calendar(
        [event(1.0, EventKind.TRADE, trade_class=3, direction=1, amount_a=49_000.0)]
    )

    result = run_once(S1, calendar, SimulationParameters(duration_hours=1))

    assert result["Arrivals"] == 1
    assert result["SlipReject"] == 1
    assert result["Success"] == 0
    assert result["ReserveA"] == pytest.approx(1_000_000.0)
    assert result["ReserveB"] == pytest.approx(2_000_000.0)


def test_slippage_exactly_at_tolerance_is_filled() -> None:
    amount = 49_000.0
    pool = LiquidityPool(1_000_000.0, 2_000_000.0, 100.0, S1.fee)
    boundary = pool.trade_quote(Direction.A_TO_B, amount).slippage
    calendar = synthetic_calendar(
        [event(1.0, EventKind.TRADE, trade_class=3, direction=1, amount_a=amount)]
    )

    accepted = run_once(S1, calendar, SimulationParameters(duration_hours=1, slippage_tolerance=boundary))
    rejected = run_once(
        S1,
        calendar,
        SimulationParameters(duration_hours=1, slippage_tolerance=boundary * (1.0 - 1e-12)),
    )

    assert accepted["Success"] == 1
    assert accepted["SlipReject"] == 0
    assert rejected["Success"] == 0
    assert rejected["SlipReject"] == 1


def test_small_order_fills_and_updates_volume_and_fee() -> None:
    calendar = synthetic_calendar(
        [event(1.0, EventKind.TRADE, trade_class=1, direction=1, amount_a=1_000.0)]
    )

    result = run_once(S1, calendar, SimulationParameters(duration_hours=1))

    assert result["Success"] == 1
    assert result["VolumeA"] == pytest.approx(1_000.0)
    assert result["ReserveA"] == pytest.approx(1_001_000.0)
    assert result["ReserveB"] < 2_000_000.0
    assert result["FeeB"] > 0.0


def test_b_to_a_order_consumes_a_and_records_nominal_volume_a() -> None:
    calendar = synthetic_calendar(
        [event(1.0, EventKind.TRADE, trade_class=1, direction=2, amount_a=1_000.0)]
    )

    result = run_once(S1, calendar, SimulationParameters(duration_hours=1))

    assert result["Success"] == 1
    assert result["VolumeA"] == pytest.approx(1_000.0)
    assert result["ReserveA"] < 1_000_000.0
    assert result["ReserveB"] > 2_000_000.0


def test_reserve_accounting_conserves_both_tokens() -> None:
    calendar = synthetic_calendar(
        [
            event(1.0, EventKind.ADD, amount_a=100_000.0),
            event(2.0, EventKind.TRADE, trade_class=1, direction=1, amount_a=1_000.0),
            event(2.0, EventKind.TRADE, trade_class=1, direction=2, amount_a=2_000.0),
            event(3.0, EventKind.REMOVE, amount_a=50_000.0),
        ],
        duration_hours=3,
    )

    result = run_once(S1, calendar, SimulationParameters(duration_hours=3))

    assert result["LPAdds"] == 1
    assert result["LPRemoves"] == 1
    assert result["Success"] == 2
    assert result["ReserveErrorA"] == pytest.approx(0.0, abs=1e-6)
    assert result["ReserveErrorB"] == pytest.approx(0.0, abs=1e-6)
    assert result["ReserveA"] == pytest.approx(
        1_000_000.0 + result["SwapNetA"] + result["LpInA"] - result["LpOutA"]
    )
    assert result["ReserveB"] == pytest.approx(
        2_000_000.0 + result["SwapNetB"] + result["LpInB"] - result["LpOutB"]
    )


def test_remove_liquidity_keeps_at_least_one_share() -> None:
    calendar = synthetic_calendar([event(1.0, EventKind.REMOVE, amount_a=10_000_000.0)])

    result = run_once(S1, calendar, SimulationParameters(duration_hours=1))

    assert result["LPRemoves"] == 1
    assert result["Shares"] == pytest.approx(1.0)
    assert result["LPShortfall"] > 0.0
    assert result["ReserveA"] == pytest.approx(10_000.0)
    assert result["ReserveB"] == pytest.approx(20_000.0)


def test_high_mix_scenario_uses_promoted_class_and_amount() -> None:
    calendar = synthetic_calendar(
        [
            event(
                1.0,
                EventKind.TRADE,
                trade_class=1,
                direction=1,
                amount_a=100.0,
                mix_class=3,
                mix_amount_a=12_000.0,
            )
        ]
    )

    baseline = run_once(S1, calendar, SimulationParameters(duration_hours=1))
    high_mix = run_once(S2, calendar, SimulationParameters(duration_hours=1))

    assert baseline["VolumeA"] == pytest.approx(100.0)
    assert high_mix["VolumeA"] == pytest.approx(12_000.0)
    assert baseline["Success"] == high_mix["Success"] == 1


def test_market_ticker_updates_external_price_and_records_169_snapshots() -> None:
    calendar = build_calendar(20261026)

    result = run_once(S1, calendar, SimulationParameters())

    assert result["Snapshots"] == 169
    assert result["QueueMean"] == 0.0
    assert result.snapshots["time_h"].tolist() == [float(hour) for hour in range(169)]
    assert result["ExternalPrice"] == pytest.approx(calendar.low_prices[-1])
    assert result.snapshots.loc[0, "external_price"] == pytest.approx(2.0)
    assert result["ReserveA"] == pytest.approx(result.snapshots.iloc[-1]["reserve_a"])
    assert result["PoolPrice"] == pytest.approx(result["ReserveB"] / result["ReserveA"])


def test_components_record_every_calendar_event() -> None:
    calendar = build_calendar(20261026)

    result = run_once(S1, calendar, SimulationParameters())

    assert result["Arrivals"] == 2_099
    assert result["RecordedEvents"] == (
        result["Snapshots"]
        + result["Arrivals"]
        + result["LPAdds"]
        + result["LPRemoves"]
        + result["LPSkipped"]
    )
    assert result["CompletedEvents"] == result["RecordedEvents"]
    assert result["FilledPath"] == result["Success"]
    assert result["ReserveFailurePath"] == result["StockReject"]
    assert result["SlippageFailurePath"] == result["SlipReject"]


def test_same_timestamp_lp_events_follow_calendar_row_order() -> None:
    """同刻 ADD 与 REMOVE 均属 LP 优先级，必须按 calendar.events 行序处理。"""
    add = event(1.0, EventKind.ADD, amount_a=1_000_000.0)
    remove = event(1.0, EventKind.REMOVE, amount_a=10_000_000.0)
    path = (2.0, 2.0)

    def calendar(events: list[InputEvent]) -> SeedInputs:
        return SeedInputs(
            seed=1,
            run_id=1,
            events=tuple(events),
            low_prices=path,
            high_prices=path,
        )

    added_first = run_once(
        S1,
        calendar([add, remove]),
        SimulationParameters(duration_hours=1),
    )
    removed_first = run_once(
        S1,
        calendar([remove, add]),
        SimulationParameters(duration_hours=1),
    )

    # ADD 先：储备先翻倍再撤到 1 份，最终储备按撤出后比例保留。
    assert added_first["Shares"] == pytest.approx(1.0)
    assert added_first["LPRemoves"] == 1
    assert added_first["ReserveA"] == pytest.approx(10_000.0)
    assert added_first["ReserveB"] == pytest.approx(20_000.0)

    # REMOVE 先：先撤到 1 份，再注入 1,000,000 A，份额与储备都不同。
    assert removed_first["Shares"] > 1.0
    assert removed_first["ReserveA"] == pytest.approx(1_010_000.0)
    assert removed_first.metrics != added_first.metrics


def test_same_calendar_reproduces_the_run() -> None:
    calendar = synthetic_calendar(
        [
            event(1.0, EventKind.ADD, amount_a=100_000.0),
            event(1.0, EventKind.TRADE, trade_class=2, direction=1, amount_a=5_000.0),
            event(2.0, EventKind.TRADE, trade_class=1, direction=2, amount_a=800.0),
        ],
        duration_hours=2,
    )
    params = SimulationParameters(duration_hours=2)

    first = run_once(S1, calendar, params)
    second = run_once(S1, calendar, params)

    assert first.metrics == second.metrics
    assert first.snapshots.equals(second.snapshots)
