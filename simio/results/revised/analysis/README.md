# 全因子、ANOVA 与独立复核分析

- 生成时间：2026-12-04T00:58:32.611969+00:00
- 主分析来源：Python 共同日历（`simio/results/revised/python/common/Python逐次运行结果.csv`）
- 跨实现参照：Simio 共同日历（`simio/results/revised/common/Simio逐次运行结果.csv`）
- Python 独立：`simio/results/revised/python/independent/Python逐次运行结果.csv`
- Simio 独立：`simio/results/revised/independent/Simio逐次运行结果.csv`

## 产出规模

| 产物 | 行数 | 说明 |
| --- | ---: | --- |
| `cell_means.csv` | 480 | 8 方案 × 60 指标 |
| `factorial_effects.csv` | 480 | 7 个正式对比 + grand mean 参考行 × 指标 |
| `anova.csv` | 480 | 60 指标 × 8 个来源 |
| `independent_welch.csv` | 480 | 独立日历 Welch（complete） |
| `arb_control_effects.csv` | 10 | S1−ArbOffS1 与 S3−ArbOffS3 |
| `cross_implementation_effects.csv` | 480 | Python vs Simio 效应差 |

## 全因子结论

效应方向按 estimate 的符号汇总在 `summary.json` 的 `effect_directions`。
显著交互（ANOVA p < 0.05）如下：

| 指标 | 来源 | F | p | partial η² |
| --- | --- | ---: | ---: | ---: |
| `FeeTokenA` | `fee:sigma` | 19.95 | 1.243e-05 | 0.07918 |
| `ArbTrades` | `fee:sigma` | 6.126 | 0.01404 | 0.02573 |
| `ArbGapNarrowed` | `fee:sigma` | 6.126 | 0.01404 | 0.02573 |
| `ArbFeeMarketB` | `fee:sigma` | 11.66 | 0.0007533 | 0.04786 |

主效应显著项：

| 指标 | 来源 | F | p | partial η² |
| --- | --- | ---: | ---: | ---: |
| `Success` | `mix` | 4.626 | 0.03252 | 0.01955 |
| `SlipReject` | `fee` | 9.973 | 0.001799 | 0.04122 |
| `SlipReject` | `mix` | 121 | 6.317e-23 | 0.3428 |
| `VolumeA` | `fee` | 4.533 | 0.03431 | 0.01916 |
| `VolumeA` | `mix` | 103.4 | 2.526e-20 | 0.3083 |
| `FeeB` | `fee` | 201.3 | 2.566e-33 | 0.4646 |
| `FeeB` | `mix` | 4.227 | 0.04089 | 0.0179 |
| `ReserveA` | `sigma` | 8.869 | 0.003208 | 0.03682 |
| `TheoryIL` | `sigma` | 55.54 | 1.804e-12 | 0.1932 |
| `LossB` | `sigma` | 28.26 | 2.493e-07 | 0.1086 |
| `SmallCount` | `mix` | 2053 | 3.299e-117 | 0.8984 |
| `SmallAvgSlip` | `fee` | 2.107e+05 | 0 | 0.9989 |
| `SmallAvgSlip` | `mix` | 271.9 | 6.014e-41 | 0.5396 |
| `MediumAvgSlip` | `fee` | 2209 | 1.523e-120 | 0.905 |
| `MediumAvgSlip` | `mix` | 271.8 | 6.094e-41 | 0.5395 |
| `LargeCount` | `mix` | 1.765e+04 | 6.905e-221 | 0.987 |
| `LargeAvgSlip` | `fee` | 75.52 | 6.64e-16 | 0.2456 |
| `LargeAvgSlip` | `mix` | 669.9 | 2.389e-70 | 0.7428 |
| `LargeFailures` | `fee` | 9.973 | 0.001799 | 0.04122 |
| `LargeFailures` | `mix` | 121 | 6.317e-23 | 0.3428 |
| `RejectPct` | `fee` | 10.49 | 0.001379 | 0.04324 |
| `RejectPct` | `mix` | 126.6 | 1.013e-23 | 0.353 |
| `SwapNetA` | `sigma` | 10.14 | 0.001654 | 0.04186 |
| `FeeTokenA` | `fee` | 833.3 | 9.629e-79 | 0.7822 |
| `FeeTokenA` | `sigma` | 325.8 | 4.338e-46 | 0.5841 |
| `FeeTokenB` | `fee` | 122.2 | 4.299e-23 | 0.345 |
| `FeeTokenB` | `sigma` | 34.88 | 1.241e-08 | 0.1307 |
| `SwapNonFeeValueB` | `sigma` | 572.5 | 1.409e-64 | 0.7116 |
| `ArbTrades` | `fee` | 82.91 | 4.085e-17 | 0.2633 |
| `ArbTrades` | `sigma` | 406.8 | 6.116e-53 | 0.6368 |
| `ArbNetProfitB` | `sigma` | 400.7 | 1.87e-52 | 0.6333 |
| `ArbGapNarrowed` | `fee` | 82.91 | 4.085e-17 | 0.2633 |
| `ArbGapNarrowed` | `sigma` | 406.8 | 6.116e-53 | 0.6368 |
| `ArbFeeMarketB` | `fee` | 98.79 | 1.276e-19 | 0.2986 |
| `ArbFeeMarketB` | `sigma` | 187.3 | 1.181e-31 | 0.4467 |
| `CustomerFeeMarketB` | `fee` | 201.1 | 2.716e-33 | 0.4643 |
| `CustomerFeeMarketB` | `mix` | 4.2 | 0.04155 | 0.01778 |
| `MarketFeeB` | `fee` | 154.8 | 1.468e-27 | 0.4002 |
| `MarketFeeB` | `sigma` | 42.57 | 4.238e-10 | 0.155 |
| `PassiveHoldShortfallB` | `sigma` | 26.5 | 5.618e-07 | 0.1025 |
| `PassiveVsHoldPct` | `sigma` | 48.86 | 2.9e-11 | 0.174 |
| `ReserveErrorB` | `mix` | 7.254 | 0.007592 | 0.03032 |

## 独立日历 Welch 复核

- family：480 个方案×指标
- 等价：82 / 480
- 等价比例：0.1708
- BH-FDR 拒绝（q=0.05）：80
- 点估计落在 δ 内：197 / 480；其中 115 个因 95% 区间过宽未判等价。
- 可解释判定：equivalent 82，inconclusive 398，differs 0。
- n=30 非配对检验对 1% δ 的功效限制；共同日历配对主门槛见 `alignment/common/summary.json`；跨实现效应 480/480 等价。

按指标汇总的未等价情况（passed / total）：

| 指标 | 等价方案数 | 说明 |
| --- | ---: | --- |
| `ArbFeeMarketB` | 0 / 8 | 未全部等价 |
| `ArbGapNarrowed` | 0 / 8 | 未全部等价 |
| `ArbNetProfitB` | 0 / 8 | 未全部等价 |
| `ArbTrades` | 0 / 8 | 未全部等价 |
| `Arrivals` | 0 / 8 | 未全部等价 |
| `AtoBOrders` | 0 / 8 | 未全部等价 |
| `CustomerFeeMarketB` | 0 / 8 | 未全部等价 |
| `ExternalPrice` | 0 / 8 | 未全部等价 |
| `FeeB` | 0 / 8 | 未全部等价 |
| `FeeTokenA` | 0 / 8 | 未全部等价 |
| `FeeTokenB` | 0 / 8 | 未全部等价 |
| `HoldInitialB` | 0 / 8 | 未全部等价 |
| `IdealPoolB` | 0 / 8 | 未全部等价 |
| `LPAdds` | 0 / 8 | 未全部等价 |
| `LPNetIncomeB` | 0 / 8 | 未全部等价 |
| `LPRemoves` | 0 / 8 | 未全部等价 |
| `LargeCount` | 0 / 8 | 未全部等价 |
| `LargeFailures` | 0 / 8 | 未全部等价 |
| `LossB` | 0 / 8 | 未全部等价 |
| `LpInA` | 0 / 8 | 未全部等价 |
| `LpInB` | 0 / 8 | 未全部等价 |
| `LpInValueB` | 0 / 8 | 未全部等价 |
| `LpOutA` | 0 / 8 | 未全部等价 |
| `LpOutB` | 0 / 8 | 未全部等价 |
| `LpOutValueB` | 0 / 8 | 未全部等价 |
| `MarketFeeB` | 0 / 8 | 未全部等价 |
| `MediumCount` | 0 / 8 | 未全部等价 |
| `OrderDemandA` | 0 / 8 | 未全部等价 |
| `OrderDemandAtoB` | 0 / 8 | 未全部等价 |
| `PassiveHoldB` | 0 / 8 | 未全部等价 |
| `PassiveHoldShortfallB` | 0 / 8 | 未全部等价 |
| `PassivePnlB` | 0 / 8 | 未全部等价 |
| `PassiveShareB` | 0 / 8 | 未全部等价 |
| `PassiveVsHoldPct` | 0 / 8 | 未全部等价 |
| `PoolPrice` | 0 / 8 | 未全部等价 |
| `PoolValueB` | 0 / 8 | 未全部等价 |
| `PriceRevaluationB` | 0 / 8 | 未全部等价 |
| `RejectPct` | 0 / 8 | 未全部等价 |
| `ReserveA` | 0 / 8 | 未全部等价 |
| `ReserveB` | 0 / 8 | 未全部等价 |
| `Shares` | 0 / 8 | 未全部等价 |
| `SlipReject` | 0 / 8 | 未全部等价 |
| `SmallCount` | 0 / 8 | 未全部等价 |
| `Success` | 0 / 8 | 未全部等价 |
| `SwapNetA` | 0 / 8 | 未全部等价 |
| `SwapNetB` | 0 / 8 | 未全部等价 |
| `SwapNonFeeValueB` | 0 / 8 | 未全部等价 |
| `TheoryIL` | 0 / 8 | 未全部等价 |
| `VolumeA` | 0 / 8 | 未全部等价 |
| `LargeAvgSlip` | 2 / 8 | 未全部等价 |

## 跨实现效应等价

- 效应/指标组合：480
- 等价：480 / 480
- 等价比例：1.0000

## 关闭套利对照

| 方案 | 对照 | 指标 | 配对差 | 95% CI |
| --- | --- | --- | ---: | --- |
| S1 | ArbOffS1 | `VolumeA` | -4893.63 枚 A | [-111914, 102126] |
| S1 | ArbOffS1 | `ReserveA` | -29094.2 枚 A | [-231211, 173022] |
| S1 | ArbOffS1 | `ReserveB` | 308886 枚 B | [-620672, 1.23844e+06] |
| S1 | ArbOffS1 | `PassiveVsHoldPct` | -1.88722 百分点 | [-2.81941, -0.95503] |
| S1 | ArbOffS1 | `ArbTrades` | 136.033 计数 | [133.82, 138.247] |
| S3 | ArbOffS3 | `VolumeA` | 9542.53 枚 A | [-142901, 161986] |
| S3 | ArbOffS3 | `ReserveA` | 292528 枚 A | [-137807, 722862] |
| S3 | ArbOffS3 | `ReserveB` | 429284 枚 B | [-1.36036e+06, 2.21893e+06] |
| S3 | ArbOffS3 | `PassiveVsHoldPct` | -6.97316 百分点 | [-10.1272, -3.81907] |
| S3 | ArbOffS3 | `ArbTrades` | 148.5 计数 | [146.771, 150.229] |

## 已知限制

- ANOVA 为平衡设计固定效应模型，假设观测独立同分布；配对稳健性由配对区间单独承担。
- 跨实现效应在内存中有逐日历对比时用同日历配对区间；只有汇总表时退化为 Welch 合成标准误。
- 独立 Welch 的 δ 参考均值取 Simio 共同日历均值（§8.3）；独立复核不替代共同日历配对主门槛。
- 独立 Welch 是异日历非配对复核：对跨日历方差大的指标（如 LPNetIncomeB、PriceRevaluationB、SwapNetB），n=30 下 1% δ 的检验功效有限；未等价不等于实现不一致，需结合共同日历配对主门槛解读。
