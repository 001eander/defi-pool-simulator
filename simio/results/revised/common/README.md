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
| 结果 CSV SHA256 | `0d5bc550c4f1b27383b249218ec2674ac8fcfccaf15019d060c9cbef26e68ed3` |
| 导出时间（UTC） | `2026-12-03T23:26:46+00:00` |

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
| `HighVolatility` | `ArbOffS1 = 0`（2% 低波动）；`ArbOffS3 = 1`（5% 高波动，与 S3 配对） |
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
| Revised_ArbOffS3（修复前，低波动） | 25.12 | 2026-12-03T16:50:28Z | 2026-12-03T16:50:53Z |
| Revised_ArbOffS3（修复后，高波动，reset 后重跑） | 25.91 | 2026-12-03T17:02:34Z | 2026-12-03T17:02:59Z |

ArbOff 首次扩到 30 场景后重新计算了全部场景，故耗时明显长于 S1–S8。修复后
`Revised_ArbOffS3` 先 `reset_experiment` 清空旧结果，再重跑全部 30 场景。

## 导出

`export_simio_results.py` 通过 Simio 桌面 JSON-RPC 只读读取 67 项响应，未启动、
修改或保存模型。首次 300×67 导出耗时约 **2 分 44 秒**；修复后重新导出耗时约
**3 分 10 秒**（同脚本、同 manifest 路径，覆盖旧 CSV）。

```bash
PYTHONPATH=src .venv/Scripts/python.exe simio/run_pack/export_simio_results.py \
  --mode common \
  --experiments Revised_S1,Revised_S2,Revised_S3,Revised_S4,Revised_S5,Revised_S6,Revised_S7,Revised_S8,Revised_ArbOffS1,Revised_ArbOffS3 \
  --output simio/results/revised/common/Simio逐次运行结果.csv \
  --manifest simio/results/revised/common/manifest.json \
  --model simio/model/DeFiPool_Revised_20261127.spfx
```

## 修复记录：ArbOffS3 高波动控制值

首次导出后发现真实缺陷：`Revised_ArbOffS3` 的 30 个场景 `HighVolatility` 全被设为
`0`，使用了 2% 低波动路径（与 `ArbOffS1` 相同），而 `ArbOffS3` 应与 `S3` 配对、
使用 5% 高波动路径。旧归档中前 3 个场景结果本来正确，只有新增的 27 个场景
（`Seed20261029`–`Seed20261055`）受影响，因此在 300 行跨引擎配对中表现为 27 个
低波动行与 Python 高波动结果出现 `1e7` 量级差异（修复前 `PoolValueB` 最大绝对差
`2.21e7`，`ExternalPrice` 最大差 `4.699`）。

修复步骤（未改模型业务逻辑、未保存 `.spfx`）：

1. 把 `Revised_ArbOffS3` 全部 30 个场景 `HighVolatility` 设为 `1`，其余控制值保持
   `FeeRate=0.003`、`HighLargeMix=0`、`EnableArbitrage=0`、`ArbFixedCostB=25`、
   `CustomerTolerance=0.03`、`CalendarRun=1–10/12–31`；复核 `Revised_ArbOffS1` 全部
   `HighVolatility=0`，正式方案 S3/S4/S7/S8 为 `1`、S1/S2/S5/S6 为 `0`。
2. 对 `Revised_ArbOffS3` 先 `reset_experiment` 清掉旧结果，再 `run_experiment`
   跑满 30 场景（25.91 s）。
3. 用同一脚本、同一 manifest 路径重新导出完整 300 行。

修复后 `ArbOffS3` 的 `sigma` 列由 `0.02` 变为 `0.05`；全部 30 个 seed 的
`ExternalPrice` 与 `S3` 完全相同（最大绝对差 `0.0`）。

## 校验结论

全部通过：

- 结果 CSV：**300 行 × 74 列**（7 个控制列 + 67 项指标），无 NaN / Inf。
- 唯一键 `(scenario, seed, input_id)` 无重复。
- 10 个实验 × 30 个日历覆盖完整；`input_id` 为 1–10、12–31，`seed` 为
  20261026–20261055；每个实验都覆盖全部 30 个 `(seed, input_id)` 组合。
- `ArbOffS1` / `ArbOffS3` 的 `ArbTrades == 0`；正式方案 `ArbTrades` 在 113–158 之间（均 > 0）。
- 控制值一致性：`sigma` 按方案为 S1/S2/S5/S6 = `0.02`、S3/S4/S7/S8 = `0.05`、
  ArbOffS1 = `0.02`、ArbOffS3 = `0.05`；`ArbOffS3` 全部 30 个 seed 的
  `ExternalPrice` 与 `S3` 相同（最大绝对差 `0.0`）。
- 与 Python 共同日历结果 `simio/results/revised/python/common/Python逐次运行结果.csv`
  按 `(scenario, seed)` 配对 300 行：67 项指标最大绝对差 `2.1e-8`
  （`AccountingErrorB` 近零残差噪声），满足 ≤ 1e-6，不再有 `1e7` 量级差异。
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
