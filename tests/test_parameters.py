"""日历种子集合、RunID 映射与方案网格的行为测试。"""

import pytest

from defi_pool_simulator.parameters import (
    CALENDAR_SEED_BASES,
    FORMAL_SCENARIOS,
    CalendarSet,
    SimulationParameters,
    seeds_for,
)


def test_calendar_seed_sets_cover_three_disjoint_blocks() -> None:
    common = seeds_for(CalendarSet.COMMON)
    python = seeds_for(CalendarSet.PYTHON_INDEPENDENT)
    simio = seeds_for(CalendarSet.SIMIO_INDEPENDENT)

    assert common == tuple(range(20261026, 20261026 + 30))
    assert python == tuple(range(20271026, 20271026 + 30))
    assert simio == tuple(range(20281026, 20281026 + 30))
    assert not set(common) & set(python)
    assert not set(common) & set(simio)
    assert not set(python) & set(simio)
    assert CALENDAR_SEED_BASES[CalendarSet.COMMON] == 20261026


def test_common_run_ids_skip_the_historical_boundary_calendar() -> None:
    params = SimulationParameters()

    run_ids = [params.run_id(seed, CalendarSet.COMMON) for seed in seeds_for(CalendarSet.COMMON)]

    assert run_ids == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, *range(12, 32)]


def test_independent_calendar_run_ids_stay_one_to_thirty() -> None:
    params = SimulationParameters()

    for calendar_set in (CalendarSet.PYTHON_INDEPENDENT, CalendarSet.SIMIO_INDEPENDENT):
        run_ids = [params.run_id(seed, calendar_set) for seed in seeds_for(calendar_set)]
        assert run_ids == list(range(1, 31))


def test_run_id_rejects_a_seed_from_another_calendar_set() -> None:
    params = SimulationParameters()

    with pytest.raises(ValueError, match="不属于"):
        params.run_id(20271026, CalendarSet.COMMON)
    with pytest.raises(ValueError, match="不属于"):
        params.run_id(20261026, CalendarSet.PYTHON_INDEPENDENT)


def test_formal_scenarios_are_the_complete_two_by_two_by_two_grid() -> None:
    grid = {(scenario.fee, scenario.sigma, scenario.mix_level) for scenario in FORMAL_SCENARIOS}

    assert len(FORMAL_SCENARIOS) == 8
    assert grid == {
        (fee, sigma, mix)
        for fee in (0.003, 0.005)
        for sigma in (0.02, 0.05)
        for mix in (0, 1)
    }
    assert all(scenario.arbitrage_enabled for scenario in FORMAL_SCENARIOS)
