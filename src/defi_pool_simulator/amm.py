"""恒定乘积流动性池的领域模型：报价、滑点、LP 添加/移除与份额记账。

本模块只包含纯公式，不含随机数与仿真调度。每小时套利的最优输入量由
``arbitrage_quote`` 给出；是否执行由调用方按固定成本判断。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum


class Token(StrEnum):
    A = "A"
    B = "B"


class Direction(StrEnum):
    A_TO_B = "A_TO_B"
    B_TO_A = "B_TO_A"

    @classmethod
    def from_code(cls, code: int) -> Direction:
        """输入方向代码：1 = A→B，2 = B→A。"""
        if code == 1:
            return cls.A_TO_B
        if code == 2:
            return cls.B_TO_A
        raise ValueError(f"未知交易方向 {code}")

    @property
    def input_token(self) -> Token:
        return Token.A if self is Direction.A_TO_B else Token.B

    @property
    def output_token(self) -> Token:
        return Token.B if self is Direction.A_TO_B else Token.A


@dataclass(frozen=True)
class TradeQuote:
    """普通订单报价，不改变池内状态。

    ``amount_in`` 是实际注入池内的输入代币数量：A→B 为枚 A，
    B→A 为按池内价折算后的枚 B。``slippage`` 已包含手续费。
    """

    direction: Direction
    amount_in: float
    amount_out: float
    fee: float
    spot_price_before: float
    execution_price: float
    slippage: float


@dataclass(frozen=True)
class ArbitrageQuote:
    """单笔最优套利报价，不改变池内状态。

    ``profit_b`` 已扣除池内手续费，但未扣除调用方判断的固定成本（25 B）。
    ``amount_in`` 是注入池内的原始输入量：A→B 为枚 A，B→A 为枚 B。
    """

    direction: Direction
    amount_in: float
    amount_out: float
    fee: float
    profit_b: float


@dataclass(frozen=True)
class AddLiquidityResult:
    amount_a: float
    amount_b: float
    shares_minted: float
    skipped: bool = False


@dataclass(frozen=True)
class RemoveLiquidityResult:
    requested_a: float
    amount_a: float
    amount_b: float
    shares_burned: float
    shortfall_a: float
    skipped: bool = False


def impermanent_loss_pct(price_ratio: float) -> float:
    """恒定乘积仓位相对持币的背离损失比例，0.01 表示 1%。"""
    if price_ratio <= 0.0:
        raise ValueError("价格比必须为正")
    return 1.0 - 2.0 * math.sqrt(price_ratio) / (1.0 + price_ratio)


class LiquidityPool:
    """双边储备与 LP 份额的唯一可变状态。"""

    def __init__(
        self,
        reserve_a: float,
        reserve_b: float,
        shares: float,
        fee_rate: float,
    ) -> None:
        if reserve_a <= 0.0 or reserve_b <= 0.0:
            raise ValueError("初始储备必须为正")
        if shares <= 0.0:
            raise ValueError("初始份额必须为正")
        if not 0.0 <= fee_rate < 1.0:
            raise ValueError("手续费率必须在 [0, 1) 内")
        self.reserve_a = float(reserve_a)
        self.reserve_b = float(reserve_b)
        self.shares = float(shares)
        self.fee_rate = float(fee_rate)

    @property
    def spot_price(self) -> float:
        """池内价格，单位为枚 B / 枚 A。"""
        return self.reserve_b / self.reserve_a

    def trade_quote(self, direction: Direction, amount_a: float) -> TradeQuote:
        """按恒定乘积与手续费率给出普通订单报价。"""
        if amount_a <= 0.0:
            raise ValueError("订单规模必须为正")
        spot_before = self.spot_price
        if direction is Direction.A_TO_B:
            amount_in = amount_a
            reserve_in, reserve_out = self.reserve_a, self.reserve_b
        else:
            amount_in = amount_a * spot_before
            reserve_in, reserve_out = self.reserve_b, self.reserve_a

        fee = self.fee_rate * amount_in
        effective_in = amount_in - fee
        amount_out = reserve_out * effective_in / (reserve_in + effective_in)
        execution_price = (
            amount_out / amount_in if direction is Direction.A_TO_B else amount_in / amount_out
        )
        slippage = (
            1.0 - execution_price / spot_before
            if direction is Direction.A_TO_B
            else execution_price / spot_before - 1.0
        )
        return TradeQuote(
            direction=direction,
            amount_in=amount_in,
            amount_out=amount_out,
            fee=fee,
            spot_price_before=spot_before,
            execution_price=execution_price,
            slippage=slippage,
        )

    def arbitrage_quote(self, external_price: float) -> ArbitrageQuote | None:
        """按外部价格与交易前储备求单笔最优套利量。

        使用交易前储备 ``x, y`` 与 ``g = max(1 - f, 1e-12)``：外部价高于
        池内价时 B→A，低于池内价时 A→B。``profit_b`` 已扣除池内手续费，
        尚未扣除固定成本；是否执行由调用方判断。
        """
        if external_price <= 0.0:
            raise ValueError("外部价格必须为正")
        x = self.reserve_a
        y = self.reserve_b
        if x <= 0.0 or y <= 0.0:
            return None
        p = external_price
        g = max(1.0 - self.fee_rate, 1e-12)

        if g * y > p * x:
            raw_in = max(0.0, (math.sqrt(g * x * y / p) - x) / g)
            if raw_in <= 0.0:
                return None
            effective_in = g * raw_in
            amount_out = y * effective_in / (x + effective_in)
            return ArbitrageQuote(
                direction=Direction.A_TO_B,
                amount_in=raw_in,
                amount_out=amount_out,
                fee=self.fee_rate * raw_in,
                profit_b=amount_out - p * raw_in,
            )
        if g * p * x > y:
            raw_in = max(0.0, (math.sqrt(g * x * y * p) - y) / g)
            if raw_in <= 0.0:
                return None
            effective_in = g * raw_in
            amount_out = x * effective_in / (y + effective_in)
            return ArbitrageQuote(
                direction=Direction.B_TO_A,
                amount_in=raw_in,
                amount_out=amount_out,
                fee=self.fee_rate * raw_in,
                profit_b=p * amount_out - raw_in,
            )
        return None

    def apply(self, delta_a: float, delta_b: float) -> None:
        """把成交或资金进出的储备增量写入池内。"""
        self.reserve_a += delta_a
        self.reserve_b += delta_b

    def add_liquidity(self, amount_a: float) -> AddLiquidityResult:
        """按当前储备比例注入双边代币并增发份额。"""
        if amount_a <= 0.0:
            raise ValueError("添加规模必须为正")
        if self.reserve_a <= 0.0 or self.reserve_b <= 0.0 or self.shares <= 0.0:
            return AddLiquidityResult(0.0, 0.0, 0.0, skipped=True)
        amount_b = amount_a * self.reserve_b / self.reserve_a
        shares_minted = self.shares * amount_a / self.reserve_a
        self.reserve_a += amount_a
        self.reserve_b += amount_b
        self.shares += shares_minted
        return AddLiquidityResult(amount_a, amount_b, shares_minted)

    def remove_liquidity(self, requested_a: float) -> RemoveLiquidityResult:
        """按份额比例撤出；至少保留 1 份给固定份额对照投资者。"""
        if requested_a <= 0.0:
            raise ValueError("移除规模必须为正")
        if self.reserve_a <= 0.0 or self.reserve_b <= 0.0 or self.shares <= 1.0:
            return RemoveLiquidityResult(requested_a, 0.0, 0.0, 0.0, requested_a, skipped=True)
        fraction = min(requested_a / self.reserve_a, max(0.0, 1.0 - 1.0 / self.shares))
        amount_a = self.reserve_a * fraction
        amount_b = self.reserve_b * fraction
        shares_burned = self.shares * fraction
        self.reserve_a -= amount_a
        self.reserve_b -= amount_b
        self.shares = max(1.0, self.shares - shares_burned)
        return RemoveLiquidityResult(
            requested_a=requested_a,
            amount_a=amount_a,
            amount_b=amount_b,
            shares_burned=shares_burned,
            shortfall_a=requested_a - amount_a,
        )

    def total_value_b(self, external_price: float) -> float:
        """按外部价格把池内双边储备折算为枚 B。"""
        return self.reserve_a * external_price + self.reserve_b

    def depth_a(self, external_price: float) -> float:
        """按外部价格把池深折算为枚 A。"""
        return self.reserve_a + self.reserve_b / external_price
