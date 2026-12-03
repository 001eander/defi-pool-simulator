"""逐次仿真指标累计、期末派生字段与小时快照。

T1 实现中立日历 + 普通成交 + LP 进出的基线指标；T2 增加套利指标
（``ArbTrades``、``ArbNetProfitB``、``ArbGapNarrowed``、``ArbFeeMarketB``）。
T3 会把 ``METRIC_COLUMNS`` 扩展到与 Simio 修订版逐次结果一致的完整 67 项
（固定份额对照、池级损益与资金核账）。
"""

from __future__ import annotations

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

# T1 基线指标集合；T3 将扩展为完整 67 项，顺序与 Simio 结果 CSV 对齐。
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
    "PoolValueB",
    "RejectPct",
    "FilledPath",
    "ReserveFailurePath",
    "SlippageFailurePath",
    "RecordedEvents",
    "Snapshots",
    "CompletedEvents",
    "QueueMean",
    "SwapNetA",
    "SwapNetB",
    "ArbTrades",
    "ArbNetProfitB",
    "ArbGapNarrowed",
    "ArbFeeMarketB",
    "LpInA",
    "LpInB",
    "LpOutA",
    "LpOutB",
    "ReserveErrorA",
    "ReserveErrorB",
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
    """按事件累计基线指标，并在期末计算派生字段。"""

    def __init__(self) -> None:
        self.metrics: dict[str, float] = dict.fromkeys(METRIC_COLUMNS, 0.0)
        self.snapshots: list[dict[str, float]] = []
        self._slippage_sum: defaultdict[int, float] = defaultdict(float)
        self._quoted: defaultdict[int, int] = defaultdict(int)
        self._lp_in_value_b = 0.0
        self._lp_out_value_b = 0.0

    # ---------- 普通订单 ----------

    def record_order_arrival(self, trade_class: int, direction: Direction, amount_a: float) -> None:
        self.metrics["Arrivals"] += 1.0

    def record_quote(self, trade_class: int, slippage: float) -> None:
        # T3 的按档平均滑点会读取这两个内部累计；T1 先保留数据口径。
        self._quoted[trade_class] += 1
        self._slippage_sum[trade_class] += slippage

    def record_reserve_failure(self, trade_class: int) -> None:
        self.metrics["StockReject"] += 1.0

    def record_slippage_failure(self, trade_class: int) -> None:
        self.metrics["SlipReject"] += 1.0

    def record_normal_fill(
        self,
        direction: Direction,
        amount_a: float,
        quote: TradeQuote,
        delta_a: float,
        delta_b: float,
    ) -> None:
        self.metrics["Success"] += 1.0
        self.metrics["VolumeA"] += amount_a
        self.metrics["FeeB"] += (
            quote.fee * quote.spot_price_before if direction is Direction.A_TO_B else quote.fee
        )
        self.metrics["SwapNetA"] += delta_a
        self.metrics["SwapNetB"] += delta_b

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
        fee_a = quote.fee if quote.direction is Direction.A_TO_B else 0.0
        fee_b = quote.fee if quote.direction is Direction.B_TO_A else 0.0
        self.metrics["ArbTrades"] += 1.0
        self.metrics["ArbNetProfitB"] += quote.profit_b - fixed_cost_b
        self.metrics["ArbGapNarrowed"] += 1.0
        self.metrics["ArbFeeMarketB"] += external_price * fee_a + fee_b
        self.metrics["SwapNetA"] += delta_a
        self.metrics["SwapNetB"] += delta_b

    # ---------- LP 操作 ----------

    def record_lp_add(self, result: AddLiquidityResult, external_price: float) -> None:
        if result.skipped:
            self.metrics["LPSkipped"] += 1.0
            return
        self.metrics["LPAdds"] += 1.0
        self.metrics["LpInA"] += result.amount_a
        self.metrics["LpInB"] += result.amount_b
        self._lp_in_value_b += external_price * result.amount_a + result.amount_b

    def record_lp_remove(self, result: RemoveLiquidityResult, external_price: float) -> None:
        if result.skipped:
            self.metrics["LPSkipped"] += 1.0
        else:
            self.metrics["LPRemoves"] += 1.0
            self.metrics["LpOutA"] += result.amount_a
            self.metrics["LpOutB"] += result.amount_b
            self._lp_out_value_b += external_price * result.amount_a + result.amount_b
        self.metrics["LPShortfall"] += result.shortfall_a

    # ---------- 市场快照 ----------

    def record_snapshot(
        self,
        time_h: float,
        pool: LiquidityPool,
        external_price: float,
        params: SimulationParameters,
    ) -> None:
        pool_value_b = pool.total_value_b(external_price)
        passive_share_b = pool_value_b / max(pool.shares, 1.0)
        hold_initial_b = external_price * params.initial_reserve_a + params.initial_reserve_b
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
                # T2 先记录套利手续费分项；普通订单分项由 T3 补全。
                "market_fee_b": self.metrics["ArbFeeMarketB"],
                "arb_trades": self.metrics["ArbTrades"],
                "lp_net_income_b": (
                    pool_value_b - initial_value_b - self._lp_in_value_b + self._lp_out_value_b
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

        m["RejectPct"] = 100.0 * (m["SlipReject"] + m["StockReject"]) / max(m["Arrivals"], 1.0)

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

        frame = pd.DataFrame(self.snapshots, columns=list(SNAPSHOT_COLUMNS))
        return RunResult(
            scenario=scenario,
            seed=seed,
            run_id=run_id,
            metrics=dict(m),
            snapshots=frame,
        )
