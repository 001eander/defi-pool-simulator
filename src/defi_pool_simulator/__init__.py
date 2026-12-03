"""DeFi 流动性池离散事件仿真。"""

from importlib.metadata import version

from .amm import (
    AddLiquidityResult,
    Direction,
    LiquidityPool,
    RemoveLiquidityResult,
    Token,
    TradeQuote,
    impermanent_loss_pct,
)
from .calendar import (
    EventKind,
    InputEvent,
    SeedInputs,
    build_calendar,
)
from .metrics import METRIC_COLUMNS, MetricsRecorder, RunResult
from .model import run_once
from .parameters import (
    ALL_SCENARIOS,
    CALENDAR_SEED_BASES,
    CONTROL_SCENARIOS,
    FORMAL_SCENARIOS,
    SCENARIOS_BY_NAME,
    CalendarSet,
    Scenario,
    SimulationParameters,
    TradeClass,
    default_trade_classes,
    seeds_for,
)
from .runner import (
    ExperimentResult,
    run_experiment,
    write_outputs,
)

__version__ = version("defi-pool-simulator")

__all__ = [
    "ALL_SCENARIOS",
    "AddLiquidityResult",
    "CALENDAR_SEED_BASES",
    "CONTROL_SCENARIOS",
    "CalendarSet",
    "Direction",
    "EventKind",
    "ExperimentResult",
    "FORMAL_SCENARIOS",
    "InputEvent",
    "LiquidityPool",
    "METRIC_COLUMNS",
    "MetricsRecorder",
    "RemoveLiquidityResult",
    "RunResult",
    "SCENARIOS_BY_NAME",
    "Scenario",
    "SeedInputs",
    "SimulationParameters",
    "Token",
    "TradeClass",
    "TradeQuote",
    "build_calendar",
    "default_trade_classes",
    "impermanent_loss_pct",
    "run_experiment",
    "run_once",
    "seeds_for",
    "write_outputs",
]
