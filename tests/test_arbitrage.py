"""每小时套利：最优报价、固定成本门槛、市场时钟插入与指标累计。"""

import pytest

from defi_pool_simulator.amm import Direction, LiquidityPool
from defi_pool_simulator.calendar import EventKind, InputEvent, SeedInputs
from defi_pool_simulator.metrics import MetricsRecorder
from defi_pool_simulator.model import execute_arbitrage, run_once
from defi_pool_simulator.parameters import (
    FORMAL_SCENARIOS,
    SCENARIOS_BY_NAME,
    SimulationParameters,
)

S1 = FORMAL_SCENARIOS[0]
ARB_OFF_S1 = SCENARIOS_BY_NAME["ArbOffS1"]


def event(
    time: float,
    kind: EventKind,
    *,
    trade_class: int = 0,
    direction: int = 0,
    amount_a: float = 0.0,
) -> InputEvent:
    return InputEvent(
        time=time,
        kind=kind,
        run_id=1,
        trade_class=trade_class,
        direction=direction,
        amount_a=amount_a,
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


def make_pool(fee_rate: float = 0.003) -> LiquidityPool:
    return LiquidityPool(
        reserve_a=1_000_000.0,
        reserve_b=2_000_000.0,
        shares=100.0,
        fee_rate=fee_rate,
    )


def test_arbitrage_quote_is_none_when_pool_price_matches_external_price() -> None:
    pool = make_pool()

    assert pool.arbitrage_quote(2.0) is None


def test_arbitrage_quote_buys_a_when_external_price_is_higher() -> None:
    pool = make_pool()

    quote = pool.arbitrage_quote(2.2)

    assert quote is not None
    assert quote.direction is Direction.B_TO_A
    # 工作示例：u = (sqrt(g*x*y*p) - y) / g，out = x*e/(y+e)，profit = p*out - u。
    assert quote.amount_in == pytest.approx(94_753.16592728543)
    assert quote.amount_out == pytest.approx(45_103.99086828518)
    assert quote.fee == pytest.approx(0.003 * 94_753.16592728543)
    assert quote.profit_b == pytest.approx(4_475.613982941984)


def test_arbitrage_quote_sells_a_when_external_price_is_lower() -> None:
    pool = make_pool()

    quote = pool.arbitrage_quote(1.8)

    assert quote is not None
    assert quote.direction is Direction.A_TO_B
    assert quote.amount_in == pytest.approx(52_668.231617983474)
    assert quote.amount_out == pytest.approx(99_780.93434139073)
    assert quote.profit_b == pytest.approx(4_978.11742902048)


@pytest.mark.parametrize("external_price", [1.8, 2.2])
def test_arbitrage_quote_narrows_the_price_gap_when_applied(external_price: float) -> None:
    pool = make_pool()
    gap_before = abs(pool.spot_price - external_price)

    quote = pool.arbitrage_quote(external_price)
    assert quote is not None

    if quote.direction is Direction.A_TO_B:
        pool.apply(quote.amount_in, -quote.amount_out)
    else:
        pool.apply(-quote.amount_out, quote.amount_in)

    assert abs(pool.spot_price - external_price) < gap_before


def test_execute_arbitrage_skips_when_profit_does_not_clear_the_fixed_cost() -> None:
    pool = make_pool()
    recorder = MetricsRecorder()
    before = (pool.reserve_a, pool.reserve_b)

    # p=2.01 时最优套利毛利润约 1.97 B，低于 25 B 固定成本。
    quote = execute_arbitrage(pool, recorder, 2.01, SimulationParameters())

    assert quote is None
    assert (pool.reserve_a, pool.reserve_b) == before
    assert recorder.metrics["ArbTrades"] == 0


def test_execute_arbitrage_applies_profitable_trade_and_records_net_profit() -> None:
    pool = make_pool()
    recorder = MetricsRecorder()

    quote = execute_arbitrage(pool, recorder, 2.2, SimulationParameters())

    assert quote is not None
    assert quote.direction is Direction.B_TO_A
    assert pool.reserve_a == pytest.approx(1_000_000.0 - 45_103.99086828518)
    assert pool.reserve_b == pytest.approx(2_000_000.0 + 94_753.16592728543)
    assert recorder.metrics["ArbTrades"] == 1
    assert recorder.metrics["ArbNetProfitB"] == pytest.approx(4_475.613982941984 - 25.0)
    assert recorder.metrics["ArbGapNarrowed"] == 1
    assert recorder.metrics["ArbFeeMarketB"] == pytest.approx(
        0.003 * 94_753.16592728543
    )
    assert recorder.metrics["SwapNetA"] == pytest.approx(-45_103.99086828518)
    assert recorder.metrics["SwapNetB"] == pytest.approx(94_753.16592728543)
    # 套利不计入普通订单的成功数、成交量与历史 FeeB。
    assert recorder.metrics["Success"] == 0
    assert recorder.metrics["VolumeA"] == 0
    assert recorder.metrics["FeeB"] == 0


def test_execute_arbitrage_does_not_apply_the_normal_slippage_tolerance() -> None:
    pool = make_pool()
    recorder = MetricsRecorder()

    quote = execute_arbitrage(
        pool, recorder, 2.2, SimulationParameters(slippage_tolerance=1e-12)
    )

    assert quote is not None
    assert recorder.metrics["ArbTrades"] == 1
    assert recorder.metrics["SlipReject"] == 0


# ---------- MarketTicker 集成 ----------


def test_t0_records_only_the_initial_snapshot_without_arbitrage() -> None:
    calendar = synthetic_calendar([], duration_hours=1, prices=(2.5, 2.5))
    params = SimulationParameters(duration_hours=1, initial_external_price=2.5)

    result = run_once(S1, calendar, params)

    initial = result.snapshots.loc[0]
    assert initial["external_price"] == pytest.approx(2.5)
    assert initial["pool_price"] == pytest.approx(2.0)
    assert initial["arb_trades"] == 0
    # t=1 外部价仍为 2.5，此时才执行套利。
    assert result.snapshots.loc[1, "arb_trades"] == 1


def test_market_ticker_executes_at_most_one_arbitrage_per_hour() -> None:
    calendar = synthetic_calendar(
        [], duration_hours=4, prices=(2.0, 2.5, 2.0, 2.5, 2.0)
    )

    result = run_once(S1, calendar, SimulationParameters(duration_hours=4))

    arb_counts = result.snapshots["arb_trades"].tolist()
    increments = [after - before for before, after in zip(arb_counts, arb_counts[1:], strict=False)]
    assert all(increment in (0.0, 1.0) for increment in increments)
    assert result["ArbTrades"] <= 4
    assert result["ArbTrades"] >= 1


def test_disabled_arbitrage_leaves_normal_fills_unchanged_on_flat_prices() -> None:
    calendar = synthetic_calendar(
        [event(1.0, EventKind.TRADE, trade_class=1, direction=1, amount_a=1_000.0)],
        duration_hours=2,
        prices=(2.0, 2.0, 2.0),
    )
    params = SimulationParameters(duration_hours=2)

    enabled = run_once(S1, calendar, params)
    disabled = run_once(ARB_OFF_S1, calendar, params)

    assert enabled["ArbTrades"] == 0
    assert disabled["ArbTrades"] == 0
    for metric in ("Success", "VolumeA", "ReserveA", "ReserveB", "FeeB"):
        assert enabled[metric] == pytest.approx(disabled[metric])


def test_disabled_arbitrage_never_trades_on_a_price_jump() -> None:
    calendar = synthetic_calendar([], duration_hours=1, prices=(2.0, 2.5))

    result = run_once(ARB_OFF_S1, calendar, SimulationParameters(duration_hours=1))

    assert result["ArbTrades"] == 0
    assert result["ReserveA"] == pytest.approx(1_000_000.0)
    assert result["ReserveB"] == pytest.approx(2_000_000.0)


def test_normal_order_after_arbitrage_uses_the_new_pool_quote() -> None:
    calendar = synthetic_calendar(
        [event(2.0, EventKind.TRADE, trade_class=1, direction=1, amount_a=1_000.0)],
        duration_hours=2,
        prices=(2.0, 2.5, 2.5),
    )
    params = SimulationParameters(duration_hours=2)

    enabled = run_once(S1, calendar, params)
    disabled = run_once(ARB_OFF_S1, calendar, params)

    assert enabled["ArbTrades"] == 1
    assert disabled["ArbTrades"] == 0

    # t=1 时套利把 B→A 方向的价格推向 2.5：A 储备减少、B 储备增加。
    assert enabled.snapshots.loc[1, "reserve_a"] < disabled.snapshots.loc[1, "reserve_a"]
    assert enabled.snapshots.loc[1, "reserve_b"] > disabled.snapshots.loc[1, "reserve_b"]
    assert enabled.snapshots.loc[1, "pool_price"] > disabled.snapshots.loc[1, "pool_price"]

    # t=2 无新价格冲击，套利机会已消失，快照储备不变。
    assert enabled.snapshots.loc[2, "reserve_a"] == pytest.approx(
        enabled.snapshots.loc[1, "reserve_a"]
    )
    assert enabled.snapshots.loc[2, "reserve_b"] == pytest.approx(
        enabled.snapshots.loc[1, "reserve_b"]
    )

    # 同一笔 1000 A 的普通订单按套利后的新报价成交：A 增量相同，但 B 流出更多。
    assert enabled["Success"] == disabled["Success"] == 1
    assert enabled["VolumeA"] == disabled["VolumeA"] == pytest.approx(1_000.0)
    assert enabled["ReserveA"] == pytest.approx(
        enabled.snapshots.loc[2, "reserve_a"] + 1_000.0
    )
    enabled_b_out = enabled.snapshots.loc[2, "reserve_b"] - enabled["ReserveB"]
    disabled_b_out = disabled.snapshots.loc[2, "reserve_b"] - disabled["ReserveB"]
    assert enabled_b_out > disabled_b_out
