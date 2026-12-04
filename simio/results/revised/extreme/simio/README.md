# Simio 极端值证据（X1–X10）

本目录归档 T10b 在 Simio 桌面中真实运行的 16 个极端/边界场景结果，与
`../python/extreme_runs.csv` 独立对照。边界场景**不进入**主实验 240/300 次的
均值、配对区间或置信区间，也不与 `../common/`、`../independent/` 证据混合。

- 建模规范：`1.0.0`
- Simio：`21.298.57236.0`
- 模型：`simio/model/DeFiPool_Revised_20261127.spfx`
- 模型 SHA256：`34bab7bffd96bc1ecb9ce823e4bd3226aa27e77bc0c93735a66ccf8db13677a3`
  （运行前后一致；未保存 `.spfx`，磁盘模型未改变）
- 运行包：`simio/run_pack/extreme/`（SHA256SUMS 校验通过）

## 1. 运行配置与耗时

| 步骤 | 内容 | 耗时 |
| --- | --- | --- |
| 四表导入 | `set_table_data`，TradeInputs 分 5 批（每批 3,000 行），其余整表写入 | 约 9.2 s |
| 实验运行 | `Revised_S1`，16 个 active X 场景，各 1 replication | 11.27 s |
| 结果导出 | `export_simio_results.py`，16 × 67 响应 | 约 10 s |
| 检查与对照 | 本地脚本（不连 Simio） | 数秒 |

导入行数与契约完全一致：

| 表 | 行数 | 列 |
| --- | ---: | --- |
| `TradeInputs` | 12,600 | `Time, RunID, Class, Direction, Amount, Price, HighMixClass, HighMixAmount` |
| `AddInputs` | 516 | `Time, RunID, Class, Direction, Amount, Price` |
| `RemoveInputs` | 381 | `Time, RunID, Class, Direction, Amount, Price` |
| `MarketInputs` | 2,704 | `Time, RunID, Class, Direction, Amount, Price, HighVolPrice` |

运行包文件 SHA256（与 `SHA256SUMS` 一致）：`TradeInputs` `90fcf5b0…`、
`AddInputs` `185166f8…`、`RemoveInputs` `af24554e…`、`MarketInputs` `d4fadf6b…`、
`scenarios.json` `94c63b78…`。

`Revised_S1` 原有 30 个 `Seed*` 场景保留结构但设为 `Active=false`；新增 16 个
X 场景，`ReplicationsRequired=1`、`Active=true`。运行后 16 个 X 场景均
`replicationsCompleted=1`，30 个 Seed 场景保持 inactive 且旧结果仍在。

## 2. 场景映射

`CalendarRun` 等于 `scenarios.json` 的 `run_id`；控制值按该文件设置。

| 场景 | CalendarRun | FeeRate | HighVolatility | HighLargeMix | EnableArbitrage | 输出 seed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| X1 | 1 | 0 | 0 | 0 | 0 | 90000001 |
| X2 | 2 | 0.003 | 0 | 0 | 0 | 90000002 |
| X3 | 3 | 0 | 0 | 0 | 0 | 90000003 |
| X4 | 4 | 0.003 | 0 | 0 | 0 | 90000004 |
| X5 | 5 | 0.003 | 0 | 0 | 1 | 90000005 |
| X6a | 6 | 0.003 | 0 | 0 | 0 | 90000006 |
| X6b | 7 | 0.003 | 0 | 0 | 0 | 90000007 |
| X7 | 8 | 0.003 | 0 | 0 | 0 | 90000008 |
| X8base | 9 | 0.003 | 0 | 0 | 1 | 90000009 |
| X8mix | 10 | 0.003 | 0 | 1 | 1 | 90000010 |
| X9a | 11 | 0.003 | 0 | 0 | 1 | 90000011 |
| X9b | 12 | 0.003 | 0 | 0 | 1 | 90000012 |
| X10S1on | 13 | 0.003 | 0 | 0 | 1 | 90000013 |
| X10S1off | 14 | 0.003 | 0 | 0 | 0 | 90000014 |
| X10S3on | 15 | 0.003 | 1 | 0 | 1 | 90000015 |
| X10S3off | 16 | 0.003 | 1 | 0 | 0 | 90000016 |

所有场景 `ArbFixedCostB=25`、`CustomerTolerance=0.03`。`seed` 是日历标签，
不是 Simio 随机数种子；两侧统一标定为 `90000000 + CalendarRun`
（`CalendarRun` 1–16 → `90000001`–`90000016`）。Python 侧使用相同 seed 标签，
对照仍按**场景名**进行。

## 3. 结果与指纹

CSV：`Simio逐次运行结果.csv`，16 行 × 74 列（7 控制列 + 67 指标），
唯一键 `scenario,seed,input_id` 共 16 个，`input_id` 为 1–16。

manifest：`manifest.json`

| 字段 | 值 |
| --- | --- |
| `spec_version` | `1.0.0` |
| `model_sha256` | `34bab7bffd96bc1ecb9ce823e4bd3226aa27e77bc0c93735a66ccf8db13677a3` |
| `simio_version` | `21.298.57236.0` |
| `calendar_mode` | `extreme` |
| `calendar_seed_base` | `90000000` |
| `calendar_set_sha256` | `21a00dff8ffeeb23eb07289011f00f806a4c8741e53cb52337669555b43eb7c3` |
| `input_table_row_counts` | Trade 12,600 / Add 516 / Remove 381 / Market 2,704 |
| `results_rows` | 16 |
| `results_sha256` | `c6dd63bb543626c093e123d559dfcccc54ea2cec9eb7fad3b0de1dff155cf245` |
| `seed_semantics` | seed 是日历标签（calendar label），不是 Simio 随机数种子 |

`contract.load_manifest` + `validate_manifest` + `check_schema` 已通过。

## 4. 检查结果

- 逐场景检查：`extreme_checks_simio.csv`，共 232 项，**232 通过 / 0 失败**。
  16 个场景全部通过；每个场景包含 §8.4 的 10 项公共不变量，再加场景特定断言。
- Python 对照：`comparison.csv`，16 场景 × 33 关键指标 = 528 行，
  **528 通过 / 0 失败**。
- 类别型/守恒型（`Success`、`SlipReject`、`StockReject`、`LPRemoves`、
  `LPSkipped`、`ArbTrades`、`Snapshots`、`RecordedEvents`、`OrderDemandA` 等）
  逐项精确相等。
- 连续型使用等价区间：相对误差 ≤ 1e-9，近零量（含残差）用绝对 ≤ 1e-6。
- 67 个指标中 40 个与 Python 完全相同；其余 27 个仅因浮点求和顺序不同。
  最大绝对差 `AccountingErrorB = 2.05e-8`（残差，远低于 1e-6）；
  量级 > 1e-6 的指标最大相对差 `1.85e-14`。

关键场景对照（Simio / Python 一致）：

| 场景 | 关键结果 |
| --- | --- |
| X1 | Success=1，Slip/StockReject=0，`x*y` 相对误差 0，SmallAvgSlip≈1e-15 |
| X2 | Success=0，SlipReject=1，储备保持 1e6/2e6，LargeAvgSlip=0.8334 |
| X3 | Success=1，SlipReject=1，滑点 0.03−1e-9 成交、0.03+1e-9 拒绝 |
| X4 | Shares=1，LPRemoves=1，LPShortfall=1,010,000，储备 10,100/19,802.57 |
| X5 | ExternalPrice=2.0，ArbTrades=0，LossB=TheoryIL=0 |
| X6a | ExternalPrice=1e-9，TheoryIL=0.9999552786 |
| X6b | ExternalPrice=1e12，TheoryIL=0.9999971716 |
| X7 | Shares=1，LPRemoves=1，LPSkipped=1，LPShortfall=2,010,000 |
| X8 | 每方向 1,006/1,093 笔，名义 A 总量 4,805,489/5,389,232 守恒，大单 201/219 |
| X9a | ArbTrades=0，套利利润 24.9999999990（<25） |
| X9b | ArbTrades=1，套利利润 25.0000000010（>25），价差收窄至 0.00604 |
| X10 | S1/S3 开启时 ArbTrades=144/158；关闭时为 0，且 S1off 与 S3off 的 VolumeA、ReserveA、ReserveB 逐项相等 |

## 5. 边界说明与已知限制

- **X4 / X7 无中间快照**：宽表只导出期末 67 项响应，无法直接断言撤出瞬间的
  比例储备。X4 按任务约定只断言期末 `Shares=1`、`LPShortfall>0`、储备>0、
  `ReserveErrorA/B<=1e-6`。X7 的“第二次移除储备不变”通过期末储备恰为
  `x0/100=10,000`、`y0/100=20,000` 间接验证。
- **X5 快照逐条平坦性**：宽表不含 169 条快照明细；本目录以市场表 RunID 5
  的 `Price` 恒为 2.0 和期末 `ExternalPrice=2.0` 作为证据，未读取逐条快照日志。
- **X9 利润边界**：Simio 响应中没有“套利利润”字段；`profit_boundary` 用规范
  AMM 在目标外部价上解析计算（24.9999999990 / 25.0000000010），Simio 侧证据是
  `ArbTrades=0/1` 与期末价差。t=0 不套利由市场表首行价格 2.0 与响应间接覆盖。
- **X8 守恒**：两版使用同一份含 `HighMixClass/HighMixAmount` 的输入，基准版取
  `Amount`、混合版取 `HighMixAmount`；每方向笔数（1,006/1,093）、名义 A 总量
  （4,805,489/5,389,232）、大单数（201/219）与提升规模区间 [10,010, 13,981]
  均从输入表和 Simio `OrderDemandA/OrderDemandAtoB/Arrivals` 双侧核对。
- **模型状态**：为运行本证据，Simio 内存中的四张输入表已替换为 extreme 包，
  `Revised_S1` 增加了 16 个 X 场景；未保存 `.spfx`，磁盘模型 SHA256 未变。
  重新运行 common/independent 证据前需重新导入对应运行包。
- **精度**：Simio 与 Python 都使用双精度；残差差异来自求和顺序，不应解释为
  业务逻辑差异。
