# Presentation 交付包（T11）

> 本目录不包含 PPT / slides 源文件。它提供 slides 同学可直接使用的图、表、动画、
> 每图讲法、复现命令与已知限制。所有数字来自已归档结果，不重新跑仿真。

## 0. 一句话结论

两套实现共享同一建模规范与共同日历：**共同日历配对主门槛
480/480 等价**；独立日历非配对 Welch 复核为
**82 等价 / 398 不确定 /
0 不同**，属 n=30 对 1% δ 的功效限制，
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
| 11 | 统计等价 | `fig08_equivalence.png` | 主门槛 480/480；独立 Welch 82/398/0，不能写成全部通过。 |
| 12 | 极端值与稳健性 | `fig09_extreme_matrix.png` | X1–X10 在 Python 与 Simio 两侧全部通过。 |
| 13 | 过程演示 | `animations/pool_trajectory.gif`、`animations/salabim_facility_view.gif`、Simio 3D 录屏 | 左侧数据真值，中间 salabim 设施视图（过程 + 实时指标），右侧 Simio 3D 直观。 |
| 14 | 结论、限制与建议 | `README.md` §4 | 波动是主风险；费率是收益杠杆；大单守恒支持方案可比。 |

## 3. 关键结论与 caveat

- **主门槛**：8 个正式方案 × 60 项指标 = 480 个组合，
  共同日历配对 TOST 全部等价（480/480）；
  BH-FDR q=0.05 拒绝 480 项；关键指标 Bonferroni 0 失败。
- **独立复核**：82 等价 / 398 不确定 /
  0 不同（共 480）。点估计落在 δ 内的有
  197 项，其余主要因区间过宽未判等价。
  **不要把独立 Welch 写成全部通过**；它是 n=30 非配对检验，对 1% δ 功效有限，
  只作复核，不替代主门槛。
- **跨实现效应**：480/480 等价（`analysis/cross_implementation_effects.csv`）。
- **边界场景**：X1–X10 独立归档，**不混入**主实验均值、配对区间或置信区间。
- **模型版本**：Simio `21.298.57236.0`，模型 `simio/model/DeFiPool_Revised_20261127.spfx`。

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
8. **fig08 等价**：左边主门槛 480/480；右边独立 Welch
   82/398/0，明确功效限制。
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
uv run python -m defi_pool_simulator validate \
  --python simio/results/revised/python/common/Python逐次运行结果.csv \
  --simio simio/results/revised/common/Simio逐次运行结果.csv \
  --manifest simio/results/revised/common/manifest.json \
  --calendar-dir simio/run_pack/common \
  --output-dir simio/results/revised/alignment/common

uv run python -m defi_pool_simulator analyze \
  --common-python simio/results/revised/python/common/Python逐次运行结果.csv \
  --common-simio simio/results/revised/common/Simio逐次运行结果.csv \
  --independent-python simio/results/revised/python/independent/Python逐次运行结果.csv \
  --independent-simio simio/results/revised/independent/Simio逐次运行结果.csv \
  --output-dir simio/results/revised/analysis

# 4) 极端值与灵敏度
uv run python -m defi_pool_simulator extreme --output-dir simio/results/revised/extreme/python
uv run python -m defi_pool_simulator sensitivity --output-dir simio/results/revised/extreme/sensitivity

# 5) 构建 presentation（--skip-animation 可跳过 GIF，快速测试）
uv run python -m defi_pool_simulator presentation --out-dir presentation --skip-animation

# 6) 重新生成 salabim 设施视图（MP4 + GIF，需 ffmpeg）
uv run --script presentation/animations/salabim_facility_view.py --gif

# 7) 单张图独立运行（改标签 / 颜色 / 子集）
uv run --script presentation/scripts/plot_02_price_paths.py \
  --data-dir presentation/data --out /tmp/fig02.png --scenarios S1,S3
uv run --script presentation/scripts/plot_03_passive_vs_hold.py \
  --data-dir presentation/data --out /tmp/fig03.png --scenarios S1,S3,S5,S7 --color "#2a78d6"
```

## 6. 已知限制

- **Simio 无小时快照导出**：169 条小时快照只来自 Python salabim；Simio 宽表是期末
  67 项响应。跨实现的逐小时曲线不可得。
- **X4 中间快照不可得**：超额撤出的瞬间比例储备无法从宽表断言；只能按期末
  `Shares=1`、`LPShortfall>0`、储备 > 0 与核账残差验证。
- **X6 下界**：`TheoryIL` 下界按 0.9999 报告；p=1e12、初始价 2.0 时解析值约
  0.99999717。
- **Simio 版本**：`21.298.57236.0`；旧文档中的 20.290 / 20.290.53766.0 已过时。
- **内嵌表与仓库旧 CSV 差异**：修订版模型内嵌四张输入表（约 60,506 / 2,523 /
  1,698 / 5,239 行，含历史边界日历），仓库 `simio/inputs/*.csv` 只覆盖旧 11-06
  基准子集，不能用来重放 30 个正式日历。
- **独立 Welch 功效**：n=30 非配对、δ=1% 时区间较宽；
  82/398/0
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
