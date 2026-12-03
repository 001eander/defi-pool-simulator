"""仿真参数、交易档位、实验方案与日历种子集合。

本文件是 Python 仿真与 Simio 修订版模型共同的参数来源。方案沿用
``DeFiPool_Simio与Python建模对齐规范.md`` 的命名：S1–S8 为 2×2×2 全因子方案，
ArbOffS1 / ArbOffS3 为关闭套利的对照。

日历分为三套互不重叠的种子块：

- ``COMMON``：共同日历，Simio 与 Python 共用同一批输入，正式种子
  20261026–20261055；前 10 个对应 RunID 1–10，后 20 个跳过历史边界
  日历 11，对应 RunID 12–31。
- ``PYTHON_INDEPENDENT``：Python 独立复核日历，20271026–20271055，RunID 1–30。
- ``SIMIO_INDEPENDENT``：Simio 独立复核日历，20281026–20281055，RunID 1–30。

``seed`` 是日历标签，不是任一仿真引擎的随机数种子；引擎的随机流不参与
输入日历的生成。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import StrEnum

_PROBABILITY_TOLERANCE = 1e-12
SEEDS_PER_SET = 30
HISTORICAL_BOUNDARY_INDEX = 10


class CalendarSet(StrEnum):
    """输入日历的种子集合。"""

    COMMON = "common"
    PYTHON_INDEPENDENT = "python_independent"
    SIMIO_INDEPENDENT = "simio_independent"


CALENDAR_SEED_BASES: dict[CalendarSet, int] = {
    CalendarSet.COMMON: 20261026,
    CalendarSet.PYTHON_INDEPENDENT: 20271026,
    CalendarSet.SIMIO_INDEPENDENT: 20281026,
}


def normalise_calendar_set(calendar_set: CalendarSet | str) -> CalendarSet:
    """接受枚举或字符串，返回 ``CalendarSet``。"""
    if isinstance(calendar_set, CalendarSet):
        return calendar_set
    try:
        return CalendarSet(calendar_set)
    except ValueError as error:
        choices = ", ".join(item.value for item in CalendarSet)
        raise ValueError(f"未知日历集合 {calendar_set!r}；可用 {choices}") from error


def seeds_for(calendar_set: CalendarSet | str) -> tuple[int, ...]:
    """返回某个日历集合的 30 个种子。"""
    normalised = normalise_calendar_set(calendar_set)
    base = CALENDAR_SEED_BASES[normalised]
    return tuple(base + index for index in range(SEEDS_PER_SET))


@dataclass(frozen=True)
class TradeClass:
    """交易档位：类别编号、名称、以 A 计的规模区间与出现概率。"""

    code: int
    label: str
    min_amount_a: int
    max_amount_a: int
    probability: float

    def __post_init__(self) -> None:
        if self.code <= 0:
            raise ValueError("交易档位编号必须为正")
        if not self.label:
            raise ValueError("交易档位名称不能为空")
        if self.min_amount_a <= 0 or self.max_amount_a < self.min_amount_a:
            raise ValueError(f"档位 {self.code} 的规模区间无效")
        if not 0.0 < self.probability <= 1.0:
            raise ValueError(f"档位 {self.code} 的出现概率必须在 (0, 1] 内")


def default_trade_classes() -> tuple[TradeClass, ...]:
    """案例给定的三档订单，概率合计为 1。"""
    return (
        TradeClass(1, "小额", 100, 1_000, 0.60),
        TradeClass(2, "中额", 1_000, 10_000, 0.30),
        TradeClass(3, "大额", 10_000, 50_000, 0.10),
    )


@dataclass(frozen=True)
class Scenario:
    """一个实验方案：费率、外部波动率、大单档位与套利开关。"""

    name: str
    fee: float
    sigma: float
    mix_level: int
    arbitrage_enabled: bool = True

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("方案名称不能为空")
        if not 0.0 <= self.fee < 1.0:
            raise ValueError("手续费率必须在 [0, 1) 内")
        if self.sigma < 0.0:
            raise ValueError("价格波动率不能为负")
        if self.mix_level not in (0, 1):
            raise ValueError("大单档位只能取 0（基准）或 1（20%）")


FORMAL_SCENARIOS: tuple[Scenario, ...] = (
    Scenario("S1", 0.003, 0.02, 0),
    Scenario("S2", 0.003, 0.02, 1),
    Scenario("S3", 0.003, 0.05, 0),
    Scenario("S4", 0.003, 0.05, 1),
    Scenario("S5", 0.005, 0.02, 0),
    Scenario("S6", 0.005, 0.02, 1),
    Scenario("S7", 0.005, 0.05, 0),
    Scenario("S8", 0.005, 0.05, 1),
)

CONTROL_SCENARIOS: tuple[Scenario, ...] = (
    Scenario("ArbOffS1", 0.003, 0.02, 0, arbitrage_enabled=False),
    Scenario("ArbOffS3", 0.003, 0.05, 0, arbitrage_enabled=False),
)

ALL_SCENARIOS: tuple[Scenario, ...] = (*FORMAL_SCENARIOS, *CONTROL_SCENARIOS)

SCENARIOS_BY_NAME: dict[str, Scenario] = {
    scenario.name: scenario for scenario in ALL_SCENARIOS
}


@dataclass(frozen=True)
class SimulationParameters:
    """一次仿真的全部参数，时间单位为小时。"""

    duration_hours: int = 168
    initial_reserve_a: float = 1_000_000.0
    initial_reserve_b: float = 2_000_000.0
    initial_shares: float = 100.0
    initial_external_price: float = 2.0

    trade_arrival_rate: float = 12.0
    lp_add_rate: float = 0.5
    lp_remove_rate: float = 1.0 / 3.0
    lp_add_amount_a: tuple[int, int] = (10_000, 100_000)
    lp_remove_amount_a: tuple[int, int] = (10_000, 50_000)

    base_price_sigma: float = 0.02
    high_vol_multiplier: float = 2.5
    slippage_tolerance: float = 0.03

    arbitrage_fixed_cost_b: float = 25.0
    high_mix_target: float = 0.20
    high_mix_amount_a: tuple[int, int] = (10_000, 14_000)

    seed_base: int = CALENDAR_SEED_BASES[CalendarSet.COMMON]
    replications: int = SEEDS_PER_SET
    trade_classes: tuple[TradeClass, ...] = field(default_factory=default_trade_classes)

    def __post_init__(self) -> None:
        if self.duration_hours <= 0:
            raise ValueError("仿真时长必须为正")
        if float(self.duration_hours) != int(self.duration_hours):
            raise ValueError("仿真时长必须为整数小时")
        if self.initial_reserve_a <= 0.0 or self.initial_reserve_b <= 0.0:
            raise ValueError("初始储备必须为正")
        if self.initial_shares <= 0.0:
            raise ValueError("初始份额必须为正")
        if self.initial_external_price <= 0.0:
            raise ValueError("初始外部价格必须为正")
        if self.trade_arrival_rate <= 0.0:
            raise ValueError("交易到达率必须为正")
        if self.lp_add_rate <= 0.0 or self.lp_remove_rate <= 0.0:
            raise ValueError("LP 到达率必须为正")
        for name, bounds in (
            ("LP 添加规模区间", self.lp_add_amount_a),
            ("LP 移除规模区间", self.lp_remove_amount_a),
            ("大单规模区间", self.high_mix_amount_a),
        ):
            if bounds[0] <= 0 or bounds[1] < bounds[0]:
                raise ValueError(f"{name}无效")
        if self.base_price_sigma < 0.0:
            raise ValueError("基准价格波动率不能为负")
        if self.high_vol_multiplier <= 0.0:
            raise ValueError("高波动倍数必须为正")
        if not 0.0 < self.slippage_tolerance < 1.0:
            raise ValueError("滑点容忍度必须在 (0, 1) 内")
        if self.arbitrage_fixed_cost_b < 0.0:
            raise ValueError("套利固定成本不能为负")
        if not 0.0 < self.high_mix_target < 1.0:
            raise ValueError("大单目标占比必须在 (0, 1) 内")
        if self.replications < 1:
            raise ValueError("重复次数至少为 1")
        if not self.trade_classes:
            raise ValueError("至少需要一个交易档位")
        if len({item.code for item in self.trade_classes}) != len(self.trade_classes):
            raise ValueError("交易档位编号不能重复")
        total = sum(item.probability for item in self.trade_classes)
        if not math.isclose(total, 1.0, abs_tol=_PROBABILITY_TOLERANCE):
            raise ValueError("交易档位概率之和必须为 1")

    @property
    def high_price_sigma(self) -> float:
        """高波动方案的小时波动率。"""
        return self.base_price_sigma * self.high_vol_multiplier

    @property
    def seeds(self) -> tuple[int, ...]:
        """共同日历的 30 个正式种子。"""
        return seeds_for(CalendarSet.COMMON)

    def trade_class(self, code: int) -> TradeClass:
        """按编号取交易档位。"""
        for trade_class in self.trade_classes:
            if trade_class.code == code:
                return trade_class
        raise KeyError(code)

    def run_id(self, seed: int, calendar_set: CalendarSet | str = CalendarSet.COMMON) -> int:
        """把日历种子映射为输入表的 RunID。

        共同集合前 10 个种子为 RunID 1–10，后 20 个跳过历史边界日历 11，
        为 RunID 12–31。两个独立集合均为 RunID 1–30。
        """
        normalised = normalise_calendar_set(calendar_set)
        seeds = seeds_for(normalised)
        try:
            index = seeds.index(seed)
        except ValueError as error:
            raise ValueError(f"种子 {seed} 不属于日历集合 {normalised.value}") from error
        if normalised is CalendarSet.COMMON and index >= HISTORICAL_BOUNDARY_INDEX:
            return index + 2
        return index + 1


DEFAULT_PARAMETERS = SimulationParameters()
