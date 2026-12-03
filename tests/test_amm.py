"""恒定乘积池的报价、滑点、份额与 LP 资金进出测试。"""

import math

import pytest

from defi_pool_simulator.amm import Direction, LiquidityPool, impermanent_loss_pct


def make_pool(fee_rate: float = 0.003) -> LiquidityPool:
    return LiquidityPool(
        reserve_a=1_000_000.0,
        reserve_b=2_000_000.0,
        shares=100.0,
        fee_rate=fee_rate,
    )


def test_a_to_b_quote_follows_constant_product_with_fee() -> None:
    pool = make_pool()

    quote = pool.trade_quote(Direction.A_TO_B, 10_000.0)

    fee = 10_000.0 * 0.003
    expected_out = 2_000_000.0 * (10_000.0 - fee) / (1_000_000.0 + 10_000.0 - fee)
    assert quote.fee == pytest.approx(fee)
    assert quote.amount_in == pytest.approx(10_000.0)
    assert quote.amount_out == pytest.approx(expected_out)
    assert quote.spot_price_before == pytest.approx(2.0)
    assert quote.execution_price == pytest.approx(expected_out / 10_000.0)
    assert quote.slippage == pytest.approx(1.0 - quote.execution_price / 2.0)


def test_b_to_a_quote_uses_a_equivalent_size_and_signed_slippage() -> None:
    pool = make_pool()

    quote = pool.trade_quote(Direction.B_TO_A, 5_000.0)

    assert quote.amount_in == pytest.approx(10_000.0)
    assert quote.execution_price > quote.spot_price_before
    assert quote.slippage == pytest.approx(quote.execution_price / 2.0 - 1.0)
    assert 0.0 < quote.slippage < 0.03


def test_quote_does_not_change_pool_state() -> None:
    pool = make_pool()
    before = (pool.reserve_a, pool.reserve_b, pool.shares, pool.fee_rate)

    pool.trade_quote(Direction.B_TO_A, 50_000.0)

    assert (pool.reserve_a, pool.reserve_b, pool.shares, pool.fee_rate) == before


def test_slippage_increases_with_order_size_in_both_directions() -> None:
    pool = make_pool()

    for direction in (Direction.A_TO_B, Direction.B_TO_A):
        sizes = (100.0, 1_000.0, 10_000.0, 50_000.0)
        slippages = [pool.trade_quote(direction, size).slippage for size in sizes]
        assert slippages == sorted(slippages)
        assert len(set(slippages)) == len(slippages)


def test_add_liquidity_preserves_price_and_mints_proportional_shares() -> None:
    pool = make_pool()

    result = pool.add_liquidity(100_000.0)

    assert result.amount_a == pytest.approx(100_000.0)
    assert result.amount_b == pytest.approx(200_000.0)
    assert result.shares_minted == pytest.approx(10.0)
    assert pool.reserve_a == pytest.approx(1_100_000.0)
    assert pool.reserve_b == pytest.approx(2_200_000.0)
    assert pool.shares == pytest.approx(110.0)
    assert pool.spot_price == pytest.approx(2.0)
    assert not result.skipped


def test_remove_liquidity_burns_shares_at_pool_ratio() -> None:
    pool = make_pool()

    result = pool.remove_liquidity(50_000.0)

    assert result.amount_a == pytest.approx(50_000.0)
    assert result.amount_b == pytest.approx(100_000.0)
    assert result.shares_burned == pytest.approx(5.0)
    assert result.shortfall_a == pytest.approx(0.0)
    assert pool.shares == pytest.approx(95.0)
    assert pool.spot_price == pytest.approx(2.0)
    assert not result.skipped


def test_remove_liquidity_never_burns_the_last_share() -> None:
    pool = make_pool()

    result = pool.remove_liquidity(10_000_000.0)

    assert result.amount_a == pytest.approx(990_000.0)
    assert result.amount_b == pytest.approx(1_980_000.0)
    assert result.shortfall_a == pytest.approx(10_000_000.0 - 990_000.0)
    assert pool.shares == pytest.approx(1.0)
    assert pool.reserve_a == pytest.approx(10_000.0)
    assert pool.reserve_b == pytest.approx(20_000.0)


def test_lp_operations_are_skipped_when_the_pool_has_no_depth() -> None:
    pool = LiquidityPool(reserve_a=1_000_000.0, reserve_b=2_000_000.0, shares=1.0, fee_rate=0.0)
    pool.reserve_a = 0.0
    pool.reserve_b = 0.0

    assert pool.add_liquidity(10_000.0).skipped
    removal = pool.remove_liquidity(10_000.0)
    assert removal.skipped
    assert removal.shortfall_a == pytest.approx(10_000.0)


def test_impermanent_loss_is_zero_at_parity_and_symmetric() -> None:
    assert impermanent_loss_pct(1.0) == pytest.approx(0.0)
    assert impermanent_loss_pct(4.0) == pytest.approx(0.2)
    assert impermanent_loss_pct(0.25) == pytest.approx(0.2)
    assert impermanent_loss_pct(2.0) == pytest.approx(1.0 - 2.0 * math.sqrt(2.0) / 3.0)


def test_pool_value_and_depth_follow_external_price() -> None:
    pool = make_pool()

    assert pool.total_value_b(3.0) == pytest.approx(5_000_000.0)
    assert pool.depth_a(4.0) == pytest.approx(1_500_000.0)
