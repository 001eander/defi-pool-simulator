# Simio 建模路线

本目录归档 DeFi 流动性池案例的第二种建模方式：在 Simio 中用原生功能对象搭建的完整流程模型。Python（salabim）实现位于仓库根目录的 `src/defi_pool_simulator/`，是本案例的规范实现与数值参考（reference）。

两条路线使用同一份参数与同一份随机事件日历，但各自独立计算金融状态：输入表只保存到达时刻与随机属性，Simio 不导入任何预先算好的成交结果。

## 目录

| 路径 | 内容 |
| --- | --- |
| `model/DeFiPool_Final_20261106.spfx` | 已验证模型，与 `validation/validation.json`、`validation/SHA256.20261106.json` 对应 |
| `model/DeFiPool_20261113.spfx` | 11-13 最新编辑版，**没有配套验证结果** |
| `inputs/TradeInputs.csv` | 交易到达日历，20237 行，RunID 1–11 |
| `inputs/AddInputs.csv` | LP 添加流动性日历，853 行 |
| `inputs/RemoveInputs.csv` | LP 移除流动性日历，604 行 |
| `inputs/MarketInputs.csv` | 外部价格路径与小时快照时点，1859 行（169 个时点 × 11 组） |
| `results/基准结果.csv` | 10 组种子的 Simio 输出，`seed` + 35 个指标列 |
| `results/统计汇总.csv` | 35 个指标的 n / mean / stdev / 95% CI |
| `validation/validation.json` | 10 组 Simio 与 Python reference 的逐指标对比、边界验证、对象命名映射 |
| `validation/assignment_formulas.json` | 10 个 Simio process 的赋值公式快照，用于人工审阅模型逻辑 |
| `validation/SHA256.20261106.json` | 11-06 打包时的历史清单（原名 `SHA256.json`），不覆盖本次归档的全部文件 |
| `SHA256SUMS` | 除 `README.md` 与本文件外，本次实际归档文件的 SHA-256 清单 |
| `docs/` | 第 4 次课 Simio 填写稿与完整流程图截图 |

`.spfx` 由 Git LFS 管理。克隆后如只有指针文件，先执行 `git lfs install && git lfs pull`。

## 输入日历契约

四张表共用列：`Time, RunID, Class, Direction, Amount, Price`。

| 列 | 含义 |
| --- | --- |
| `Time` | 事件发生时刻，单位小时，范围 `[0, 168)`；市场表含 `t=0` 与 `t=168` |
| `RunID` | 1–10 对应种子 20261026–20261035；11 为受控边界日历 |
| `Class` | 交易类型：1 = 小额，2 = 中额，3 = 大额；LP 表固定为 0 |
| `Direction` | 1 = A→B，2 = B→A；LP 表固定为 0 |
| `Amount` | 交易规模（枚 A）或 LP 操作规模（枚 A） |
| `Price` | 仅 `MarketInputs.csv` 有值，外部参照价格路径 |

边界日历（RunID=11）包含 3 笔交易、1 次 LP 添加、2 次 LP 移除，用于覆盖超过现有储备的 B 交易、超额撤出与空池路径。

日历由原 Python 项目按单一共享随机序列运行并捕获，保留其实际抽样顺序。仓库当前**不包含**重新导出日历的脚本；修改参数后需要自行捕获并在 Windows 上重跑 Simio。

## 模型结构

11-06 版包含 17 个功能对象与 18 条连接：

- 交易链：`TradeArrivals → SampleOrder → ReservesOK → QuoteAMM → SlippageOK → SettleSwap → RecordFill → MetricsRecorder → EventCompleted`，失败分支进入 `ReserveFailure` / `SlipFailure`。
- LP 添加链：`LpAddArrivals → AddLiquidity`。
- LP 移除链：`LpRemoveArrivals → RemoveLiquidity`。
- 市场链：`MarketTicker → MarketSnapshot → MetricsRecorder`。

ReserveA、ReserveB、Shares、手续费与各项累计指标由 Simio 模型状态维护。所有处理时长为 0，不形成等待队列。

## 结果口径

`results/基准结果.csv` 共 36 列：首列 `seed`，其余 35 项为 Simio 指标。与 Python 侧的对应关系示例：

| Simio 列 | Python 指标 |
| --- | --- |
| `Arrivals` / `Success` / `SlipReject` / `StockReject` | `total_orders` / `filled_orders` / `failed_slippage` / `failed_reserves` |
| `VolumeA` / `FeeB` | `total_volume_a` / `total_fee_b` |
| `LPAdds` / `LPRemoves` / `LPSkipped` / `LPShortfall` | `lp_add_count` / `lp_remove_count` / `lp_skipped_count` / `lp_remove_shortfall_a` |
| `ReserveA` / `ReserveB` / `Shares` | `final_reserve_a` / `final_reserve_b` / `final_lp_shares` |
| `ExternalPrice` / `PoolPrice` | `final_external_price` / `final_pool_price` |
| `TheoryIL` / `LossB` / `LPNetIncomeB` / `PoolValueB` | `final_impermanent_loss_pct` / `final_impermanent_loss_b` / `final_lp_net_income_b` / `final_pool_value_b` |
| `SmallAvgSlip` / `MediumAvgSlip` / `LargeAvgSlip` | `avg_slippage_small` / `avg_slippage_medium` / `avg_slippage_large` |

`RecordedEvents`、`CompletedEvents`、`FilledPath`、`ReserveFailurePath`、`SlippageFailurePath`、`Snapshots`、`QueueMean` 是 Simio 侧的路径与守恒校验指标，Python 标量结果中不完全对应。

## 证据链

- `validation/validation.json` 的 `model_file` 指向 11-06 版模型。
- 10 组种子（20261026–20261035）的 28 个公共指标与 Python reference 逐项一致，容差为相对 `1e-8` / 绝对 `1e-6`。
- 1 组空池边界验证通过：成交 1、滑点失败 1、储备失败 1，撤出后储备与份额归零。
- `validation/SHA256.20261106.json` 是 11-06 打包清单，其中 `使用说明.md`、`自动化源码/` 未随包提供，不能按该清单逐项校验；本次归档的实际哈希见 `SHA256SUMS`。

## 如何在 Windows 上重跑

1. 安装 Simio 20.290.53766.0。
2. 将 `model/` 中的模型与 `inputs/` 中 4 张 CSV 放在同一目录（模型以文件名读取表）。
3. 打开模型，确认实验 `Baseline10Seeds`（RunID 1–10）与 `BoundaryValidation`（RunID 11）。
4. 运行结束后导出结果 CSV，与 `results/基准结果.csv` 的结构对齐。
5. 用 `SHA256SUMS` 核对替换前的输入文件，避免把不同日历的结果混在一起比较。

## 已知限制

- `DeFiPool_20261113.spfx` 是后续编辑版，尚未产生配套的验证结果，不能替代 11-06 版作为证据。
- 基准日历不存在跨流同刻业务事件，因此只能声明“本次轨迹未发生冲突”，不能声明已覆盖任意同刻优先级。
- Simio 自动建模与批量运行源码（`BatchBridge.cs`、`simio_runtime.py` 等）不在本次归档范围。
- 本仓库开发机为 macOS，无法运行 Simio；Mac 上只能审阅文件结构、读取结果与校验哈希。
