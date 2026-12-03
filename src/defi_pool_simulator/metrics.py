"""逐次仿真指标累计、期末派生字段与小时快照。

``METRIC_COLUMNS`` 与 Simio 修订版逐次结果 CSV 的 67 个指标列一一对应，
顺序也完全一致。指标分为四组：

- 普通订单与按档滑点统计；
- 成交资金账（``SwapNet*``、``FeeToken*``、``CustomerFeeMarketB`` 等）；
- 套利与价格重估（``Arb*``、``PriceRevaluationB``）；
- 期末派生：标准无常损失、固定 1 份对照、池级损益与会计核账残差。
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field

import pandas as pd

from .amm import (
    AddLiquidityResult,
    ArbitrageQuote,
    Direction,
    LiquidityPool,
    RemoveLiquidityResult,
    TradeQuote,
)
from .parameters import Scenario, SimulationParameters

# 与 Simio 修订版逐次结果 CSV 的 67 个指标列一一对应（顺序一致）。
METRIC_COLUMNS: tuple[str, ...] = (
    "Arrivals",
    "Success",
    "SlipReject",
    "StockReject",
    "VolumeA",
    "FeeB",
    "LPAdds",
    "LPRemoves",
    "LPShortfall",
    "LPSkipped",
    "ReserveA",
    "ReserveB",
    "Shares",
    "ExternalPrice",
    "PoolPrice",
    "TheoryIL",
    "LossB",
    "LPNetIncomeB",
    "PoolValueB",
    "SmallCount",
    "SmallAvgSlip",
    "SmallFailures",
    "MediumCount",
    "MediumAvgSlip",
    "MediumFailures",
    "LargeCount",
    "LargeAvgSlip",
    "LargeFailures",
    "RecordedEvents",
    "Snapshots",
    "CompletedEvents",
    "FilledPath",
    "ReserveFailurePath",
    "SlippageFailurePath",
    "QueueMean",
    "RejectPct",
    "OrderDemandA",
    "OrderDemandAtoB",
    "AtoBOrders",
    "SwapNetA",
    "SwapNetB",
    "FeeTokenA",
    "FeeTokenB",
    "LpInA",
    "LpInB",
    "LpOutA",
    "LpOutB",
    "LpInValueB",
    "LpOutValueB",
    "PriceRevaluationB",
    "SwapNonFeeValueB",
    "ArbTrades",
    "ArbNetProfitB",
    "ArbGapNarrowed",
    "ArbFeeMarketB",
    "CustomerFeeMarketB",
    "MarketFeeB",
    "HoldInitialB",
    "IdealPoolB",
    "PassiveShareB",
    "PassiveHoldB",
    "PassiveHoldShortfallB",
    "PassiveVsHoldPct",
    "PassivePnlB",
    "ReserveErrorA",
    "ReserveErrorB",
    "AccountingErrorB",
)

SNAPSHOT_COLUMNS: tuple[str, ...] = (
    "time_h",
    "reserve_a",
    "reserve_b",
    "shares",
    "external_price",
    "pool_price",
    "pool_value_b",
    "passive_share_b",
    "passive_hold_b",
    "passive_hold_shortfall_b",
    "passive_vs_hold_pct",
    "market_fee_b",
    "arb_trades",
    "lp_net_income_b",
)

CLASS_NAMES = {1: "Small", 2: "Medium", 3: "Large"}


@dataclass(frozen=True, eq=False)
class RunResult:
    """一次仿真的期末指标与小时快照。"""

    scenario: Scenario
    seed: int
    run_id: int
    metrics: Mapping[str, float]
    snapshots: pd.DataFrame = field(repr=False, compare=False)

    def __getitem__(self, name: str) -> float:
        return self.metrics[name]

    def row(self) -> dict[str, float | int | str]:
        """展开为与 Simio 逐次结果同名的 CSV 行。"""
        return {
            "scenario": self.scenario.name,
            "seed": self.seed,
            "input_id": self.run_id,
            "fee": self.scenario.fee,
            "sigma": self.scenario.sigma,
            "mix_level": self.scenario.mix_level,
            "arbitrage_enabled": int(self.scenario.arbitrage_enabled),
            **self.metrics,
        }


class MetricsRecorder:
    """按事件累计 67 项指标，并在期末计算派生字段。"""

    def __init__(self) -> None:
        self.metrics: dict[str, float] = dict.fromkeys(METRIC_COLUMNS, 0.0)
        self.snapshots: list[dict[str, float]] = []
        self._slippage_sum: defaultdict[int, float] = defaultdict(float)
        self._quoted: defaultdict[int, int] = defaultdict(int)

    # ---------- 普通订单 ----------

    def record_order_arrival(self, trade_class: int, direction: Direction, amount_a: float) -> None:
        self.metrics["Arrivals"] += 1.0
        self.metrics[f"{CLASS_NAMES[trade_class]}Count"] += 1.0
        self.metrics["OrderDemandA"] += amount_a
        if direction is Direction.A_TO_B:
            self.metrics["AtoBOrders"] += 1.0
            self.metrics["OrderDemandAtoB"] += amount_a

    def record_quote(self, trade_class: int, slippage: float) -> None:
        # 报价包括随后被滑点拒绝的订单，平均滑点按报价次数归一。
        self._quoted[trade_class] += 1
        self._slippage_sum[trade_class] += slippage

    def record_reserve_failure(self, trade_class: int) -> None:
        self.metrics["StockReject"] += 1.0
        self.metrics[f"{CLASS_NAMES[trade_class]}Failures"] += 1.0

    def record_slippage_failure(self, trade_class: int) -> None:
        self.metrics["SlipReject"] += 1.0
        self.metrics[f"{CLASS_NAMES[trade_class]}Failures"] += 1.0

    def record_normal_fill(
        self,
        direction: Direction,
        amount_a: float,
        quote: TradeQuote,
        delta_a: float,
        delta_b: float,
        external_price: float,
    ) -> None:
        self._record_cash_flow(
            direction,
            quote.fee,
            delta_a,
            delta_b,
            external_price,
            arbitrage=False,
        )
        self.metrics["Success"] += 1.0
        self.metrics["VolumeA"] += amount_a
        # 历史口径：A→B 按成交前池内价折 B，B→A 直接取 B 费。
        self.metrics["FeeB"] += (
            quote.fee * quote.spot_price_before if direction is Direction.A_TO_B else quote.fee
        )

    # ---------- 套利 ----------

    def record_arbitrage(
        self,
        quote: ArbitrageQuote,
        delta_a: float,
        delta_b: float,
        external_price: float,
        fixed_cost_b: float,
    ) -> None:
        """累计一笔套利成交；固定成本只影响净收益，不扣减池内储备。"""
        self._record_cash_flow(
            quote.direction,
            quote.fee,
            delta_a,
            delta_b,
            external_price,
            arbitrage=True,
        )
        self.metrics["ArbTrades"] += 1.0
        self.metrics["ArbNetProfitB"] += quote.profit_b - fixed_cost_b
        self.metrics["ArbGapNarrowed"] += 1.0

    def _record_cash_flow(
        self,
        direction: Direction,
        fee_in_input_token: float,
        delta_a: float,
        delta_b: float,
        external_price: float,
        *,
        arbitrage: bool,
    ) -> None:
        """普通成交与套利共用 §4.3 的资金账。"""
        fee_a = fee_in_input_token if direction is Direction.A_TO_B else 0.0
        fee_b = fee_in_input_token if direction is Direction.B_TO_A else 0.0
        fee_market_b = external_price * fee_a + fee_b
        self.metrics["SwapNetA"] += delta_a
        self.metrics["SwapNetB"] += delta_b
        self.metrics["FeeTokenA"] += fee_a
        self.metrics["FeeTokenB"] += fee_b
        self.metrics["SwapNonFeeValueB"] += external_price * (delta_a - fee_a) + (delta_b - fee_b)
        if arbitrage:
            self.metrics["ArbFeeMarketB"] += fee_market_b
        else:
            self.metrics["CustomerFeeMarketB"] += fee_market_b

    # ---------- 市场与 LP ----------

    def record_price_move(self, reserve_a: float, old_price: float, new_price: float) -> None:
        """外部价格变动前的储备按新旧价差重估。"""
        self.metrics["PriceRevaluationB"] += reserve_a * (new_price - old_price)

    def record_lp_add(self, result: AddLiquidityResult, external_price: float) -> None:
        if result.skipped:
            self.metrics["LPSkipped"] += 1.0
            return
        self.metrics["LPAdds"] += 1.0
        self.metrics["LpInA"] += result.amount_a
        self.metrics["LpInB"] += result.amount_b
        self.metrics["LpInValueB"] += external_price * result.amount_a + result.amount_b

    def record_lp_remove(self, result: RemoveLiquidityResult, external_price: float) -> None:
        if result.skipped:
            self.metrics["LPSkipped"] += 1.0
        else:
            self.metrics["LPRemoves"] += 1.0
            self.metrics["LpOutA"] += result.amount_a
            self.metrics["LpOutB"] += result.amount_b
            self.metrics["LpOutValueB"] += external_price * result.amount_a + result.amount_b
        self.metrics["LPShortfall"] += result.shortfall_a

    def record_snapshot(
        self,
        time_h: float,
        pool: LiquidityPool,
        external_price: float,
        params: SimulationParameters,
    ) -> None:
        hold_initial_b = external_price * params.initial_reserve_a + params.initial_reserve_b
        pool_value_b = pool.total_value_b(external_price)
        passive_share_b = pool_value_b / max(pool.shares, 1.0)
        passive_hold_b = hold_initial_b / params.initial_shares
        initial_value_b = (
            params.initial_external_price * params.initial_reserve_a + params.initial_reserve_b
        )
        self.snapshots.append(
            {
                "time_h": time_h,
                "reserve_a": pool.reserve_a,
                "reserve_b": pool.reserve_b,
                "shares": pool.shares,
                "external_price": external_price,
                "pool_price": pool.spot_price,
                "pool_value_b": pool_value_b,
                "passive_share_b": passive_share_b,
                "passive_hold_b": passive_hold_b,
                "passive_hold_shortfall_b": passive_hold_b - passive_share_b,
                "passive_vs_hold_pct": 100.0 * (passive_share_b / passive_hold_b - 1.0),
                "market_fee_b": self.metrics["CustomerFeeMarketB"]
                + self.metrics["ArbFeeMarketB"],
                "arb_trades": self.metrics["ArbTrades"],
                "lp_net_income_b": (
                    pool_value_b
                    - initial_value_b
                    - self.metrics["LpInValueB"]
                    + self.metrics["LpOutValueB"]
                ),
            }
        )
        self.metrics["Snapshots"] += 1.0

    # ---------- 期末 ----------

    def build_result(
        self,
        scenario: Scenario,
        seed: int,
        run_id: int,
        pool: LiquidityPool,
        params: SimulationParameters,
    ) -> RunResult:
        m = self.metrics
        m["ReserveA"] = pool.reserve_a
        m["ReserveB"] = pool.reserve_b
        m["Shares"] = pool.shares
        m["ExternalPrice"] = self.snapshots[-1]["external_price"]
        m["PoolPrice"] = pool.spot_price
        m["PoolValueB"] = pool.total_value_b(m["ExternalPrice"])

        hold_initial_b = m["ExternalPrice"] * params.initial_reserve_a + params.initial_reserve_b
        ideal_pool_b = 2.0 * math.sqrt(
            params.initial_reserve_a * params.initial_reserve_b * m["ExternalPrice"]
        )
        m["HoldInitialB"] = hold_initial_b
        m["IdealPoolB"] = ideal_pool_b
        m["LossB"] = max(0.0, hold_initial_b - ideal_pool_b)
        m["TheoryIL"] = m["LossB"] / hold_initial_b

        m["PassiveShareB"] = m["PoolValueB"] / max(pool.shares, 1.0)
        m["PassiveHoldB"] = hold_initial_b / params.initial_shares
        m["PassiveHoldShortfallB"] = m["PassiveHoldB"] - m["PassiveShareB"]
        m["PassiveVsHoldPct"] = 100.0 * (m["PassiveShareB"] / m["PassiveHoldB"] - 1.0)
        initial_passive_b = (
            params.initial_external_price * params.initial_reserve_a + params.initial_reserve_b
        ) / params.initial_shares
        m["PassivePnlB"] = m["PassiveShareB"] - initial_passive_b

        m["MarketFeeB"] = m["CustomerFeeMarketB"] + m["ArbFeeMarketB"]
        m["LPNetIncomeB"] = (
            m["PoolValueB"]
            - (params.initial_external_price * params.initial_reserve_a + params.initial_reserve_b)
            - m["LpInValueB"]
            + m["LpOutValueB"]
        )
        m["RejectPct"] = 100.0 * (m["SlipReject"] + m["StockReject"]) / max(m["Arrivals"], 1.0)

        for code, name in CLASS_NAMES.items():
            quoted = self._quoted[code]
            m[f"{name}AvgSlip"] = self._slippage_sum[code] / quoted if quoted else 0.0

        m["RecordedEvents"] = (
            m["Snapshots"] + m["Arrivals"] + m["LPAdds"] + m["LPRemoves"] + m["LPSkipped"]
        )
        m["CompletedEvents"] = m["RecordedEvents"]
        m["QueueMean"] = 0.0
        m["FilledPath"] = m["Success"]
        m["ReserveFailurePath"] = m["StockReject"]
        m["SlippageFailurePath"] = m["SlipReject"]

        m["ReserveErrorA"] = pool.reserve_a - (
            params.initial_reserve_a + m["SwapNetA"] + m["LpInA"] - m["LpOutA"]
        )
        m["ReserveErrorB"] = pool.reserve_b - (
            params.initial_reserve_b + m["SwapNetB"] + m["LpInB"] - m["LpOutB"]
        )
        m["AccountingErrorB"] = m["LPNetIncomeB"] - (
            m["PriceRevaluationB"] + m["SwapNonFeeValueB"] + m["MarketFeeB"]
        )

        frame = pd.DataFrame(self.snapshots, columns=list(SNAPSHOT_COLUMNS))
        return RunResult(
            scenario=scenario,
            seed=seed,
            run_id=run_id,
            metrics=dict(m),
            snapshots=frame,
        )
