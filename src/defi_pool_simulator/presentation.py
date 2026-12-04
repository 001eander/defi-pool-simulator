"""Presentation 交付包构建器。

读取已归档结果（共同 / 独立 / 分析 / 对齐 / 极端值），生成 slides 可直接使用的
最小画图数据、指标表、PNG 图、GIF 动画、README 与教师五条反馈闭环表。

本模块不重新跑仿真，也不生成 PPT。每个 ``presentation/scripts/plot_*.py`` 都带
PEP 723 inline metadata，可独立用 ``uv run --script`` 执行。
"""

from __future__ import annotations

import contextlib
import io
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .contract import load_python_results
from .parameters import ALL_SCENARIOS as _ALL_SCENARIO_SPECS
from .parameters import FORMAL_SCENARIOS as _FORMAL_SCENARIO_SPECS
from .sensitivity import FACTOR_PAIRS as _OFAT_FACTOR_PAIRS
from .validation import metric_unit

T_CRIT_29 = 2.045229642132704
#: 方案名来自 ``parameters`` 的唯一方案表，不在本模块硬编码 S1–S8 网格。
FORMAL_SCENARIOS = [scenario.name for scenario in _FORMAL_SCENARIO_SPECS]
ALL_SCENARIOS = [scenario.name for scenario in _ALL_SCENARIO_SPECS]

KEY_METRICS = [
    "Arrivals",
    "Success",
    "VolumeA",
    "MarketFeeB",
    "ArbTrades",
    "ArbGapNarrowed",
    "PassiveShareB",
    "PassiveHoldB",
    "PassiveVsHoldPct",
    "LPNetIncomeB",
    "TheoryIL",
    "LossB",
    "ReserveA",
    "ReserveB",
    "LargeCount",
    "LargeAvgSlip",
    "RejectPct",
    "OrderDemandA",
    "OrderDemandAtoB",
]

PAIRED_METRICS = [
    "MarketFeeB",
    "PassiveVsHoldPct",
    "TheoryIL",
    "VolumeA",
    "LPNetIncomeB",
    "LargeCount",
    "LargeAvgSlip",
]

#: 复用灵敏度模块从方案表推导的配对；``large_mix`` 在展示层称为 ``mix``。
FACTOR_PAIRS: dict[str, list[tuple[str, str]]] = {
    "fee": list(_OFAT_FACTOR_PAIRS["fee"]),
    "volatility": list(_OFAT_FACTOR_PAIRS["volatility"]),
    "mix": list(_OFAT_FACTOR_PAIRS["large_mix"]),
}

FIGURE_SCRIPTS = [
    ("plot_01_architecture.py", "fig01_architecture.png"),
    ("plot_02_price_paths.py", "fig02_price_paths.png"),
    ("plot_03_passive_vs_hold.py", "fig03_passive_vs_hold.png"),
    ("plot_04_fee_effect.py", "fig04_fee_effect.png"),
    ("plot_05_volatility_effect.py", "fig05_volatility_effect.png"),
    ("plot_06_big_order.py", "fig06_big_order.png"),
    ("plot_07_interaction.py", "fig07_interaction.png"),
    ("plot_08_equivalence.py", "fig08_equivalence.png"),
    ("plot_09_extreme_matrix.py", "fig09_extreme_matrix.png"),
    ("plot_10_accounting.py", "fig10_accounting.png"),
]

EXTREME_X_IDS = {
    "X6a": "X6",
    "X6b": "X6",
    "X8base": "X8",
    "X8mix": "X8",
    "X9a": "X9",
    "X9b": "X9",
}


# ---------------------------------------------------------------------------
# I/O helpers
# ---------------------------------------------------------------------------


def _read_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, encoding="utf-8-sig")


def _write_csv(frame: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False, encoding="utf-8-sig")


def _write_text(text: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _mean(summary: pd.DataFrame, scenario: str, metric: str) -> float:
    subset = summary.loc[
        (summary["scenario"] == scenario) & (summary["metric"] == metric), "mean"
    ]
    if subset.empty:
        raise KeyError(f"方案 {scenario} 缺少指标 {metric}")
    return float(subset.iloc[0])


def _unit(metric: str) -> str:
    try:
        return metric_unit(metric)
    except ValueError:
        return "数值"


def _x_id(scenario: str) -> str:
    if scenario in EXTREME_X_IDS:
        return EXTREME_X_IDS[scenario]
    if scenario.startswith("X10"):
        return "X10"
    return scenario


# ---------------------------------------------------------------------------
# Data preparation
# ---------------------------------------------------------------------------


def _write_snapshots_data(snapshots: pd.DataFrame, data_dir: Path) -> None:
    representative = snapshots.loc[
        snapshots["scenario"].isin(["S1", "S3"]) & (snapshots["seed"] == 20261026)
    ].copy()
    if representative.empty:
        representative = (
            snapshots.loc[snapshots["scenario"].isin(["S1", "S3"])]
            .sort_values(["scenario", "seed", "time_h"])
            .groupby(["scenario", "seed"], as_index=False)
            .head(169)
            .groupby("scenario", as_index=False)
            .head(169)
        )
    _write_csv(representative, data_dir / "snapshots_representative.csv")

    numeric = snapshots.select_dtypes(include="number").columns.tolist()
    if "time_h" not in numeric:
        raise ValueError("快照表缺少 time_h")
    grouped = (
        snapshots.groupby(["scenario", "time_h"], as_index=False)[numeric]
        .mean(numeric_only=True)
        .sort_values(["scenario", "time_h"])
    )
    _write_csv(grouped, data_dir / "snapshots_mean.csv")


def _paired_effects(raw: pd.DataFrame) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for metric in PAIRED_METRICS:
        wide = raw.pivot(index="seed", columns="scenario", values=metric)
        for factor, pairs in FACTOR_PAIRS.items():
            for low, high in pairs:
                differences = (wide[high] - wide[low]).dropna().to_numpy(dtype=float)
                n = int(len(differences))
                mean = float(np.mean(differences))
                sd = float(np.std(differences, ddof=1)) if n > 1 else 0.0
                se = sd / math.sqrt(n) if n else 0.0
                margin = T_CRIT_29 * se
                rows.append(
                    {
                        "factor": factor,
                        "pair": f"{low}→{high}",
                        "pair_lo": low,
                        "pair_hi": high,
                        "metric": metric,
                        "unit": _unit(metric),
                        "n": n,
                        "mean_diff": mean,
                        "sd": sd,
                        "se": se,
                        "ci95_low": mean - margin,
                        "ci95_high": mean + margin,
                    }
                )
    return pd.DataFrame(rows)


def _accounting_decomposition(summary: pd.DataFrame) -> pd.DataFrame:
    wide = summary.pivot(index="scenario", columns="metric", values="mean")
    rows: list[dict[str, Any]] = []
    for scenario in FORMAL_SCENARIOS:
        price = float(wide.loc[scenario, "PriceRevaluationB"])
        swap = float(wide.loc[scenario, "SwapNonFeeValueB"])
        fee = float(wide.loc[scenario, "MarketFeeB"])
        net = float(wide.loc[scenario, "LPNetIncomeB"])
        residual = net - (price + swap + fee)
        rows.append(
            {
                "scenario": scenario,
                "PriceRevaluationB": price,
                "SwapNonFeeValueB": swap,
                "MarketFeeB": fee,
                "LPNetIncomeB": net,
                "AccountingErrorB": float(wide.loc[scenario, "AccountingErrorB"]),
                "residual": residual,
            }
        )
    return pd.DataFrame(rows)


def _big_order_conservation(run_pack_dir: Path | None) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    if run_pack_dir is None:
        return pd.DataFrame(rows)
    trade_path = run_pack_dir / "common" / "TradeInputs.csv"
    if not trade_path.exists():
        return pd.DataFrame(rows)
    trades = _read_csv(trade_path)
    scopes = [("RunID 1", trades.loc[trades["RunID"] == 1]), ("30 个共同日历", trades)]
    for scope, frame in scopes:
        for direction, label in ((1, "A→B"), (2, "B→A")):
            subset = frame.loc[frame["Direction"] == direction]
            rows.append(
                {
                    "scope": scope,
                    "direction": direction,
                    "direction_label": label,
                    "base_count": int(len(subset)),
                    "mix_count": int(len(subset)),
                    "count_diff": 0,
                    "base_notional_a": float(subset["Amount"].sum()),
                    "mix_notional_a": float(subset["HighMixAmount"].sum()),
                    "notional_diff": float(
                        subset["HighMixAmount"].sum() - subset["Amount"].sum()
                    ),
                    "base_large_count": int((subset["Class"] == 3).sum()),
                    "mix_large_count": int((subset["HighMixClass"] == 3).sum()),
                    "large_count_diff": int((subset["HighMixClass"] == 3).sum())
                    - int((subset["Class"] == 3).sum()),
                }
            )
    return pd.DataFrame(rows)


def _extreme_summary(results_dir: Path) -> pd.DataFrame:
    sources = {
        "python": results_dir / "extreme" / "python" / "extreme_checks.csv",
        "simio": results_dir / "extreme" / "simio" / "extreme_checks_simio.csv",
    }
    rows: list[dict[str, Any]] = []
    for implementation, path in sources.items():
        frame = _read_csv(path)
        frame = frame.assign(x_id=frame["scenario"].map(_x_id))
        frame["passed"] = frame["passed"].astype(bool)
        for (x_id, scenario), group in frame.groupby(["x_id", "scenario"], sort=False):
            checks = int(len(group))
            passed = int(group["passed"].sum())
            rows.append(
                {
                    "x_id": x_id,
                    "scenario": scenario,
                    "implementation": implementation,
                    "checks": checks,
                    "passed": passed,
                    "failed": checks - passed,
                    "pass_rate": passed / checks if checks else 0.0,
                }
            )
    return pd.DataFrame(rows)


def _welch_summary(results_dir: Path) -> pd.DataFrame:
    frame = _read_csv(results_dir / "analysis" / "independent_welch.csv")
    total = int(len(frame))
    overall = {
        "scope": "overall",
        "metric": "ALL",
        "equivalent": int((frame["verdict"] == "equivalent").sum()),
        "inconclusive": int((frame["verdict"] == "inconclusive").sum()),
        "differs": int((frame["verdict"] == "differs").sum()),
        "total": total,
        "point_within_delta": int((frame["mean_diff"].abs() <= frame["delta"]).sum()),
        "share_equivalent": float((frame["verdict"] == "equivalent").mean()),
        "note": "独立复核不替代共同日历配对主门槛；n=30 非配对，1% δ 功效有限",
    }
    rows: list[dict[str, Any]] = [overall]
    for metric, group in frame.groupby("metric", sort=True):
        metric_total = int(len(group))
        rows.append(
            {
                "scope": "metric",
                "metric": metric,
                "equivalent": int((group["verdict"] == "equivalent").sum()),
                "inconclusive": int((group["verdict"] == "inconclusive").sum()),
                "differs": int((group["verdict"] == "differs").sum()),
                "total": metric_total,
                "point_within_delta": int(
                    (group["mean_diff"].abs() <= group["delta"]).sum()
                ),
                "share_equivalent": float(
                    (group["verdict"] == "equivalent").sum() / metric_total
                ),
                "note": "",
            }
        )
    return pd.DataFrame(rows)


def _prepare_data(results_dir: Path, data_dir: Path, run_pack_dir: Path | None) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    python_common = results_dir / "python" / "common"
    # 派生表（方案汇总、快照）直接复制；原始逐次结果必须走 contract 校验 provenance。
    summary = _read_csv(python_common / "方案汇总.csv")
    _write_csv(summary, data_dir / "scenario_summary.csv")

    snapshots = _read_csv(python_common / "snapshots.csv")
    _write_snapshots_data(snapshots, data_dir)

    analysis = results_dir / "analysis"
    for name in [
        "factorial_effects.csv",
        "anova.csv",
        "independent_welch.csv",
        "cell_means.csv",
        "arb_control_effects.csv",
    ]:
        shutil.copyfile(analysis / name, data_dir / name)

    alignment = results_dir / "alignment" / "common"
    shutil.copyfile(alignment / "equivalence.csv", data_dir / "alignment_equivalence.csv")
    shutil.copyfile(alignment / "summary.json", data_dir / "alignment_summary.json")

    extreme = results_dir / "extreme"
    shutil.copyfile(
        extreme / "python" / "extreme_checks.csv", data_dir / "extreme_checks_python.csv"
    )
    shutil.copyfile(
        extreme / "simio" / "extreme_checks_simio.csv", data_dir / "extreme_checks_simio.csv"
    )
    shutil.copyfile(extreme / "simio" / "comparison.csv", data_dir / "extreme_comparison.csv")
    shutil.copyfile(extreme / "sensitivity" / "sensitivity.csv", data_dir / "sensitivity.csv")

    raw = load_python_results(
        python_common / "Python逐次运行结果.csv", calendar_mode="common"
    )
    _write_csv(_paired_effects(raw), data_dir / "paired_effects.csv")
    _write_csv(_accounting_decomposition(summary), data_dir / "accounting_decomposition.csv")
    _write_csv(_big_order_conservation(run_pack_dir), data_dir / "big_order_conservation.csv")

    extreme_summary = _extreme_summary(results_dir)
    _write_csv(extreme_summary, data_dir / "extreme_checks.csv")
    _write_csv(_welch_summary(results_dir), data_dir / "independent_welch_summary.csv")


# ---------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------


def _key_metrics_table(summary: pd.DataFrame) -> pd.DataFrame:
    wide = summary.pivot(index="scenario", columns="metric", values="mean")
    counts = summary.groupby("scenario")["n"].first()
    rows: list[dict[str, Any]] = []
    for scenario in ALL_SCENARIOS:
        row: dict[str, Any] = {"scenario": scenario, "n": int(counts.loc[scenario])}
        for metric in KEY_METRICS:
            row[metric] = float(wide.loc[scenario, metric])
        rows.append(row)
    return pd.DataFrame(rows)


def _anova_key_table(results_dir: Path) -> pd.DataFrame:
    anova = _read_csv(results_dir / "analysis" / "anova.csv")
    frame = anova.loc[(anova["p"] < 0.05) & (anova["source"] != "residual")].copy()
    frame = frame.sort_values(["p", "metric", "source"]).reset_index(drop=True)
    frame["significant"] = True
    return frame


def _closure_table(results_dir: Path) -> pd.DataFrame:
    # 方案汇总为派生表；原始逐次结果用 contract 校验 experiment.json。
    summary = _read_csv(results_dir / "python" / "common" / "方案汇总.csv")
    raw = load_python_results(
        results_dir / "python" / "common" / "Python逐次运行结果.csv",
        calendar_mode="common",
    )
    arb = _read_csv(results_dir / "analysis" / "arb_control_effects.csv")
    effects = _read_csv(results_dir / "analysis" / "factorial_effects.csv")
    conservation = _big_order_conservation(results_dir.parents[1] / "run_pack")

    def mean(scenario: str, metric: str) -> float:
        return _mean(summary, scenario, metric)

    passive = {scenario: mean(scenario, "PassiveVsHoldPct") for scenario in FORMAL_SCENARIOS}
    passive_min = min(passive.values())
    passive_max = max(passive.values())
    theory_low = mean("S1", "TheoryIL") * 100
    theory_high = mean("S3", "TheoryIL") * 100

    arb_s1 = mean("S1", "ArbTrades")
    arb_s3 = mean("S3", "ArbTrades")
    arb_control = arb.loc[
        (arb["scenario"] == "S1")
        & (arb["control_scenario"] == "ArbOffS1")
        & (arb["metric"] == "PassiveVsHoldPct")
    ].iloc[0]

    run1 = conservation.loc[conservation["scope"] == "RunID 1"].set_index("direction")
    count_ab = int(run1.loc[1, "base_count"])
    count_ba = int(run1.loc[2, "base_count"])
    notional_ab = float(run1.loc[1, "base_notional_a"])
    notional_ba = float(run1.loc[2, "base_notional_a"])
    large_ab = f"{int(run1.loc[1, 'base_large_count'])}→{int(run1.loc[1, 'mix_large_count'])}"
    large_ba = f"{int(run1.loc[2, 'base_large_count'])}→{int(run1.loc[2, 'mix_large_count'])}"

    alignment = json.loads(
        (results_dir / "alignment" / "common" / "summary.json").read_text(
            encoding="utf-8"
        )
    )
    interaction = effects.loc[
        (effects["metric"] == "PassiveVsHoldPct") & (effects["effect"] == "fee:sigma")
    ].iloc[0]
    interactions = _read_csv(results_dir / "analysis" / "anova.csv")
    interaction_rows = interactions.loc[
        (interactions["source"].str.contains(":")) & (interactions["p"] < 0.05)
    ]
    residual_df = int(
        interactions.loc[interactions["source"] == "residual", "df"].iloc[0]
    )
    paired_interaction_p = float(
        interactions.loc[
            (interactions["metric"] == "PassiveVsHoldPct")
            & (interactions["source"] == "fee:sigma"),
            "p",
        ].iloc[0]
    )

    residual_accounting = float(raw["AccountingErrorB"].abs().max())
    residual_a = float(raw["ReserveErrorA"].abs().max())
    residual_b = float(raw["ReserveErrorB"].abs().max())
    price = mean("S1", "PriceRevaluationB")
    swap = mean("S1", "SwapNonFeeValueB")
    fee = mean("S1", "MarketFeeB")
    net = mean("S1", "LPNetIncomeB")

    return pd.DataFrame(
        [
            {
                "feedback_id": 1,
                "feedback": "损失的比较对象不清楚",
                "revision": "固定 1 份份额对照投资者 + 标准 A/B 持币基准 + 理想无常损失",
                "key_metrics": (
                    "PassiveShareB, PassiveHoldB, PassiveHoldShortfallB, "
                    "PassiveVsHoldPct, PassivePnlB, LossB, TheoryIL"
                ),
                "artifacts": "图 3；表 key_metrics.csv；数据 scenario_summary.csv",
                "actual_result": (
                    f"S1–S8 的 PassiveVsHoldPct 从 {passive_min:+.2f} 到 {passive_max:+.2f} pp；"
                    f"S1 入池 {mean('S1', 'PassiveShareB'):,.0f} B vs 持币 "
                    f"{mean('S1', 'PassiveHoldB'):,.0f} B；TheoryIL 随波动从 "
                    f"{theory_low:.2f}% 升到 {theory_high:.2f}%。"
                ),
            },
            {
                "feedback_id": 2,
                "feedback": "外部币价只改账面数字",
                "revision": (
                    "每小时更新外部价并执行套利（25 B 固定成本、每小时最多一笔），"
                    "套利改变储备与后续报价"
                ),
                "key_metrics": (
                    "ArbTrades, ArbNetProfitB, ArbGapNarrowed, SwapNetA, ReserveA, PoolPrice"
                ),
                "artifacts": "图 2；表 key_metrics.csv、arb_control_effects.csv",
                "actual_result": (
                    f"ArbTrades 均值 S1 {arb_s1:.1f}、S3 {arb_s3:.1f}；"
                    "ArbGapNarrowed 与 ArbTrades 相等；S1−ArbOffS1 的 "
                    f"PassiveVsHoldPct 配对差 {arb_control['mean_diff']:+.2f} pp"
                    f"（95% CI [{arb_control['ci95_low']:+.2f}, "
                    f"{arb_control['ci95_high']:+.2f}]）。"
                ),
            },
            {
                "feedback_id": 3,
                "feedback": "大单变多时总下单量也变多",
                "revision": "高清大单在同方向内重分配，保持笔数与名义 A 总量；大单数 = round(20%×N)",
                "key_metrics": "OrderDemandA, OrderDemandAtoB, AtoBOrders, VolumeA, LargeCount",
                "artifacts": "图 6；表 key_metrics.csv；数据 big_order_conservation.csv",
                "actual_result": (
                    f"RunID 1 每方向笔数 A→B {count_ab:,} / B→A {count_ba:,}，高清后不变；"
                    f"名义 A {notional_ab:,.0f} / {notional_ba:,.0f} 不变；大单数 "
                    f"{large_ab} / {large_ba}；30 日历平均 LargeCount S1 "
                    f"{mean('S1', 'LargeCount'):.1f}→S2 {mean('S2', 'LargeCount'):.1f}，"
                    f"但 OrderDemandA 恒为 {mean('S1', 'OrderDemandA'):,.0f}。"
                ),
            },
            {
                "feedback_id": 4,
                "feedback": "每组只跑 10 次",
                "revision": "30 份共同日历、同日历配对区间、效应量、2×2×2 交互与经典 ANOVA",
                "key_metrics": "全因子主效应 / 交互 / ANOVA",
                "artifacts": "图 4、5、7；表 factorial_effects.csv、anova_key.csv",
                "actual_result": (
                    "共同 30 日历配对 "
                    f"{int(alignment['equivalent_count'])}/{int(alignment['family_size'])} "
                    f"等价；ANOVA 残差 df = {residual_df}；经典 ANOVA "
                    f"显著交互 {len(interaction_rows)} 项；同日历配对下费率×波动对 "
                    f"PassiveVsHoldPct 的交互 {float(interaction['estimate']):+.3f} pp"
                    f"（95% CI [{float(interaction['ci95_low']):+.3f}, "
                    f"{float(interaction['ci95_high']):+.3f}]），但经典 ANOVA "
                    f"p={paired_interaction_p:.3f}，幅度很小。"
                ),
            },
            {
                "feedback_id": 5,
                "feedback": "把「手续费减理论损失」当净收益",
                "revision": "池级损益恒等式 + 储备/损益核账残差",
                "key_metrics": (
                    "LPNetIncomeB, PriceRevaluationB, SwapNonFeeValueB, MarketFeeB, "
                    "ReserveErrorA, ReserveErrorB, AccountingErrorB"
                ),
                "artifacts": "图 10；表 key_metrics.csv；数据 accounting_decomposition.csv",
                "actual_result": (
                    f"恒等式残差 |AccountingErrorB| 最大 {residual_accounting:.2e} B，"
                    f"ReserveErrorA/B 最大 {residual_a:.2e}/{residual_b:.2e} B（阈值 1e-6）；"
                    f"S1 分解：价格重估 {price:,.0f} + 成交净变动 {swap:,.0f} + "
                    f"留池手续费 {fee:,.0f} = {net:,.0f} B。"
                ),
            },
        ]
    )


def _write_tables(results_dir: Path, tables_dir: Path, data_dir: Path) -> pd.DataFrame:
    tables_dir.mkdir(parents=True, exist_ok=True)
    summary = _read_csv(results_dir / "python" / "common" / "方案汇总.csv")
    _write_csv(_key_metrics_table(summary), tables_dir / "key_metrics.csv")
    shutil.copyfile(
        results_dir / "analysis" / "factorial_effects.csv",
        tables_dir / "factorial_effects.csv",
    )
    _write_csv(_anova_key_table(results_dir), tables_dir / "anova_key.csv")
    shutil.copyfile(
        data_dir / "independent_welch_summary.csv",
        tables_dir / "independent_welch_summary.csv",
    )
    _write_csv(_extreme_summary(results_dir), tables_dir / "extreme_checks.csv")
    closure = _closure_table(results_dir)
    _write_csv(closure, tables_dir / "teacher_feedback_closure.csv")
    return closure


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------


def _run_figures(
    scripts_dir: Path,
    data_dir: Path,
    figures_dir: Path,
    python_executable: str,
) -> None:
    figures_dir.mkdir(parents=True, exist_ok=True)
    for script_name, output_name in FIGURE_SCRIPTS:
        script = scripts_dir / script_name
        if not script.exists():
            raise FileNotFoundError(f"缺少画图脚本 {script}")
        completed = subprocess.run(
            [
                python_executable,
                str(script),
                "--data-dir",
                str(data_dir),
                "--out",
                str(figures_dir / output_name),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(
                f"画图脚本 {script_name} 失败：\n{completed.stderr or completed.stdout}"
            )


# ---------------------------------------------------------------------------
# Animation
# ---------------------------------------------------------------------------


def _setup_matplotlib() -> Any:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager

    for path in [
        Path("C:/Windows/Fonts/msyh.ttc"),
        Path("C:/Windows/Fonts/simhei.ttf"),
    ]:
        if path.exists():
            with contextlib.suppress(Exception):
                font_manager.fontManager.addfont(str(path))
    plt.rcParams.update(
        {
            "font.sans-serif": ["Microsoft YaHei", "SimHei", "DejaVu Sans"],
            "font.family": "sans-serif",
            "axes.unicode_minus": False,
            "figure.facecolor": "#fcfcfb",
            "axes.facecolor": "#fcfcfb",
            "savefig.facecolor": "#fcfcfb",
            "axes.grid": True,
            "grid.color": "#e1e0d9",
            "axes.spines.top": False,
            "axes.spines.right": False,
        }
    )
    return plt


def _render_gif_frame(plt: Any, frame: pd.DataFrame, index: int, scenario: str, seed: int) -> Any:
    colors = {"a": "#2a78d6", "b": "#eb6834", "external": "#52514e", "pool": "#1a5fb4"}
    subset = frame.iloc[: index + 1]
    current = frame.iloc[index]
    time = frame["time_h"].to_numpy()

    fig, axes = plt.subplots(3, 1, figsize=(9.0, 6.8), sharex=True)
    axes[0].plot(subset["time_h"], subset["reserve_a"] / 1e6, color=colors["a"], label="储备 A")
    axes[0].plot(subset["time_h"], subset["reserve_b"] / 1e6, color=colors["b"], label="储备 B")
    axes[0].plot(
        [current["time_h"]],
        [current["reserve_a"] / 1e6],
        marker="o",
        color=colors["a"],
        markersize=6,
    )
    axes[0].plot(
        [current["time_h"]],
        [current["reserve_b"] / 1e6],
        marker="o",
        color=colors["b"],
        markersize=6,
    )
    axes[0].set_ylabel("储备（百万枚）")
    axes[0].legend(loc="upper left", ncol=2)
    axes[0].set_ylim(0, max(frame["reserve_a"].max(), frame["reserve_b"].max()) / 1e6 * 1.08)

    axes[1].plot(
        subset["time_h"], subset["external_price"], color=colors["external"], label="外部价"
    )
    axes[1].plot(subset["time_h"], subset["pool_price"], color=colors["pool"], label="池内价")
    axes[1].plot(
        [current["time_h"]], [current["pool_price"]], marker="o", color=colors["pool"], markersize=6
    )
    axes[1].set_ylabel("价格（B/A）")
    axes[1].legend(loc="upper left", ncol=2)
    axes[1].set_ylim(
        frame["external_price"].min() * 0.97, frame["external_price"].max() * 1.03
    )

    axes[2].plot(
        subset["time_h"], subset["passive_share_b"], color=colors["a"], label="入池 1 份价值"
    )
    axes[2].plot(
        subset["time_h"], subset["passive_hold_b"], color=colors["b"], label="持币基准"
    )
    axes[2].set_ylabel("固定份额价值（B）")
    axes[2].set_xlabel("小时")
    axes[2].legend(loc="upper left", ncol=2)
    axes[2].set_ylim(
        min(frame["passive_share_b"].min(), frame["passive_hold_b"].min()) * 0.97,
        max(frame["passive_share_b"].max(), frame["passive_hold_b"].max()) * 1.03,
    )

    for axis in axes:
        axis.axvline(current["time_h"], color="#c3c2b7", linestyle="--", linewidth=1.0)
        axis.set_xlim(0, time.max())
    axes[0].set_title(
        f"{scenario} · seed {seed} · t = {current['time_h']:.0f} h\n"
        f"套利累计 {int(current['arb_trades'])} 笔 · 累计手续费 "
        f"{current['market_fee_b']:,.0f} B",
        loc="left",
        fontsize=11,
    )
    fig.tight_layout()
    return fig


def _write_trajectory_gif(results_dir: Path, out_path: Path) -> None:
    snapshots = _read_csv(results_dir / "python" / "common" / "snapshots.csv")
    candidates = snapshots.loc[snapshots["scenario"] == "S3"]
    scenario = "S3"
    if candidates.empty:
        candidates = snapshots
        scenario = str(snapshots["scenario"].iloc[0])
    seed = int(sorted(candidates["seed"].unique())[0])
    frame = (
        candidates.loc[candidates["seed"] == seed]
        .sort_values("time_h")
        .reset_index(drop=True)
    )
    if len(frame) < 2:
        raise ValueError("快照不足以生成动画")

    plt = _setup_matplotlib()
    from PIL import Image

    indices = sorted({int(value) for value in np.linspace(0, len(frame) - 1, 60)})
    images: list[Image.Image] = []
    for index in indices:
        fig = _render_gif_frame(plt, frame, index, scenario, seed)
        buffer = io.BytesIO()
        fig.savefig(buffer, format="png", dpi=80, bbox_inches="tight")
        plt.close(fig)
        buffer.seek(0)
        image = Image.open(buffer).convert("P", palette=Image.Palette.ADAPTIVE, colors=128)
        images.append(image.copy())

    out_path.parent.mkdir(parents=True, exist_ok=True)
    images[0].save(
        out_path,
        save_all=True,
        append_images=images[1:],
        duration=130,
        loop=0,
        optimize=True,
        disposal=2,
    )


# ---------------------------------------------------------------------------
# Markdown outputs
# ---------------------------------------------------------------------------


def _simio_material_list(manifest: dict[str, Any]) -> str:
    model_file = manifest.get("model_file", "simio/model/DeFiPool_Revised_20261127.spfx")
    model_hash = manifest.get("model_sha256", "（见 manifest）")
    simio_version = manifest.get("simio_version", "21.298.57236.0")
    return f"""# Simio 3D 演示素材清单与录屏说明

## 1. 模型与实验

- 模型：`{model_file}`（Git LFS）
- 模型 SHA256：`{model_hash}`
- Simio 版本：`{simio_version}`
- 实验：`Revised_S1` … `Revised_S8`、`Revised_ArbOffS1`、`Revised_ArbOffS3`
- 推荐演示实验：`Revised_S3`（5% 波动，套利活跃，价差与储备变化最明显）
- 正式证据：`simio/results/revised/common/`、`simio/results/revised/independent/`

## 2. 3D 装饰文件

模型包 `Data/` 内已包含：

| 文件 | 用途 |
| --- | --- |
| `Data/Geometry/DeFiPool_3D_Decoration.glb.s3d` | 池 / 场景 3D 装饰模型 |
| `Data/Textures/DeFiPool_3D_Decoration.png` | 主贴图 |
| `Data/Textures/DeFiPool_3D_Decoration1.png` … `DeFiPool_3D_Decoration6.png` | 分面贴图 |
| `Data/Thumbnails/DeFiPool_3D_Decoration.glb.png` | 缩略图 |
| `Data/Geometry/Resource.s3d`、`Server.s3d`、`Sink.s3d`、`Source.s3d` | Simio 原生对象 3D 形状 |

模型内嵌四张输入表（`TradeInputs`、`AddInputs`、`RemoveInputs`、
`MarketInputs`），运行时读取模型内表。仓库 `simio/inputs/*.csv` 只是旧基准子集，
不能替代运行包。

## 3. 打开与检查 3D

1. 用 Simio `{simio_version}` 打开 `{model_file}`。
2. 在 `Facility` 窗口切换到 3D 视图（`View → 3D`），确认
   `DeFiPool_3D_Decoration.glb.s3d` 已加载、贴图无缺失。
3. 检查 `Experiments` 中 10 个实验及 30 个 `Seed20261026` … `Seed20261055` 场景。
4. 演示前用 `simio/run_pack/RUNBOOK.md` 导入对应日历；共同 / 独立 / 极端运行包
   不能混用。

## 4. 运行与录屏步骤

1. 选择 `Revised_S3`，`Active` 场景保留一个代表性 `CalendarRun`（例如 RunID 1）。
2. 设置动画速度（建议 8–20×），点击 `Run`。
3. 录制 60–90 秒，覆盖：
   - 实体从 `Source` 进入、在池对象前排队（处理时长为 0，无实际等待）；
   - 每小时市场时钟更新、套利执行后价格与储备变化；
   - 期末 67 项响应与 3D 场景。
4. 录屏建议 1920×1080、30 fps；Windows 可用 Xbox Game Bar（`Win+G`）或 OBS。
5. 录制后如需要，用 `simio/run_pack/export_simio_results.py` 导出响应宽表；
   3D 动画不产生逐小时快照。

## 5. 与 Python 动画的对照讲法

- 左屏：`presentation/animations/pool_trajectory.gif`（Python salabim 的 169 条
  小时快照）——展示储备、池内价 / 外部价、固定 1 份份额价值，是**数据真值**。
- 中屏：`presentation/animations/salabim_facility_view.gif`（salabim 设施视图）——
  与 Simio Facility 同名布局：四类事件源、流动性池、四个出口、8 项实时指标，
  以及按增量生成的实体流；由 `salabim_facility_view.py` 复现。
- 右屏：Simio 3D 录屏——展示实体流、池对象布局与 3D 装饰，是**过程直观**。
- 讲解口径：两套实现共享同一建模规范与同一批共同日历；事件顺序都是
  “市场更新（含套利）> LP 添加 / 移除 > 普通交易”，处理时长为 0。
- 注意：Simio 宽表只导出期末 67 项响应，**没有小时快照导出**；不要把 3D 录屏
  当作逐小时数值证据。逐小时曲线以 Python 快照与共同日历配对统计为准。

## 6. 已知限制

- Simio 无小时快照导出；X4 的撤出瞬间中间快照不可得，只能按期末 `Shares=1`、
  `LPShortfall>0`、储备 > 0 与 `ReserveErrorA/B ≤ 1e-6` 断言。
- X6 的 `TheoryIL` 下界用 0.9999（p=1e12、初始价 2.0 时解析值约 0.99999717）。
- 运行极端值包会替换内存输入表；未保存 `.spfx` 时磁盘模型 SHA256 不变，重跑
  共同 / 独立证据前需重新导入对应运行包。
- 动画为代表性单日历演示，不代表全部 30 个日历的均值。
"""


def _md_cell(value: object) -> str:
    """把表格单元格里的管道符与换行转义，避免破坏 Markdown 表格。"""
    return str(value).replace("|", "\\|").replace("\n", " ")


def _teacher_feedback_markdown(closure: pd.DataFrame, welch: pd.DataFrame) -> str:
    overall = welch.loc[welch["scope"] == "overall"].iloc[0]
    lines = [
        "# 教师五条反馈闭环",
        "",
        "本表逐条对应 `docs/modeling-spec.md` §10。图、表与数据均在 "
        "`presentation/figures/`、`presentation/tables/`、`presentation/data/`。",
        "",
        "| # | 教师反馈 | 修订机制 | 关键指标 | 图表 / 表 | 实际结果 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for row in closure.itertuples():
        lines.append(
            f"| {row.feedback_id} | {_md_cell(row.feedback)} | {_md_cell(row.revision)} | "
            f"{_md_cell(row.key_metrics)} | {_md_cell(row.artifacts)} | "
            f"{_md_cell(row.actual_result)} |"
        )
    lines.extend(
        [
            "",
            "## 口径说明",
            "",
            "- 所有数字来自已归档的 Python 共同日历 300 次结果（8 方案 × 30 日历 = 240，"
            "加 ArbOffS1/S3 各 30 = 60）与 Simio 共同 / 独立 300 次结果，不重新抽样、不手填。",
            "- 边界场景（X1–X10）独立归档，不进入主实验均值、配对区间或置信区间。",
            f"- 独立 Welch 只作复核：{int(overall['equivalent'])} 等价 / "
            f"{int(overall['inconclusive'])} 不确定 / {int(overall['differs'])} 不同；"
            "n=30 非配对检验对 1% δ 的功效有限，未等价不等于实现不一致。",
        ]
    )
    return "\n".join(lines) + "\n"


def _presentation_readme(
    closure: pd.DataFrame,
    welch: pd.DataFrame,
    alignment: dict[str, Any],
    manifest: dict[str, Any],
    cross: pd.DataFrame,
) -> str:
    overall = welch.loc[welch["scope"] == "overall"].iloc[0]
    simio_version = manifest.get("simio_version", "21.298.57236.0")
    model_file = manifest.get("model_file", "simio/model/DeFiPool_Revised_20261127.spfx")
    equivalent = int(alignment["equivalent_count"])
    family = int(alignment["family_size"])
    cross_equivalent = int(cross["equivalent"].sum()) if not cross.empty else 0
    cross_total = int(len(cross))
    return f"""# Presentation 交付包（T11）

> 本目录不包含 PPT / slides 源文件。它提供 slides 同学可直接使用的图、表、动画、
> 每图讲法、复现命令与已知限制。所有数字来自已归档结果，不重新跑仿真。

## 0. 一句话结论

两套实现共享同一建模规范与共同日历：**共同日历配对主门槛
{equivalent}/{family} 等价**；独立日历非配对 Welch 复核为
**{int(overall['equivalent'])} 等价 / {int(overall['inconclusive'])} 不确定 /
{int(overall['differs'])} 不同**，属 n=30 对 1% δ 的功效限制，
**没有系统性差异证据**；极端值 X1–X10 双实现全部通过。

## 1. 目录

| 路径 | 内容 |
| --- | --- |
| `data/` | 画图所需最小数据（方案汇总、代表性快照、效应表、ANOVA、Welch、极端值、对齐摘要） |
| `tables/` | `key_metrics.csv`、`factorial_effects.csv`、`anova_key.csv`、`independent_welch_summary.csv`、`extreme_checks.csv`、`teacher_feedback_closure.csv` |
| `figures/` | 10 张 PNG，中文标签、统一配色、直接标注 |
| `scripts/` | 每图一个独立脚本，带 PEP 723 inline dependency metadata |
| `animations/` | `pool_trajectory.gif`、`salabim_facility_view.mp4` / `.gif`、`salabim_walkthrough.py`、`salabim_facility_view.py`、`simio_3d_material_list.md` |
| `teacher_feedback_closure.md` | 教师五条反馈逐条闭环 |

## 2. 建议 slide 顺序（14 页）

| # | 页面 | 使用产物 | 一句讲法 |
| --- | --- | --- | --- |
| 1 | 封面与决策问题 | — | 7 天内 LP 入池是否优于持币？费率、波动、大单如何影响？ |
| 2 | 双实现与规范架构 | `fig01_architecture.png` | 一份规范、两套实现、同一批日历，验收看统计等价而非逐格一致。 |
| 3 | 方案网格与 30 日历 | `tables/key_metrics.csv` | 2×2×2 全因子 + 两个关闭套利对照，每个方案 30 份共同日历。 |
| 4 | 外部价与池内价 | `fig02_price_paths.png` | 套利把池内价拉回外部价；高波动下价差与套利笔数都更大。 |
| 5 | 入池 vs 持币 | `fig03_passive_vs_hold.png` | 固定 1 份份额对照：高波动方案入池明显少于持币。 |
| 6 | 费率效应 | `fig04_fee_effect.png` | 费率 0.3%→0.5% 显著抬高手续费，但入池相对持币的改善有限。 |
| 7 | 波动效应与交互 | `fig05_volatility_effect.png`、`fig07_interaction.png` | 波动 2%→5% 是入池表现恶化的主因；同日历配对下费率×波动交互幅度很小，经典 ANOVA 未列为显著。 |
| 8 | 大单效应与守恒 | `fig06_big_order.png` | 大单占比提高只改规模分布，每方向笔数与名义 A 总量守恒。 |
| 9 | 全因子与 ANOVA | `tables/anova_key.csv`、`factorial_effects.csv` | 手续费、波动、大单的主效应与少数交互；残差自由度见 `anova_key.csv`。 |
| 10 | LP 净收益会计 | `fig10_accounting.png` | 净收益 = 价格重估 + 成交净变动 + 留池手续费，残差远低于 1e-6 阈值。 |
| 11 | 统计等价 | `fig08_equivalence.png` | 主门槛 {equivalent}/{family}；独立 Welch {int(overall['equivalent'])}/{int(overall['inconclusive'])}/{int(overall['differs'])}，不能写成全部通过。 |
| 12 | 极端值与稳健性 | `fig09_extreme_matrix.png` | X1–X10 在 Python 与 Simio 两侧全部通过。 |
| 13 | 过程演示 | `animations/pool_trajectory.gif`、`animations/salabim_facility_view.gif`、Simio 3D 录屏 | 左侧数据真值，中间 salabim 设施视图（过程 + 实时指标），右侧 Simio 3D 直观。 |
| 14 | 结论、限制与建议 | `README.md` §4 | 波动是主风险；费率是收益杠杆；大单守恒支持方案可比。 |

## 3. 关键结论与 caveat

- **主门槛**：8 个正式方案 × 60 项指标 = {int(alignment['family_size'])} 个组合，
  共同日历配对 TOST 全部等价（{int(alignment['equivalent_count'])}/{int(alignment['family_size'])}）；
  BH-FDR q=0.05 拒绝 {int(alignment['bh_reject_count'])} 项；关键指标 Bonferroni 0 失败。
- **独立复核**：{int(overall['equivalent'])} 等价 / {int(overall['inconclusive'])} 不确定 /
  {int(overall['differs'])} 不同（共 {int(overall['total'])}）。点估计落在 δ 内的有
  {int(overall['point_within_delta'])} 项，其余主要因区间过宽未判等价。
  **不要把独立 Welch 写成全部通过**；它是 n=30 非配对检验，对 1% δ 功效有限，
  只作复核，不替代主门槛。
- **跨实现效应**：{cross_equivalent}/{cross_total} 等价（`analysis/cross_implementation_effects.csv`）。
- **边界场景**：X1–X10 独立归档，**不混入**主实验均值、配对区间或置信区间。
- **模型版本**：Simio `{simio_version}`，模型 `{model_file}`。

## 4. 每图讲法

1. **fig01 架构**：上方是唯一真相建模规范；左右两套实现都读同一批共同日历；
   下方验收同时看共同配对、独立复核与极端值。
2. **fig02 价格路径**：灰线外部价、蓝线池内价；套利每小时至多一笔，利润严格
   大于 25 B 才执行，价差被持续收窄。
3. **fig03 入池 vs 持币**：PassiveVsHoldPct 为负表示入池期末价值低于持币；
   高波动方案（S3/S4/S7/S8）明显为负，低波动方案接近 0。
4. **fig04 费率效应**：同日历配对差（高费率 − 低费率）；手续费显著上升，
   PassiveVsHoldPct 有改善，具体数值以图内区间为准。
5. **fig05 波动效应**：同日历配对差（高波动 − 低波动）；PassiveVsHoldPct
   下降、TheoryIL 上升，具体数值以图内区间为准。
6. **fig06 大单守恒**：每方向笔数与名义 A 总量在高清前后完全一致；变的是大单数
   与规模分布。
7. **fig07 交互**：2×2 单元格均值；两条线近似平行。同日历配对交互项幅度很小，
   经典 ANOVA 未利用配对；实用意义有限。
8. **fig08 等价**：左边主门槛 {equivalent}/{family}；右边独立 Welch
   {int(overall['equivalent'])}/{int(overall['inconclusive'])}/{int(overall['differs'])}，明确功效限制。
9. **fig09 极端值矩阵**：X1–X10 × Python/Simio，单元格为通过数/检查数。
10. **fig10 会计分解**：堆叠三项分解，黑菱形为 LPNetIncomeB；三项和与合计的
    残差远低于 1e-6 阈值。

## 5. 复现命令

```bash
# 1) Python 共同 / 独立日历（一次性证据运行，默认测试不跑 300 次）
uv run python -m defi_pool_simulator run --calendar common --scenarios all --output-dir simio/results/revised/python/common
uv run python -m defi_pool_simulator run --calendar python_independent --scenarios all --output-dir simio/results/revised/python/independent

# 2) Simio 运行：按 simio/run_pack/RUNBOOK.md 导入四张表并导出宽表 + manifest

# 3) 统计等价、全因子 / ANOVA、独立 Welch
uv run python -m defi_pool_simulator validate \\
  --python simio/results/revised/python/common/Python逐次运行结果.csv \\
  --simio simio/results/revised/common/Simio逐次运行结果.csv \\
  --manifest simio/results/revised/common/manifest.json \\
  --calendar-dir simio/run_pack/common \\
  --output-dir simio/results/revised/alignment/common

uv run python -m defi_pool_simulator analyze \\
  --common-python simio/results/revised/python/common/Python逐次运行结果.csv \\
  --common-simio simio/results/revised/common/Simio逐次运行结果.csv \\
  --independent-python simio/results/revised/python/independent/Python逐次运行结果.csv \\
  --independent-simio simio/results/revised/independent/Simio逐次运行结果.csv \\
  --output-dir simio/results/revised/analysis

# 4) 极端值与灵敏度
uv run python -m defi_pool_simulator extreme --output-dir simio/results/revised/extreme/python
uv run python -m defi_pool_simulator sensitivity --output-dir simio/results/revised/extreme/sensitivity

# 5) 构建 presentation（--skip-animation 可跳过 GIF，快速测试）
uv run python -m defi_pool_simulator presentation --out-dir presentation --skip-animation

# 6) 重新生成 salabim 设施视图（MP4 + GIF，需 ffmpeg）
uv run --script presentation/animations/salabim_facility_view.py --gif

# 7) 单张图独立运行（改标签 / 颜色 / 子集）
uv run --script presentation/scripts/plot_02_price_paths.py \\
  --data-dir presentation/data --out /tmp/fig02.png --scenarios S1,S3
uv run --script presentation/scripts/plot_03_passive_vs_hold.py \\
  --data-dir presentation/data --out /tmp/fig03.png --scenarios S1,S3,S5,S7 --color "#2a78d6"
```

## 6. 已知限制

- **Simio 无小时快照导出**：169 条小时快照只来自 Python salabim；Simio 宽表是期末
  67 项响应。跨实现的逐小时曲线不可得。
- **X4 中间快照不可得**：超额撤出的瞬间比例储备无法从宽表断言；只能按期末
  `Shares=1`、`LPShortfall>0`、储备 > 0 与核账残差验证。
- **X6 下界**：`TheoryIL` 下界按 0.9999 报告；p=1e12、初始价 2.0 时解析值约
  0.99999717。
- **Simio 版本**：`{simio_version}`；旧文档中的 20.290 / 20.290.53766.0 已过时。
- **内嵌表与仓库旧 CSV 差异**：修订版模型内嵌四张输入表（约 60,506 / 2,523 /
  1,698 / 5,239 行，含历史边界日历），仓库 `simio/inputs/*.csv` 只覆盖旧 11-06
  基准子集，不能用来重放 30 个正式日历。
- **独立 Welch 功效**：n=30 非配对、δ=1% 时区间较宽；
  {int(overall['equivalent'])}/{int(overall['inconclusive'])}/{int(overall['differs'])}
  的正确解读是“没有证据表明存在系统性差异”，不是“已证明全部等价”。
- **ANOVA 假设**：平衡设计固定效应模型，假设观测独立同分布；配对稳健性由同日历
  配对区间单独承担。
- **动画代表性**：`pool_trajectory.gif` 与 `salabim_facility_view.gif` 均取 S3 单个
  代表性日历（seed 20261026），不代表 30 日历均值；设施视图只读取实时状态，
  不改变事件顺序或数值结果。
- **设施视图依赖 ffmpeg**：`salabim_facility_view.py` 先写逐帧 PNG，再由 ffmpeg
  编码为 MP4 / GIF；无 ffmpeg 时可用 `--interactive` 直接打开实时窗口。
- **字体**：Windows 使用 Microsoft YaHei / SimHei；若环境缺字，matplotlib 回退到
  DejaVu Sans，中文会显示方块。

## 7. 教师五条反馈闭环

见 `teacher_feedback_closure.md` 与 `tables/teacher_feedback_closure.csv`。五条反馈
分别对应：无常损失参照组合、外部价格影响交易路径、高大单守恒、30 日历配对 /
交互 / ANOVA、LP 净收益会计恒等式。
"""


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def build_presentation_kit(
    results_dir: str | Path = "simio/results/revised",
    out_dir: str | Path = "presentation",
    *,
    run_pack_dir: str | Path | None = None,
    scripts_dir: str | Path | None = None,
    skip_animation: bool = False,
    skip_figures: bool = False,
    python_executable: str | None = None,
) -> None:
    """从归档证据构建 presentation 交付包。"""
    results = Path(results_dir).resolve()
    output = Path(out_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)

    if run_pack_dir is None:
        candidate = results.parents[1] / "run_pack"
        run_pack = candidate if candidate.exists() else None
    else:
        run_pack = Path(run_pack_dir).resolve()

    if scripts_dir is None:
        scripts = Path(__file__).resolve().parents[2] / "presentation" / "scripts"
    else:
        scripts = Path(scripts_dir).resolve()

    data_dir = output / "data"
    tables_dir = output / "tables"
    figures_dir = output / "figures"
    animations_dir = output / "animations"

    _prepare_data(results, data_dir, run_pack)
    closure = _write_tables(results, tables_dir, data_dir)

    if not skip_figures:
        _run_figures(
            scripts,
            data_dir,
            figures_dir,
            python_executable or sys.executable,
        )

    manifest_path = results / "common" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    welch = _read_csv(data_dir / "independent_welch_summary.csv")
    alignment = json.loads((data_dir / "alignment_summary.json").read_text(encoding="utf-8"))
    # 派生分析表：直接读取并注明来源，原始结果已由 _prepare_data 通过 contract 校验。
    cross = _read_csv(results / "analysis" / "cross_implementation_effects.csv")

    _write_text(
        _presentation_readme(closure, welch, alignment, manifest, cross), output / "README.md"
    )
    _write_text(
        _teacher_feedback_markdown(closure, welch),
        output / "teacher_feedback_closure.md",
    )

    if not skip_animation:
        _write_trajectory_gif(results, animations_dir / "pool_trajectory.gif")
        _write_text(_simio_material_list(manifest), animations_dir / "simio_3d_material_list.md")
        source = Path(__file__).resolve().parents[2] / "presentation" / "animations"
        walkthrough = source / "salabim_walkthrough.py"
        target = animations_dir / "salabim_walkthrough.py"
        animations_dir.mkdir(parents=True, exist_ok=True)
        if walkthrough.exists() and walkthrough.resolve() != target.resolve() or not target.exists() and walkthrough.exists():
            shutil.copyfile(walkthrough, target)
