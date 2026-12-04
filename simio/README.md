# Simio 建模路线

本目录归档 DeFi 流动性池案例的第二种建模方式：在 Simio 中用原生功能对象搭建的完整流程模型。Python（salabim）实现位于仓库根目录 `src/defi_pool_simulator/`。两套实现共享一份实现中立的[建模规范](../docs/modeling-spec.md)，只在**统计等价**意义上对照。

## 当前证据基线

- **模型**：`model/DeFiPool_Revised_20261127.spfx`（Git LFS），对应 2026-11-27 修订版。
- **Simio 版本**：**21.298.57236.0**。此前的文档记录的 20.290 / 20.290.53766.0 已过时。
- **共同日历 300 次**：`results/revised/common/Simio逐次运行结果.csv`（7 控制列 + 67 指标），
  `manifest.json` 绑定 `calendar_mode=common`、日历集合 SHA256 与模型 SHA256。
  8 个正式方案 × 30 日历 = 240，加 `Revised_ArbOffS1` / `Revised_ArbOffS3` 各 30 = 60。
- **独立日历 300 次**：`results/revised/independent/Simio逐次运行结果.csv` + `manifest.json`
  （`calendar_mode=independent`，种子 20281026–20281055，RunID 1–30）。
- **极端值 16 个场景**：`results/revised/extreme/simio/`，X1–X10（含 X6a/X6b、X8base/X8mix、
  X9a/X9b、X10 四组），`comparison.csv` 与 Python 侧逐指标对照 528/528 通过。
- **分析产物**：`results/revised/analysis/`（全因子、ANOVA、独立 Welch、套利对照、跨实现效应）；
  **对齐产物**：`results/revised/alignment/common/`（共同配对主门槛 480/480 等价）。
- **逐格核对记录**：`validation/revised_alignment.json`，记录历史 246 × 67 单元格与独立复算的
  逐格差异（0 mismatch），绑定结果 CSV 的 SHA256。它是 **provenance（历史核对）**，不是当前
  验收标准；当前验收标准是 `docs/modeling-spec.md` §8 的统计等价。
- **哈希清单**：`SHA256SUMS` 覆盖本目录归档文件；各结果目录另有 manifest 与 README。

正式日历标签为 20261026–20261055（30 个），Simio `CalendarRun` 取 1–10、12–31；RunID 11 是历史边界日历，正式实验排除。独立日历标签为 20281026–20281055，RunID 1–30。`seed` 是日历标签，不是 Simio 随机数种子。

## Presentation 交付包

演示材料见 [`../presentation/README.md`](../presentation/README.md)：

- 图表：[`../presentation/figures/`](../presentation/figures/)（10 张 PNG，中文标签）与
  [`../presentation/scripts/`](../presentation/scripts/)（每图独立 PEP 723 脚本）。
- 动画：[`../presentation/animations/`](../presentation/animations/)（salabim GIF、过程演示脚本、
  Simio 3D 素材清单）。
- 教师五条反馈闭环：[`../presentation/teacher_feedback_closure.md`](../presentation/teacher_feedback_closure.md)
  与 [`../presentation/tables/teacher_feedback_closure.csv`](../presentation/tables/teacher_feedback_closure.csv)。

## 运行包与 live 模型状态

- `run_pack/common/`、`run_pack/independent/`、`run_pack/extreme/`：四张输入表 CSV、
  `SHA256SUMS` 与说明；重跑时按 `run_pack/RUNBOOK.md` 用 `set_table_data` 导入对应集合。
- **三套日历不能混用**：共同集用于配对主门槛，独立集只用于非配对 Welch 复核，
  极端集独立归档且不进入主实验均值 / 置信区间。
- **live 模型内存状态**：T10b 跑极端值时，Simio 内存中的四张输入表已被替换为
  `extreme/` 包，`Revised_S1` 增加了 16 个 X 场景；**未保存 `.spfx`**，磁盘模型
  SHA256 `34bab7bf…` 未变。重新运行 common / independent 证据前，必须重新导入对应运行包。
- 模型内嵌表与仓库 `inputs/*.csv` 的差异见下节；不要用仓库旧 CSV 重放正式日历。

## 内嵌输入表与仓库 CSV 的不一致（重要）

修订版模型**内嵌**四张输入表，运行时读取模型内表，不读取仓库 `inputs/*.csv`：

| 内嵌表 | 行数（31 个日历，含历史 RunID 11） | 列 |
| --- | ---: | --- |
| `TradeInputs` | 60,506 | `Time, RunID, Class, Direction, Amount, Price, HighMixClass, HighMixAmount` |
| `AddInputs` | 2,523 | 6 列 |
| `RemoveInputs` | 1,698 | 6 列 |
| `MarketInputs` | 5,239 | 7 列（含 `HighVolPrice`） |

仓库 `inputs/TradeInputs.csv`、`AddInputs.csv`、`RemoveInputs.csv`、`MarketInputs.csv` **只覆盖旧 11-06 基准子集**（10 个种子 + 边界日历），不是修订版的运行输入，也不能用来重放 30 个正式日历或独立日历。需要重跑修订版时，以 `model/DeFiPool_Revised_20261127.spfx` 内嵌表为准，或从运行包导入对应的 30 份日历。

## 目录

| 路径 | 状态 | 内容 |
| --- | --- | --- |
| `model/DeFiPool_Revised_20261127.spfx` | **当前** | 修订版模型：S1–S8 + ArbOffS1/S3、每小时套利、固定份额对照、池级损益、67 项响应 |
| `results/revised/common/` | **当前** | 共同日历 300 次 + manifest（10 方案 × 30 日历） |
| `results/revised/independent/` | **当前** | 独立日历 300 次 + manifest（10 方案 × 30 日历） |
| `results/revised/extreme/` | **当前** | 极端值 X1–X10 的 Python / Simio 结果、检查与对照 |
| `results/revised/analysis/` | **当前** | 全因子效应、ANOVA、独立 Welch、套利对照、跨实现效应 |
| `results/revised/alignment/common/` | **当前** | 共同日历配对等价报告（480/480）与不变量检查 |
| `results/revised/Simio逐次运行结果.csv` | 历史合并归档 | 246 次修订版归档结果（240 正式 + 6 ArbOff），保留追溯 |
| `validation/revised_alignment.json` | **当前 provenance** | 修订版逐格核对记录与结果哈希；不作为验收标准 |
| `inputs/TradeInputs.csv` 等 4 张 | 历史基准子集 | 旧 11-06 日历（20,237 / 853 / 604 / 1,859 行），与修订版内嵌表不同 |
| `model/DeFiPool_Final_20261106.spfx` | 历史 | 旧已验证模型，对应 `validation/validation.json` |
| `model/DeFiPool_20261113.spfx` | 历史 | 旧编辑版，无独立验证 |
| `model/DeFiPool_Lesson5_Experiments_20261120.spfx` | 历史 | 第 5 次课 8 方案实验副本 |
| `results/基准结果.csv`、`results/统计汇总.csv` | 历史 | 旧 10 组基准结果与汇总 |
| `results/lesson5/` | 历史 | 第 5 次课 8 方案 × 10 日历逐次结果与元数据 |
| `validation/validation.json` | 历史 | 11-06 版逐指标对比；**不在当前验收路径** |
| `validation/assignment_formulas.json` | 历史 | 11-06 版公式快照 |
| `validation/SHA256.20261106.json` | 历史 | 11-06 打包清单 |
| `docs/` | 历史课程材料 | 第 4 次课填写稿与完整流程图截图 |
| `SHA256SUMS` | 清单 | 本目录归档文件的 SHA-256 |

历史模型、历史结果与历史验证 JSON 只用于追溯，不得与修订版结果混合比较，也不得作为当前结论的证据。旧 `validation/validation.json` 的逐格比较口径已经退役（见 [ADR-0002](../docs/adr/0002-modeling-spec-single-source.md)）。

`.spfx` 由 Git LFS 管理。克隆后如只有指针文件，先执行 `git lfs install && git lfs pull`。

## 修订版模型结构

修订版在 11-13 版基础上补齐五项机制：

- **普通订单链**：到达 → 储备检查 → 恒定乘积报价 → 3% 滑点判定 → 成交/拒绝 → 记录；
- **市场链**：每小时更新外部价 → 价格重估 → 至多一笔套利（25 B 固定成本，收益严格大于 25 才执行）→ 小时快照；
- **LP 链**：添加按事前比例注入并增发份额；移除按份额比例撤出，始终保留至少 1 份；
- **对照与损益**：固定 1 份份额对期末与持币基准比较；池级损益由价格重估、剔除手续费的成交净变动与留池手续费构成；
- **核账**：`ReserveErrorA/B`、`AccountingErrorB` 残差。

所有处理时长为 0，不形成等待队列。

## 实验配置

实验控制：`CalendarRun, FeeRate, HighVolatility, HighLargeMix, EnableArbitrage, ArbFixedCostB, CustomerTolerance`。

- 费率：0.3% / 0.5%；
- 外部小时波动率：2% / 5%；
- 大单占比：基准约 10% / 高清约 20%；
- 套利：开 / 关（对照）；
- 固定成本 25 B；统一容忍度 3%。

`Revised_S1` … `Revised_S8` 为 2×2×2 全因子；`Revised_ArbOffS1` / `Revised_ArbOffS3` 为关闭套利对照。正式验收要求两个 ArbOff 实验也扩展到 30 个日历。

高清大单变换在每个方向内保持订单笔数与名义 A 总量不变，大单数取 `round(0.20 * N)`；高波动路径使用同历元低波动冲击的 2.5 倍。

## 结果契约

- 宽表主键：`scenario, seed`（Simio 侧可加 replication，正式实验每场景 1 replication）；
- 控制列：`scenario, seed, input_id, fee, sigma, mix_level, arbitrage_enabled`；
- 指标列：与 `docs/modeling-spec.md` §6.2 的 67 项完全同名、同序；
- manifest 必须绑定：规范版本、模型文件与 SHA256、Simio 版本、`calendar_mode`（common/independent）、日历集合哈希、方案网格、重复次数、输入表行数、导出时间、操作者、`seed_semantics`、结果 SHA256 与行数。

当前验收由 pytest 读取结果文件与 manifest 完成；测试套件不启动 Simio。

## 如何在 Windows 上重跑

1. 安装 Simio **21.298.57236.0**，打开 `model/DeFiPool_Revised_20261127.spfx`。
2. 确认 `Experiments` 中的 `Revised_S1` … `Revised_S8`、`Revised_ArbOffS1`、`Revised_ArbOffS3`。
3. 每个实验设置 30 个日历场景（共同集：`CalendarRun` 1–10、12–31；独立集：按运行包导入）。
4. 运行后从结果中导出 67 项 response，生成宽表 CSV；写入 manifest 并计算哈希。
5. 将 CSV 放入 `results/revised/common/` 或 `results/revised/independent/`，用 `SHA256SUMS` / manifest 核对来源。
6. 不要用仓库 `inputs/*.csv` 替换模型内嵌表；那只是旧基准子集。

运行前建议备份内存/磁盘模型文件。归档 CSV/JSON 在 `.gitattributes` 中标记为 `-text`，保持原始字节；不要手工转换行尾。

## 历史说明

- 11-06 版 `validation.json` 的 28 项公共指标逐格一致属于旧路线，已被统计等价验收取代。
- 第 5 次课 80 次全因子结果（`results/lesson5/`）只保留为历史；其模型与输入口径和修订版不同。
- 旧基准日历不存在跨流同刻业务事件，因此历史材料只能声明「本次轨迹未发生冲突」，不能声明已覆盖任意同刻优先级。
- 本仓库开发机为 Windows；Simio 运行仍建议人工或 agent 按运行包执行，CI 不运行 Simio。
