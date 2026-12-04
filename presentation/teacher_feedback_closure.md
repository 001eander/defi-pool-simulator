# 教师五条反馈闭环

本表逐条对应 `docs/modeling-spec.md` §10。图、表与数据均在 `presentation/figures/`、`presentation/tables/`、`presentation/data/`。

| # | 教师反馈 | 修订机制 | 关键指标 | 图表 / 表 | 实际结果 |
| --- | --- | --- | --- | --- | --- |
| 1 | 损失的比较对象不清楚 | 固定 1 份份额对照投资者 + 标准 A/B 持币基准 + 理想无常损失 | PassiveShareB, PassiveHoldB, PassiveHoldShortfallB, PassiveVsHoldPct, PassivePnlB, LossB, TheoryIL | 图 3；表 key_metrics.csv；数据 scenario_summary.csv | S1–S8 的 PassiveVsHoldPct 从 -4.77 到 +0.59 pp；S1 入池 40,415 B vs 持币 40,447 B；TheoryIL 随波动从 0.99% 升到 5.84%。 |
| 2 | 外部币价只改账面数字 | 每小时更新外部价并执行套利（25 B 固定成本、每小时最多一笔），套利改变储备与后续报价 | ArbTrades, ArbNetProfitB, ArbGapNarrowed, SwapNetA, ReserveA, PoolPrice | 图 2；表 key_metrics.csv、arb_control_effects.csv | ArbTrades 均值 S1 136.0、S3 148.5；ArbGapNarrowed 与 ArbTrades 相等；S1−ArbOffS1 的 PassiveVsHoldPct 配对差 -1.89 pp（95% CI [-2.82, -0.96]）。 |
| 3 | 大单变多时总下单量也变多 | 高清大单在同方向内重分配，保持笔数与名义 A 总量；大单数 = round(20%×N) | OrderDemandA, OrderDemandAtoB, AtoBOrders, VolumeA, LargeCount | 图 6；表 key_metrics.csv；数据 big_order_conservation.csv | RunID 1 每方向笔数 A→B 1,006 / B→A 1,093，高清后不变；名义 A 4,805,489 / 5,389,232 不变；大单数 94→201 / 102→219；30 日历平均 LargeCount S1 199.5→S2 403.4，但 OrderDemandA 恒为 9,920,511。 |
| 4 | 每组只跑 10 次 | 30 份共同日历、同日历配对区间、效应量、2×2×2 交互与经典 ANOVA | 全因子主效应 / 交互 / ANOVA | 图 4、5、7；表 factorial_effects.csv、anova_key.csv | 共同 30 日历配对 480/480 等价；ANOVA 残差 df = 232；经典 ANOVA 显著交互 4 项；同日历配对下费率×波动对 PassiveVsHoldPct 的交互 +0.055 pp（95% CI [+0.043, +0.067]），但经典 ANOVA p=0.934，幅度很小。 |
| 5 | 把「手续费减理论损失」当净收益 | 池级损益恒等式 + 储备/损益核账残差 | LPNetIncomeB, PriceRevaluationB, SwapNonFeeValueB, MarketFeeB, ReserveErrorA, ReserveErrorB, AccountingErrorB | 图 10；表 key_metrics.csv；数据 accounting_decomposition.csv | 恒等式残差 \|AccountingErrorB\| 最大 5.20e-08 B，ReserveErrorA/B 最大 1.21e-08/4.66e-08 B（阈值 1e-6）；S1 分解：价格重估 177,395 + 成交净变动 -81,521 + 留池手续费 83,314 = 179,189 B。 |

## 口径说明

- 所有数字来自已归档的 Python 共同日历 300 次结果（8 方案 × 30 日历 = 240，加 ArbOffS1/S3 各 30 = 60）与 Simio 共同 / 独立 300 次结果，不重新抽样、不手填。
- 边界场景（X1–X10）独立归档，不进入主实验均值、配对区间或置信区间。
- 独立 Welch 只作复核：82 等价 / 398 不确定 / 0 不同；n=30 非配对检验对 1% δ 的功效有限，未等价不等于实现不一致。
