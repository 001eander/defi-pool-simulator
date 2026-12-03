# Simio 独立日历 300 次证据运行（T7）

本目录是 T7（issue #9）的 Simio 侧独立日历证据产物：10 个实验 × 30 个独立日历
× 1 replication = 300 次真实运行，结果来自运行中的 Simio 桌面（模型
`/Project/DeFiPool`），使用 T5 运行包的独立日历（seed base `20281026`），不是对
共同日历结果的复制。

## 环境与指纹

| 项目 | 值 |
| --- | --- |
| Simio 版本 | `21.298.57236.0` |
| 模型文件 | `simio/model/DeFiPool_Revised_20261127.spfx` |
| 模型 SHA256（运行前 / 运行后） | `34bab7bffd96bc1ecb9ce823e4bd3226aa27e77bc0c93735a66ccf8db13677a3`（未变） |
| 规范版本 | `1.0.0` |
| 日历模式 | `independent` |
| 日历 seed base | `20281026` |
| 日历集合 SHA256 | `4654ca76bd85ad386ba5b5f6bb2454c999f0c56b0d8e1a17221e127df9d46c80` |
| 结果 CSV SHA256 | `153a26e5525196101a856a6482b1a384dadd9b3230fb9048aa241164c08e6ca0` |
| 结果行数 | `300` |
| 导出时间（UTC） | `2026-12-03T23:47:41+00:00` |

`seed` 是日历标签（calendar label），不是 Simio 随机数种子；`input_id` 是
`CalendarRun`（独立日历 RunID 1–30）。场景名沿用 `Seed20261026` … `Seed20261055`，
输出 `seed` 由导出脚本按 `20281026 + (CalendarRun − 1)` 重写为 `20281026`–`20281055`。

## 输入表替换

用 `set_table_data` 分批写入 T5 独立日历。第一批 `startRow=0, clearExisting=true`，
后续 `startRow=<已写行数>, clearExisting=false`；`TradeInputs` 每批 4000 行，其余表
一次写入。写入后用 `get_table_schema` 与 `get_table_data` 复核行数与首行内容：

| 表 | 写入行数 | 列 |
| --- | ---: | --- |
| `TradeInputs` | 60,169 | `Time, RunID, Class, Direction, Amount, Price, HighMixClass, HighMixAmount` |
| `AddInputs` | 2,565 | `Time, RunID, Class, Direction, Amount, Price` |
| `RemoveInputs` | 1,656 | `Time, RunID, Class, Direction, Amount, Price` |
| `MarketInputs` | 5,070 | `Time, RunID, Class, Direction, Amount, Price, HighVolPrice` |

四个独立日历 CSV 的 `SHA256SUMS` 也已复核通过（`SHA256SUMS` 文件为 CRLF，校验时
去掉 `\r` 后逐项 OK）。

## 实验与场景控制

- 正式方案：`Revised_S1` … `Revised_S8`。
- 关闭套利对照：`Revised_ArbOffS1`、`Revised_ArbOffS3`。
- 每个实验 30 个场景 `Seed20261026` … `Seed20261055`，`ReplicationsRequired = 1`、
  `Active = true`。
- 按 `get_experiment_scenarios` 的场景顺序，把每个场景的 `CalendarRun` 设为
  `1..30`（与独立日历 RunID 一致）。其余控制值保持不变：

| 实验 | FeeRate | HighVolatility | HighLargeMix | EnableArbitrage |
| --- | ---: | ---: | ---: | ---: |
| S1 / S2 / S5 / S6 | 0.003 / 0.005 | 0 | 0 / 1 | 1 |
| S3 / S4 / S7 / S8 | 0.003 / 0.005 | 1 | 0 / 1 | 1 |
| ArbOffS1 | 0.003 | 0 | 0 | 0 |
| ArbOffS3 | 0.003 | 1 | 0 | 0 |

全部场景 `ArbFixedCostB = 25`、`CustomerTolerance = 0.03`；写入后用
`get_experiment_scenarios` 逐场景复核通过。

## 运行耗时

每次先 `reset_experiment` 清空旧结果，再 `run_experiment` 启动、
`get_experiment_run_status` 轮询至 `completed`。记录墙钟耗时（含启动与轮询开销）：

| 实验 | 耗时 (s) | startedUtc | completedUtc |
| --- | ---: | --- | --- |
| Revised_S1 | 27.31 | 2026-12-03T23:40:07Z | 2026-12-03T23:40:34Z |
| Revised_S2 | 25.95 | 2026-12-03T23:40:34Z | 2026-12-03T23:41:00Z |
| Revised_S3 | 27.45 | 2026-12-03T23:41:00Z | 2026-12-03T23:41:27Z |
| Revised_S4 | 27.44 | 2026-12-03T23:41:27Z | 2026-12-03T23:41:55Z |
| Revised_S5 | 26.73 | 2026-12-03T23:41:55Z | 2026-12-03T23:42:22Z |
| Revised_S6 | 27.31 | 2026-12-03T23:42:22Z | 2026-12-03T23:42:49Z |
| Revised_S7 | 26.61 | 2026-12-03T23:42:49Z | 2026-12-03T23:43:16Z |
| Revised_S8 | 25.32 | 2026-12-03T23:43:16Z | 2026-12-03T23:43:41Z |
| Revised_ArbOffS1 | 26.84 | 2026-12-03T23:43:41Z | 2026-12-03T23:44:08Z |
| Revised_ArbOffS3 | 26.35 | 2026-12-03T23:44:08Z | 2026-12-03T23:44:34Z |

10 个实验合计墙钟 **267.48 s**（约 4 分 27 秒）。

### 过程说明：必须先 reset

首次直接 `run_experiment`（未 reset）时，Simio 对已有结果的场景返回了**上一次共同
日历运行的结果**，只把场景标签按新的 `CalendarRun` 重新排列；导出后校验发现
`ExternalPrice` 只对应共同日历路径，且 `input_id 1` 的 `Arrivals` 仍为共同日期的
2099。随后对每个实验先 `reset_experiment` 再运行，结果才真正读取已替换的独立输入表
（例如 `Revised_S1` 的 `Seed20261026`：`ExternalPrice` 由 `2.666949…` 变为
`1.874006…`，`Arrivals` 由 `2099` 变为 `1987`）。本目录归档的是 reset 后的 300 次
运行；未 reset 的旧导出已删除，不进入证据。**这属于运行状态刷新，不是业务逻辑修改。**

## 导出

`export_simio_results.py` 通过 Simio 桌面 JSON-RPC 只读读取 67 项响应，未启动、
修改或保存模型。有效导出耗时 **179 s**（约 2 分 59 秒）。命令：

```bash
PYTHONPATH=src .venv/Scripts/python.exe simio/run_pack/export_simio_results.py \
  --mode independent \
  --experiments Revised_S1,Revised_S2,Revised_S3,Revised_S4,Revised_S5,Revised_S6,Revised_S7,Revised_S8,Revised_ArbOffS1,Revised_ArbOffS3 \
  --output simio/results/revised/independent/Simio逐次运行结果.csv \
  --manifest simio/results/revised/independent/manifest.json \
  --calendar-dir simio/run_pack/independent \
  --seed-base 20281026 \
  --seed-from-calendar-run \
  --model simio/model/DeFiPool_Revised_20261127.spfx
```

## 校验结论

全部通过：

- 结果 CSV：**300 行 × 74 列**（7 个控制列 + 67 项指标），无 NaN / Inf，列顺序
  与共同日历证据契约一致。
- 唯一键 `(scenario, seed, input_id)` 无重复。
- 10 个实验 × 30 个日历覆盖完整；`seed` 为 20281026–20281055，`input_id` 为 1–30；
  每个实验都覆盖全部 30 个 `(seed, input_id)` 组合，且 `seed − 20281026 + 1 == input_id`。
- 控制列一致性：`fee` 按方案为 0.003 / 0.005；`sigma` 为 S1/S2/S5/S6 与 ArbOffS1 =
  `0.02`、S3/S4/S7/S8 与 ArbOffS3 = `0.05`；`mix_level` 与 `arbitrage_enabled` 与
  方案定义一致。
- `ArbOffS1` / `ArbOffS3` 的 `ArbTrades == 0`；正式方案 `ArbTrades` 在 115–162
  之间（均 > 0）。
- 独立日历价格路径：`MarketInputs` 每个 RunID 有 169 行；全部 5,070 行满足逐小时
  冲击关系 `h_t/h_{t-1} − 1 = 2.5 × (p_t/p_{t-1} − 1)`（最大偏差 < 1e-12）。
  300 行的 `ExternalPrice` 全部等于对应 `RunID` 的期末路径值：低波动方案等于
  `MarketInputs.Price`，高波动方案（S3/S4/S7/S8、ArbOffS3）等于
  `MarketInputs.HighVolPrice`（容差 1e-9），逐场景核对通过。
- 结果确为独立日历运行：`Arrivals` 均值 2005.63（共同日历为 2016.77），
  且 `input_id 1` 对应独立日历 RunID 1（`Arrivals = 1987`、`ExternalPrice =
  1.874006…`），不是共同日历的 2099 / 2.666949…。
- §8.4 不变量逐行成立：`Snapshots == 169`、`QueueMean == 0`、
  `CompletedEvents == RecordedEvents`、
  `RecordedEvents == Snapshots + Arrivals + LPAdds + LPRemoves + LPSkipped`、
  `FilledPath == Success`、`ReserveFailurePath == StockReject`、
  `SlippageFailurePath == SlipReject`，且 `|ReserveErrorA|`、`|ReserveErrorB|`、
  `|AccountingErrorB|` 均 ≤ 1e-6。
- `contract.load_results` 与 `contract.validate_manifest`（含日历目录与模型文件）
  均通过：行数、列顺序、唯一键、模型/日历/结果三个 SHA256、规范版本一致。
- `manifest.json` 含 `spec_version=1.0.0`、`model_sha256=34bab7bf…`、
  `simio_version=21.298.57236.0`、`calendar_mode=independent`、
  `calendar_seed_base=20281026`、`calendar_set_sha256=4654ca76…`、
  `results_rows=300`、`results_sha256=153a26e5…` 与 CSV 匹配，
  `seed_semantics` 明确说明 `seed` 是日历标签。

## 状态说明

运行后 live 模型的内存输入表已替换为独立日历，并已把 10 个实验的 `CalendarRun`
改为 1–30。**未保存 `.spfx`**；磁盘模型 SHA256 运行前后均为
`34bab7bffd96bc1ecb9ce823e4bd3226aa27e77bc0c93735a66ccf8db13677a3`，未变。
未修改模型业务逻辑/公式，未修改 `simio/results/revised/common/`。T10 会再次导入
极端日历输入。
