# Simio 共同日历 300 次证据运行（T6）

本目录是 T6（issue #8）的 Simio 侧共同日历证据产物：10 个实验 × 30 个共同日历
× 1 replication = 300 次真实运行，结果来自运行中的 Simio 桌面（模型
`/Project/DeFiPool`），不是对旧归档的复制。

## 环境与指纹

| 项目 | 值 |
| --- | --- |
| Simio 版本 | `21.298.57236.0` |
| 模型文件 | `simio/model/DeFiPool_Revised_20261127.spfx` |
| 模型 SHA256 | `34bab7bffd96bc1ecb9ce823e4bd3226aa27e77bc0c93735a66ccf8db13677a3` |
| 规范版本 | `1.0.0` |
| 日历模式 | `common` |
| 日历集合 SHA256 | `5b9dcdc4d2ce53b2983cec9a28a45878fd79cb89e7d801eef56f920f756b39c6` |
| 结果 CSV SHA256 | `3a14b3692951a6d2d0a8e5ced41945ae7733e7006dca27f8495e612d345a45cb` |
| 导出时间（UTC） | `2026-12-03T16:53:50+00:00` |

`seed` 是日历标签（calendar label），不是 Simio 随机数种子；`input_id` 是
`CalendarRun`（RunID 1–10、12–31，跳过历史边界日历 11）。

## 实验与场景

- 正式方案：`Revised_S1` … `Revised_S8`。
- 关闭套利对照：`Revised_ArbOffS1`、`Revised_ArbOffS3`。
- 每个实验 30 个场景 `Seed20261026` … `Seed20261055`，`ReplicationsRequired = 1`、
  `Active = true`，均已运行完成。

### 场景扩展

`Revised_ArbOffS1`、`Revised_ArbOffS3` 归档时只有 3 个场景（`Seed20261026`–`Seed20261028`）。
本次用 `add_scenario` 各新增 27 个场景（`Seed20261029` … `Seed20261055`），并用
`set_scenario_control_value` / `set_property` 设置全部控制值，再用
`get_experiment_scenarios` 复核为 30 个场景：

| 控制 | 值 |
| --- | --- |
| `CalendarRun` | offset = seed − 20261026；`offset < 10` → `offset + 1`，否则 `offset + 2`（即 1–10、12–31） |
| `FeeRate` | `0.003` |
| `HighVolatility` | `0` |
| `HighLargeMix` | `0` |
| `EnableArbitrage` | `0` |
| `ArbFixedCostB` | `25` |
| `CustomerTolerance` | `0.03` |

## 运行耗时

依次用 `run_experiment` 启动、`get_experiment_run_status` 轮询至 `completed`，
记录墙钟耗时（含启动与轮询开销）：

| 实验 | 耗时 (s) | startedUtc | completedUtc |
| --- | ---: | --- | --- |
| Revised_S1 | 5.92 | 2026-12-03T16:49:20Z | 2026-12-03T16:49:26Z |
| Revised_S2 | 6.01 | 2026-12-03T16:49:26Z | 2026-12-03T16:49:32Z |
| Revised_S3 | 5.97 | 2026-12-03T16:49:32Z | 2026-12-03T16:49:38Z |
| Revised_S4 | 5.97 | 2026-12-03T16:49:38Z | 2026-12-03T16:49:44Z |
| Revised_S5 | 5.94 | 2026-12-03T16:49:44Z | 2026-12-03T16:49:50Z |
| Revised_S6 | 5.94 | 2026-12-03T16:49:50Z | 2026-12-03T16:49:56Z |
| Revised_S7 | 6.00 | 2026-12-03T16:49:56Z | 2026-12-03T16:50:02Z |
| Revised_S8 | 6.05 | 2026-12-03T16:50:02Z | 2026-12-03T16:50:08Z |
| Revised_ArbOffS1 | 19.74 | 2026-12-03T16:50:08Z | 2026-12-03T16:50:28Z |
| Revised_ArbOffS3 | 25.12 | 2026-12-03T16:50:28Z | 2026-12-03T16:50:53Z |

ArbOff 首次扩到 30 场景后重新计算了全部场景，故耗时明显长于 S1–S8。

## 导出

`export_simio_results.py` 通过 Simio 桌面 JSON-RPC 只读读取 67 项响应，未启动、
修改或保存模型。单次 300×67 导出耗时约 **2 分 44 秒**。

```bash
PYTHONPATH=src .venv/Scripts/python.exe simio/run_pack/export_simio_results.py \
  --mode common \
  --experiments Revised_S1,Revised_S2,Revised_S3,Revised_S4,Revised_S5,Revised_S6,Revised_S7,Revised_S8,Revised_ArbOffS1,Revised_ArbOffS3 \
  --output simio/results/revised/common/Simio逐次运行结果.csv \
  --manifest simio/results/revised/common/manifest.json \
  --model simio/model/DeFiPool_Revised_20261127.spfx
```

## 校验结论

全部通过：

- 结果 CSV：**300 行 × 74 列**（7 个控制列 + 67 项指标），无 NaN / Inf。
- 唯一键 `(scenario, seed, input_id)` 无重复。
- 10 个实验 × 30 个日历覆盖完整；`input_id` 为 1–10、12–31，`seed` 为
  20261026–20261055；每个实验都覆盖全部 30 个 `(seed, input_id)` 组合。
- `ArbOffS1` / `ArbOffS3` 的 `ArbTrades == 0`；正式方案 `ArbTrades` 在 113–158 之间（均 > 0）。
- §8.4 不变量逐行成立：`Snapshots == 169`、`QueueMean == 0`、
  `CompletedEvents == RecordedEvents`、
  `RecordedEvents == Snapshots + Arrivals + LPAdds + LPRemoves + LPSkipped`、
  `FilledPath == Success`、`ReserveFailurePath == StockReject`、
  `SlippageFailurePath == SlipReject`，且三个残差指标绝对值 ≤ 1e-6。
- 与归档 `simio/results/revised/Simio逐次运行结果.csv` 的 **240 个正式行逐格一致**：
  67 项指标最大绝对差 `3.3e-24`，最大相对差 `1.1e-16`（远优于相对 1e-9 / 绝对 1e-6）。
- 与归档重叠的 **6 个 ArbOff 行**（`Seed20261026`–`Seed20261028`）逐格一致。
- `contract.validate_manifest` 与 `contract.load_results` 均通过：行数、列顺序、
  唯一键、模型/日历/结果三个 SHA256、规范版本一致。
- `manifest.json` 含 `spec_version=1.0.0`、`model_sha256=34bab7bf…`、
  `simio_version=21.298.57236.0`、`calendar_mode=common`、
  `calendar_set_sha256=5b9dcdc4…`、`results_rows=300`、`results_sha256` 与 CSV 匹配，
  `seed_semantics` 明确说明 `seed` 是日历标签。

未保存 `.spfx`，未修改模型业务逻辑；旧 246 行归档只用于一致性比对，未被覆盖。
