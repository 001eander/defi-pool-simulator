"""T3：67 项指标契约、固定份额对照、无常损失与会计恒等式。"""

import math
from pathlib import Path

import pandas as pd
import pytest

from defi_pool_simulator.calendar import EventKind, InputEvent, SeedInputs
from defi_pool_simulator.metrics import METRIC_COLUMNS
from defi_pool_simulator.model import run_once
from defi_pool_simulator.parameters import (
    FORMAL_SCENARIOS,
    SCENARIOS_BY_NAME,
    SimulationParameters,
)

ARCHIVE = (
    Path(__file__).resolve().parents[1]
    / "simio"
    / "results"
    / "revised"
    / "Simio逐次运行结果.csv"
)

S1 = FORMAL_SCENARIOS[0]
ARB_OFF_S1 = SCENARIOS_BY_NAME["ArbOffS1"]


def _require_archive() -> pd.DataFrame:
    if not ARCHIVE.exists():
        pytest.skip(f"缺少 Simio 归档结果：{ARCHIVE}")
    return pd.read_csv(ARCHIVE)


def _cells_close(
    actual: float, expected: float, *, rel: float = 1e-9, abs_: float = 1e-6
) -> bool:
    return abs(actual - expected) <= max(abs_, rel * abs(expected))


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


# ---------- 67 列契约 ----------


def test_metric_columns_are_the_simio_archive_metric_header_in_order() -> None:
    archive = _require_archive()

    assert len(METRIC_COLUMNS) == 67
    assert len(set(METRIC_COLUMNS)) == 67
    header = archive.columns.tolist()
    assert header[:7] == [
        "scenario",
        "seed",
        "input_id",
        "fee",
        "sigma",
        "mix_level",
        "arbitrage_enabled",
    ]
    assert list(METRIC_COLUMNS) == header[7:]


# ---------- 标准无常损失 ----------


def test_standard_impermanent_loss_uses_initial_hold_versus_ideal_pool() -> None:
    final_price = 2.5
    params = SimulationParameters(duration_hours=1)
    result = run_once(
        ARB_OFF_S1,
        synthetic_calendar([], duration_hours=1, prices=(2.0, final_price)),
        params,
    )

    hold_initial = final_price * params.initial_reserve_a + params.initial_reserve_b
    ideal_pool = 2.0 * math.sqrt(
        params.initial_reserve_a * params.initial_reserve_b * final_price
    )
    expected_loss = max(0.0, hold_initial - ideal_pool)

    assert result["ExternalPrice"] == pytest.approx(final_price)
    assert result["HoldInitialB"] == pytest.approx(hold_initial)
    assert result["IdealPoolB"] == pytest.approx(ideal_pool)
    assert result["LossB"] == pytest.approx(expected_loss)
    assert result["TheoryIL"] == pytest.approx(expected_loss / hold_initial)


def test_impermanent_loss_is_zero_on_a_flat_price_path() -> None:
    result = run_once(
        ARB_OFF_S1,
        synthetic_calendar([], duration_hours=2, prices=(2.0, 2.0, 2.0)),
        SimulationParameters(duration_hours=2),
    )

    assert result["LossB"] == 0.0
    assert result["TheoryIL"] == 0.0
    assert result["HoldInitialB"] == pytest.approx(4_000_000.0)
    assert result["IdealPoolB"] == pytest.approx(4_000_000.0)


# ---------- 固定 1 份对照 ----------


def test_fixed_one_share_passive_investor_keeps_at_least_one_share() -> None:
    params = SimulationParameters(duration_hours=1)
    calendar = synthetic_calendar(
        [event(1.0, EventKind.REMOVE, amount_a=10_000_000.0)],
        duration_hours=1,
        prices=(2.0, 2.5),
    )

    result = run_once(ARB_OFF_S1, calendar, params)

    hold_initial = 2.5 * params.initial_reserve_a + params.initial_reserve_b
    assert result["Shares"] == pytest.approx(1.0)
    assert result["PassiveShareB"] == pytest.approx(result["PoolValueB"])
    assert result["PassiveHoldB"] == pytest.approx(hold_initial / 100.0)
    assert result["PassiveHoldShortfallB"] == pytest.approx(
        result["PassiveHoldB"] - result["PassiveShareB"]
    )
    assert result["PassiveVsHoldPct"] == pytest.approx(
        100.0 * (result["PassiveShareB"] / result["PassiveHoldB"] - 1.0)
    )
    assert result["PassivePnlB"] == pytest.approx(result["PassiveShareB"] - 40_000.0)


def test_passive_investor_matches_hold_when_the_pool_is_undisturbed() -> None:
    final_price = 2.5
    result = run_once(
        ARB_OFF_S1,
        synthetic_calendar([], duration_hours=1, prices=(2.0, final_price)),
        SimulationParameters(duration_hours=1),
    )

    assert result["PassiveShareB"] == pytest.approx(result["PassiveHoldB"])
    assert result["PassiveHoldShortfallB"] == pytest.approx(0.0, abs=1e-9)
    assert result["PassiveVsHoldPct"] == pytest.approx(0.0, abs=1e-9)
    assert result["PassivePnlB"] == pytest.approx(
        result["PassiveShareB"] - 40_000.0
    )


# ---------- 手续费与价格重估分项 ----------


def test_price_revaluation_is_recorded_before_the_external_price_move() -> None:
    result = run_once(
        ARB_OFF_S1,
        synthetic_calendar([], duration_hours=1, prices=(2.0, 2.5)),
        SimulationParameters(duration_hours=1),
    )

    # 无成交时储备保持 1,000,000 A；价格从 2.0 升至 2.5。
    assert result["PriceRevaluationB"] == pytest.approx(1_000_000.0 * (2.5 - 2.0))


def test_customer_and_arbitrage_fee_split_sums_to_market_fee() -> None:
    result = run_once(
        S1,
        synthetic_calendar(
            [event(2.0, EventKind.TRADE, trade_class=1, direction=1, amount_a=1_000.0)],
            duration_hours=2,
            prices=(2.0, 2.5, 2.5),
        ),
        SimulationParameters(duration_hours=2),
    )

    assert result["CustomerFeeMarketB"] > 0.0
    assert result["ArbFeeMarketB"] > 0.0
    assert result["MarketFeeB"] == pytest.approx(
        result["CustomerFeeMarketB"] + result["ArbFeeMarketB"]
    )
    # 普通成交的资金账进入 SwapNet/FeeToken，套利也并入同一对指标。
    assert result["FeeTokenA"] > 0.0
    assert result["SwapNonFeeValueB"] != 0.0


# ---------- 会计恒等式 ----------


def test_accounting_identities_hold_on_a_full_calendar() -> None:
    from defi_pool_simulator.calendar import build_calendar

    params = SimulationParameters()
    result = run_once(S1, build_calendar(20261026), params)

    assert result["Snapshots"] == 169
    assert result["QueueMean"] == 0.0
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
    assert abs(result["ReserveErrorA"]) <= 1e-6
    assert abs(result["ReserveErrorB"]) <= 1e-6
    assert abs(result["AccountingErrorB"]) <= 1e-6
    assert result["LPNetIncomeB"] == pytest.approx(
        result["PriceRevaluationB"] + result["SwapNonFeeValueB"] + result["MarketFeeB"],
        abs=1e-6,
    )


# ---------- 端到端对齐 ----------


def test_s1_seed_20261026_matches_the_simio_archive_row() -> None:
    archive = _require_archive()
    expected = archive[(archive["scenario"] == "S1") & (archive["seed"] == 20261026)]
    assert len(expected) == 1
    expected = expected.iloc[0]

    from defi_pool_simulator.calendar import build_calendar

    result = run_once(S1, build_calendar(20261026), SimulationParameters())

    mismatches = [
        (metric, result[metric], float(expected[metric]))
        for metric in METRIC_COLUMNS
        if not _cells_close(result[metric], float(expected[metric]))
    ]
    assert mismatches == []
    assert {
        "Arrivals": result["Arrivals"],
        "Success": result["Success"],
        "VolumeA": result["VolumeA"],
        "MarketFeeB": result["MarketFeeB"],
        "LPNetIncomeB": result["LPNetIncomeB"],
        "PassiveVsHoldPct": result["PassiveVsHoldPct"],
        "ArbTrades": result["ArbTrades"],
        "ReserveA": result["ReserveA"],
    } == pytest.approx(
        {
            "Arrivals": 2_099.0,
            "Success": 2_051.0,
            "VolumeA": 8_252_892.0,
            "MarketFeeB": 95_944.76549206174,
            "LPNetIncomeB": 1_098_899.7988156602,
            "PassiveVsHoldPct": 0.037783117942713496,
            "ArbTrades": 144.0,
            "ReserveA": 3_207_641.333590061,
        }
    )


@pytest.mark.alignment
def test_all_246_archive_rows_match_cell_by_cell() -> None:
    archive = _require_archive()
    assert len(METRIC_COLUMNS) == 67

    from defi_pool_simulator.calendar import build_calendar
    from defi_pool_simulator.parameters import SCENARIOS_BY_NAME

    params = SimulationParameters()
    calendars: dict[int, object] = {}
    mismatches: list[str] = []
    compared_rows = 0
    for scenario_name, group in archive.groupby("scenario", sort=False):
        scenario = SCENARIOS_BY_NAME[str(scenario_name)]
        for _, expected in group.iterrows():
            seed = int(expected["seed"])
            if seed not in calendars:
                calendars[seed] = build_calendar(seed)
            result = run_once(scenario, calendars[seed], params)
            compared_rows += 1
            for metric in METRIC_COLUMNS:
                actual = result[metric]
                reference = float(expected[metric])
                if not _cells_close(actual, reference):
                    mismatches.append(
                        f"{scenario_name}/{seed}/{metric}: "
                        f"{actual!r} != {reference!r}"
                    )

    assert compared_rows == 246
    assert len(mismatches) == 0, "\n".join(mismatches[:20])
