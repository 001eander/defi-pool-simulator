# defi-pool-simulator

去中心化金融（DeFi）流动性池仿真（区块链 · DeFi）—— 决策仿真课程实践案例

## 开发环境

依赖由 uv 管理，Python 版本固定在 `.python-version`。仿真引擎为 salabim，结果分析使用 pandas、numpy 与 matplotlib。

```bash
uv sync                    # 安装依赖（含 dev 组）
uv run pytest              # 运行快速功能测试
uv run ruff check .        # 静态检查
```

源码位于 `src/defi_pool_simulator/`。`uv.lock` 与 `.python-version` 锁定可复现环境。

## 工作流

本案例以一份**实现中立的建模规范**为唯一真相，按五步推进：

1. **spec** — [`docs/modeling-spec.md`](docs/modeling-spec.md) 定义实体、状态、输入分布与参数、事件顺序、交易/套利/LP 公式、67 项指标、2×2×2 方案网格、极端值场景与统计验收规则。规范不固定随机数生成器或浮点运算顺序。
2. **calendars** — 中立日历生成器按规范生成交易、LP 添加、LP 移除与市场四张表，输出**共同日历集**（30 份，两套实现共用）与**独立日历集**（各实现独立抽样），并生成高波动价格路径与高清大单属性。
3. **implementation** — Python 侧用 salabim 组件按日历推进（交易、LP 添加、LP 移除三个到达组件 + 一个市场时钟组件，池状态与指标由普通对象维护）；Simio 侧保留修订版模型，由 agent 或人工按运行包执行。
4. **validation** — 验收从「逐格一致」改为**统计等价**：共同日历配对检验为主门槛，独立日历 Welch 非配对区间复核；BH-FDR、关键指标 Bonferroni、完整 2×2×2 主效应/交互/ANOVA。
5. **presentation** — 交付双实现过程动画、统一样式结果图、指标表、等价检验、极端值矩阵与可独立运行的画图脚本。

旧路线（11-06 / 11-13 / lesson-5 模型、旧逐格 `validation.json`、旧单因素灵敏度流水线）只保留为**历史**，不进入当前验收路径。决策记录见 [ADR-0002](docs/adr/0002-modeling-spec-single-source.md)。

## 证据基线

课程当前证据基线是修订版 Simio 模型 `DeFiPool_Revised_20261127.spfx`（Simio **21.298.57236.0**）：

- **共同日历 300 次**：8 个正式方案（S1–S8）× 30 份共同日历 = 240 次，加 `ArbOffS1` / `ArbOffS3` 各 30 次 = 60 次；Python 与 Simio 各一套，归档在 `simio/results/revised/common/` 与 `simio/results/revised/python/common/`；
- **独立日历 300 次**：Python 独立日历 30 份 + Simio 独立日历 30 份，各 10 个方案 × 30 日历；归档在 `simio/results/revised/independent/` 与 `simio/results/revised/python/independent/`；
- **极端值 16 个场景**：X1–X10（含 X6a/X6b、X8base/X8mix、X9a/X9b、X10 四组）在 Python 与 Simio 两侧独立运行，归档在 `simio/results/revised/extreme/`；
- 每次正式运行 **67 项响应**，列名与 Python 结果一致；每次 Python 运行另输出 **169 条小时快照**；
- **验收结论**：共同日历配对主门槛 **480/480 等价**；跨实现效应 **480/480 等价**；独立日历非配对 Welch 复核 **82 等价 / 398 不确定 / 0 不同**（n=30 对 1% δ 的功效限制，无系统性差异证据）；极端值 Python **87/87**、Simio **232/232**、双实现对照 **528/528** 通过；
- 分析产物：`simio/results/revised/analysis/`（全因子效应、ANOVA、独立 Welch、套利对照、跨实现效应）；
- 对齐产物：`simio/results/revised/alignment/common/`；
- 模型：`simio/model/DeFiPool_Revised_20261127.spfx`（Git LFS）；
- 逐格核对记录：`simio/validation/revised_alignment.json`（历史 provenance，不作为当前验收标准）。

修订版模型内嵌输入表；仓库 `simio/inputs/*.csv` **只覆盖旧基准子集**，不是修订版的运行输入。重跑共同 / 独立 / 极端证据时按 `simio/run_pack/RUNBOOK.md` 导入对应运行包，三套日历不能混用。

## Presentation 交付包

面向 slides 同学的图表、指标表、动画与讲法在 [`presentation/`](presentation/)：

- `presentation/figures/`：10 张中文 PNG（架构、价格路径、入池 vs 持币、费率 / 波动 / 大单效应、交互、等价检验、极端值矩阵、损益分解）；
- `presentation/tables/`：`key_metrics.csv`、`factorial_effects.csv`、`anova_key.csv`、`independent_welch_summary.csv`、`extreme_checks.csv`、`teacher_feedback_closure.csv`；
- `presentation/data/`：画图所需最小数据，脚本不重新跑仿真；
- `presentation/scripts/`：每图一个带 PEP 723 metadata 的独立脚本，可 `uv run --script` 改标签 / 颜色 / 子集；
- `presentation/animations/`：`pool_trajectory.gif`、`salabim_facility_view.mp4` / `.gif`（Simio 风格设施视图与 8 项实时指标）、`salabim_walkthrough.py`、`salabim_facility_view.py`、`simio_3d_material_list.md`；
- `presentation/README.md`：建议 slide 顺序、每图讲法、复现命令与已知限制；
- `presentation/teacher_feedback_closure.md`：教师五条反馈逐条闭环表。

## 两种实现

| 路线 | 位置 | 说明 |
| --- | --- | --- |
| Python（salabim） | `src/defi_pool_simulator/`、`tests/` | 规范实现：预生成日历，四个事件源组件按日历推进，市场时钟每小时更新外部价、执行套利并记录快照；输出 67 项指标与 169 条小时快照 |
| Simio（原生功能对象） | `simio/` | 修订版完整流程模型、内嵌输入表、246 次归档结果与运行包；需 Windows + Simio，`.spfx` 由 Git LFS 管理 |

两套实现只在**统计等价**意义上对照：共同日历配对、独立日历复核。pytest 不启动 Simio，只读取带 manifest 的结果文件；Simio 运行由 agent 或人工通过运行包执行并导出宽表 CSV。

## 目录与模块

| 模块 | 职责 |
| --- | --- |
| `parameters.py` | 交易档位、方案网格（S1–S8、ArbOffS1/S3）、`SimulationParameters`、共同/独立日历标签 |
| `calendar.py` | 中立输入日历：四张表、共同与独立模式、高波动路径 2.5×、高大单守恒 |
| `amm.py` | 纯公式：恒定乘积报价、滑点、最优套利量、LP 添加/移除、份额 |
| `pool.py` | `LiquidityPool` 可变状态（储备、份额、外部价）与快照 |
| `metrics.py` | 67 项指标、`MetricsRecorder`、169 条快照、期末派生与核账 |
| `model.py` | salabim 组件：`TradeArrivals`、`LpAddArrivals`、`LpRemoveArrivals`、`MarketTicker`；`run_once(scenario, calendar, params)` |
| `runner.py` | 方案 × 日历实验、逐次/汇总/配对效应/快照输出 |
| `contract.py` | Simio 宽表 + manifest 的 loader、schema 契约、哈希与陈旧清单校验 |
| `validation.py` | 统计等价：配对/非配对 Welch、δ 分档、BH-FDR、Bonferroni、极端值、参数灵敏度 |
| `factorial.py` | 2×2×2 主效应、交互、效应量与经典 ANOVA |
| `presentation.py` | presentation kit：图、表、动画、README、闭环表 |
| `__main__.py` | CLI：`run / validate / analyze / extreme / sensitivity / presentation` |

## 运行与测试

```bash
# Python 共同 / 独立日历证据运行（一次性命令，默认测试不跑 300 次）
uv run python -m defi_pool_simulator run --calendar common --scenarios all \
  --output-dir simio/results/revised/python/common
uv run python -m defi_pool_simulator run --calendar python_independent --scenarios all \
  --output-dir simio/results/revised/python/independent

# Simio 侧按 simio/run_pack/RUNBOOK.md 导入四张表并导出宽表 + manifest

# 统计等价（共同日历配对主门槛）
uv run python -m defi_pool_simulator validate \
  --python simio/results/revised/python/common/Python逐次运行结果.csv \
  --simio simio/results/revised/common/Simio逐次运行结果.csv \
  --manifest simio/results/revised/common/manifest.json \
  --calendar-dir simio/run_pack/common \
  --output-dir simio/results/revised/alignment/common

# 全因子效应、经典 ANOVA、独立 Welch 与跨实现效应
uv run python -m defi_pool_simulator analyze \
  --common-python simio/results/revised/python/common/Python逐次运行结果.csv \
  --common-simio simio/results/revised/common/Simio逐次运行结果.csv \
  --independent-python simio/results/revised/python/independent/Python逐次运行结果.csv \
  --independent-simio simio/results/revised/independent/Simio逐次运行结果.csv \
  --output-dir simio/results/revised/analysis

# 极端值与参数灵敏度
uv run python -m defi_pool_simulator extreme --output-dir simio/results/revised/extreme/python
uv run python -m defi_pool_simulator sensitivity --output-dir simio/results/revised/extreme/sensitivity

# 构建 presentation（--skip-animation 可跳过 GIF，快速测试）
uv run python -m defi_pool_simulator presentation --out-dir presentation --skip-animation

# 单张图独立运行
uv run --script presentation/scripts/plot_02_price_paths.py \
  --data-dir presentation/data --out /tmp/fig02.png --scenarios S1,S3

# 快速测试与静态检查
uv run pytest -m "not alignment"
uv run ruff check .
```

测试分两类：

- **功能测试**默认运行，快、确定性、不依赖 Simio；用小型合成日历断言事件顺序、成交/拒绝、储备守恒、至少保留 1 份、套利触发条件、快照数。
- **对齐测试**带 `alignment` marker，读取结果文件与 manifest；无结果文件时跳过，manifest 存在但不一致时失败。完整 300 次证据运行是一次性命令，不进入默认快速套件。

## 案例背景

某去中心化交易所（DEX）运营一个自动化做市商（AMM）流动性池，用户可以在池中进行代币兑换交易。仿真时段为 7 天（168 小时），以小时为时间单位。

### 流动性池状态

- 池中有两种代币：Token A 和 Token B；
- 初始储备：100 万枚 Token A 和 200 万枚 Token B；
- 初始外部价格：1 Token A = 2 Token B；初始池价值 400 万枚 B。

### 用户交易

用户到达流动性池进行兑换交易，到达间隔服从指数分布，均值为 5 分钟。交易方向 A→B 与 B→A 各占 50%。

| 交易类型 | 占比 | 交易规模（Token A） | 滑点容忍度 |
| --- | --- | --- | --- |
| 小额交易 | 60% | 100—1,000 枚 | 统一 3% |
| 中额交易 | 30% | 1,000—10,000 枚 | 统一 3% |
| 大额交易 | 10% | 10,000—50,000 枚 | 统一 3% |

### AMM 价格机制

- 采用恒定乘积做市商模型：**储备 A × 储备 B = 常数**；
- 交易价格由池中两种代币的储备比例决定，交易规模越大滑点越高；
- 每笔交易按方案费率（0.3% 或 0.5%）收取手续费，手续费留在池中；
- 每小时更新外部参照价格；当池内外价差收益扣除池内手续费后严格大于 25 B 时，最多执行一笔套利。

### 流动性提供者（LP）

- LP 添加到达间隔均值为 2 小时（指数分布），每次添加 1 万—10 万枚 Token A 及按池内比例的 Token B；
- LP 移除到达间隔均值为 3 小时（指数分布），每次移除 1 万—5 万枚 Token A 及对应 Token B；
- 系统保留至少 1 份 LP 份额，供固定份额对照投资者比较入池与持币的期末价值。

### 无常损失

- 外部价格按每小时随机游走（基准标准差 2%，高波动方案 5%）；
- 无常损失以初始 A/B 持币组合为标准基准，同时报告金额与比例；
- 修订版另报告池级损益（含价格重估、成交净变动与留池手续费）及资金核账残差。

## 核心决策问题

- 7 天内，流动性池的总交易量（Token A）是多少？总手续费收入是多少？
- 池中两种代币的储备量和价格如何变化？
- 大额交易的平均滑点是多少？是否在 3% 容忍范围内？
- 流动性提供者的无常损失是多少？手续费收入能否覆盖无常损失？入池相对持币的表现如何？
- 如果外部市场价格波动从 2% 增加到 5%，对 LP 收益有何影响？套利在其中的作用是什么？
- 如果交易手续费率从 0.3% 提高到 0.5%，对交易量和 LP 收入有何影响？
- 如果大单占比从约 10% 提高到约 20%，滑点会增加多少？总下单量是否保持不变？

## 关键参数汇总

| 参数 | 数值 |
| --- | --- |
| 初始储备（Token A / Token B） | 1,000,000 / 2,000,000 |
| 初始外部价格 | 1 A = 2 B |
| 初始 LP 份额 | 100（固定对照持有 1 份） |
| 交易到达间隔 | 指数分布，均值 5 分钟 |
| LP 添加 / 移除间隔 | 指数分布，均值 2 小时 / 3 小时 |
| 外部价格小时波动率 | 2%（基准）/ 5%（高波动）；高波动冲击 = 2.5 × 同历元低波动冲击 |
| 交易手续费率 | 0.3% / 0.5% |
| 普通订单滑点容忍度 | 统一 3%（等于允许，严格超过放弃） |
| 套利固定成本 / 频率 | 25 B / 每小时最多一笔 |
| 正式日历 | 30 份（标签 20261026–20261055，RunID 1–10、12–31） |
| 仿真时长 | 168 h（含 t=168），169 条小时快照 |
| 处理时长 / 等待队列 | 0 / 无 |

## 课程信息

- **课程**：决策仿真（课程序号 1246，课程代码 101710，专业必修课）
- **授课教师**：邵志芳（shao.zhifang@mail.sufe.edu.cn）
- **学期**：2026–2027 学年第 1 学期（2026-09-04 ~ 2026-12-18）
- **上课时间/地点**：周五 13:20–15:00，科研实验大楼 511
- **课程平台**：https://canvas.shufe.edu.cn/courses/42384

### 考核方式（无闭卷考试）

| 考核项 | 占比 | 说明 |
| --- | --- | --- |
| 课堂参与 | 10% | 出勤、课堂讨论与上机练习表现 |
| 平时作业 | 20% | 各阶段提交的作业 |
| 大作业（仿真报告） | 40% | 小组提交完整的仿真分析报告 |
| 成果汇报（Presentation） | 30% | 现场展示与答辩（每组 25 分钟，含 5 分钟提问） |

汇报评分维度：问题定义清晰度（20%）、模型构建合理性（25%）、数据分析与决策建议质量（25%）、展示表达与团队协作（20%）、回答提问表现（10%）。

## 课程作业清单

> 模板文件均已下载至 [`docs/`](./docs/) 目录。

| 作业 | 截止时间 | 对应模板（docs/） |
| --- | --- | --- |
| 课堂练习：手工仿真的软件实现 | 2026-09-18 23:59（已截止） | — |
| 课堂练习：案例的问题定义 | 2026-10-17 23:59 | `决策仿真_第1次课_阶段性成果提交模板_问题定义.docx` |
| 课堂练习：概念模型构建初稿 | 2026-10-23 23:59 | `决策仿真_第2次课_阶段性成果提交模板_概念模型.docx` |
| 作业1：模型初稿 | 2026-11-13 23:59 | `决策仿真_第3次课_阶段性成果提交模板_数据与参数.docx`、`决策仿真_第4次课_阶段性成果提交模板_仿真模型.docx` |
| 作业2：中期进展报告（含模型截图与初步结果） | 2026-11-20 23:59 | `决策仿真_第4次课_阶段性成果提交模板_仿真模型.docx`、`决策仿真_第5次课_阶段性成果提交模板_实验设计与运行.docx` |
| 课堂练习：多方案实验设计 | 2026-11-27 23:59 | `决策仿真_第5次课_阶段性成果提交模板_实验设计与运行.docx` |
| 期末大作业（提交案例模型及报告） | 2026-12-18 23:59 | `决策仿真_课程最终项目报告模板.docx`、`决策仿真_第8次课_阶段性成果提交表_项目汇报与最终成果.docx` |

### 期末大作业（最终项目报告）要求

以本小组实际完成的案例（DeFi 流动性池仿真）为对象撰写，按照"现实问题—决策问题—系统分析—概念模型—数据参数—软件模型—实验设计—结果分析—模型验证—方案优化—管理建议"介绍决策仿真全过程。报告结构（见模板）：

1. 案例摘要（300–500 字）+ 关键词
2. 一、案例背景（行业背景、运行情境、管理痛点、核心决策问题）
3. 二、系统描述与问题定义（研究对象、系统边界、实体/资源/活动、运行规则、决策变量与评价指标）
4. 三、概念模型（构建思路、流程与事件逻辑、关键状态变量、模型假设）
5. 四、数据与仿真参数（数据来源、到达/服务过程参数、资源与容量参数、决策规则与阈值参数、参数合理性检查）
6. 五、仿真模型构建（总体结构、实体生成、决策逻辑、服务过程与资源配置、输出统计、与概念模型对应关系）
7. 六、仿真模型验证（逻辑验证、参数一致性、极端条件检验、现实合理性检验）
8. 七、实验设计（实验目的、基准方案、实验因素与方案、运行设置、输出指标）
9. 八、仿真结果与分析（基准结果、方案比较、瓶颈分析、关键因素、方案权衡、主要发现）
10. 九、方案优化（优化问题、方案设计、优化前后比较、稳健性分析、最终方案）
11. 十、管理建议（主要管理问题、三条管理建议、实施条件与风险）
12. 十一、结论与项目反思（结论、创新点、模型局限、后续方向）
13. 十二、AI 辅助建模与研究过程说明
14. 参考资料 + 附录（模型截图、关键参数、运行结果、验证与优化记录、小组分工）

写作原则：以管理问题为主线，以仿真模型为核心，以实验结果为证据，以管理建议为落点；不要写成软件操作说明，不要简单堆积模型截图和运行输出。

### docs/ 目录文件

| 文件 | 说明 |
| --- | --- |
| `决策仿真教学大纲（1246）-1.docx` | 课程教学大纲（考核方式、教学要点） |
| `教学进度表（1246）.docx` | 16 周教学进度与作业安排 |
| `决策仿真_第1次课_阶段性成果提交模板_问题定义.docx` | 第 5 周：问题定义 |
| `决策仿真_第2次课_阶段性成果提交模板_概念模型.docx` | 第 6 周：概念模型 |
| `决策仿真_第3次课_阶段性成果提交模板_数据与参数.docx` | 第 7–9 周：数据与参数 |
| `决策仿真_第4次课_阶段性成果提交模板_仿真模型.docx` | 第 7–9 周：仿真模型 |
| `决策仿真_第5次课_阶段性成果提交模板_实验设计与运行.docx` | 第 10–11 周：实验设计与运行 |
| `决策仿真_第6次课_阶段性成果提交模板_结果分析与管理建议.docx` | 第 12–13 周：结果分析与管理建议 |
| `决策仿真_第7次课_阶段性成果提交模板_模型验证与方案优化.docx` | 第 13 周：模型验证与方案优化 |
| `决策仿真_第8次课_阶段性成果提交表_项目汇报与最终成果.docx` | 第 14–16 周：项目汇报与最终成果 |
| `决策仿真_课程最终项目报告模板.docx` | 期末大作业最终报告模板 |
