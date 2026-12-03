"""输入日历的共享随机流、四张表契约、波动路径与高大单不变量。"""

import pytest

from defi_pool_simulator.calendar import EventKind, build_calendar
from defi_pool_simulator.parameters import (
    DEFAULT_PARAMETERS,
    SEEDS_PER_SET,
    CalendarSet,
    seeds_for,
)

TABLE_COLUMNS = ["Time", "RunID", "Class", "Direction", "Amount", "Price"]
TRADE_COLUMNS = [*TABLE_COLUMNS, "HighMixClass", "HighMixAmount"]
MARKET_COLUMNS = [*TABLE_COLUMNS, "HighVolPrice"]


def _trades(calendar):
    return [event for event in calendar.events if event.kind is EventKind.TRADE]


def test_reference_calendar_locks_the_shared_random_stream() -> None:
    calendar = build_calendar(20261026)

    trades = _trades(calendar)
    assert len(trades) == 2_099
    assert [sum(event.trade_class == code for event in trades) for code in (1, 2, 3)] == [
        1_266,
        637,
        196,
    ]
    assert sum(event.amount_a for event in trades) == 10_194_721
    assert sum(event.kind is EventKind.ADD for event in calendar.events) == 86
    assert sum(event.kind is EventKind.REMOVE for event in calendar.events) == 63
    assert len(calendar.low_prices) == 169
    assert calendar.low_prices[-1] == pytest.approx(2.666949405765616)
    assert calendar.run_id == 1
    assert calendar.calendar_set is CalendarSet.COMMON


def test_four_tables_follow_the_input_contract() -> None:
    calendar = build_calendar(20261026)

    assert list(calendar.trade_table.columns) == TRADE_COLUMNS
    assert list(calendar.add_table.columns) == TABLE_COLUMNS
    assert list(calendar.remove_table.columns) == TABLE_COLUMNS
    assert list(calendar.market_table.columns) == MARKET_COLUMNS

    assert len(calendar.trade_table) == 2_099
    assert len(calendar.add_table) == 86
    assert len(calendar.remove_table) == 63
    assert len(calendar.market_table) == 169

    market = calendar.market_table
    assert market["Time"].tolist() == [float(hour) for hour in range(169)]
    assert (market[["Class", "Direction", "Amount"]] == 0).all().all()
    assert (calendar.trade_table["Price"] == 0).all()
    assert (calendar.add_table[["Class", "Direction", "Price"]] == 0).all().all()
    assert (calendar.remove_table[["Class", "Direction", "Price"]] == 0).all().all()
    assert (market["RunID"] == 1).all()
    assert (calendar.trade_table["RunID"] == 1).all()


def test_high_volatility_path_scales_each_hourly_shock_by_2_5() -> None:
    calendar = build_calendar(20261026)
    market = calendar.market_table

    for hour in range(1, 169):
        low_shock = market["Price"][hour] / market["Price"][hour - 1] - 1.0
        high_shock = market["HighVolPrice"][hour] / market["HighVolPrice"][hour - 1] - 1.0
        assert high_shock == pytest.approx(2.5 * low_shock, rel=1e-12, abs=1e-15)
    assert market["HighVolPrice"][0] == pytest.approx(2.0)
    assert market["Price"][0] == pytest.approx(2.0)


def test_high_mix_preserves_direction_count_and_nominal_a_volume() -> None:
    for seed in seeds_for(CalendarSet.COMMON)[:5]:
        calendar = build_calendar(seed)
        trades = _trades(calendar)
        for direction in (1, 2):
            group = [event for event in trades if event.direction == direction]
            assert sum(event.mix_amount_a for event in group) == sum(
                event.amount_a for event in group
            )
            large = sum(event.mix_class == 3 for event in group)
            assert large == round(len(group) * DEFAULT_PARAMETERS.high_mix_target)
            for event in group:
                assert event.trade_class == event.mix_class or event.mix_class == 3
                spec = DEFAULT_PARAMETERS.trade_class(event.mix_class)
                assert spec.min_amount_a <= event.mix_amount_a <= spec.max_amount_a


def test_same_seed_and_calendar_set_are_reproducible() -> None:
    first = build_calendar(20261026, CalendarSet.COMMON)
    second = build_calendar(20261026, CalendarSet.COMMON)

    assert first.events == second.events
    assert first.low_prices == second.low_prices
    assert first.high_prices == second.high_prices
    assert first.trade_table.equals(second.trade_table)
    assert first.market_table.equals(second.market_table)


def test_independent_calendar_sets_build_with_their_own_run_ids() -> None:
    python_calendar = build_calendar(20271026, CalendarSet.PYTHON_INDEPENDENT)
    simio_calendar = build_calendar(20281026, CalendarSet.SIMIO_INDEPENDENT)

    assert python_calendar.seed == 20271026
    assert python_calendar.run_id == 1
    assert simio_calendar.seed == 20281026
    assert simio_calendar.run_id == 1
    assert len(python_calendar.trade_table) > 0
    assert len(simio_calendar.trade_table) > 0
    assert python_calendar.trade_table["Amount"].tolist() != (
        simio_calendar.trade_table["Amount"].tolist()
    )
    assert len(seeds_for(CalendarSet.PYTHON_INDEPENDENT)) == SEEDS_PER_SET


def test_build_calendar_rejects_a_seed_outside_the_requested_set() -> None:
    with pytest.raises(ValueError, match="不属于"):
        build_calendar(20261026, CalendarSet.PYTHON_INDEPENDENT)
