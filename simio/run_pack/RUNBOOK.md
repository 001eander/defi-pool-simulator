# Simio 运行手册（T5 运行包）

- 建模规范版本：`1.0.0`
- Simio 版本：`21.298.57236.0`
- 修订版模型：`simio/model/DeFiPool_Revised_20261127.spfx`
- 模型 SHA256：`34bab7bffd96bc1ecb9ce823e4bd3226aa27e77bc0c93735a66ccf8db13677a3`

## 1. 日历集

| 集合 | 目录 | 种子标签 | RunID | 行数 | 集合 SHA256 |
| --- | --- | --- | --- | --- | --- |
| 共同 | `common/` | 20261026–20261055 | 1–10、12–31 | TradeInputs 60,503, AddInputs 2,522, RemoveInputs 1,696, MarketInputs 5,070 | `5b9dcdc4d2ce53b2983cec9a28a45878fd79cb89e7d801eef56f920f756b39c6` |
| 独立 | `independent/` | 20281026–20281055 | 1–30 | TradeInputs 60,169, AddInputs 2,565, RemoveInputs 1,656, MarketInputs 5,070 | `4654ca76bd85ad386ba5b5f6bb2454c999f0c56b0d8e1a17221e127df9d46c80` |
| 极端 | `extreme/` | 90000001–90000016（标签） | 1–16 | TradeInputs 12,600, AddInputs 516, RemoveInputs 381, MarketInputs 2,704 | `21a00dff8ffeeb23eb07289011f00f806a4c8741e53cb52337669555b43eb7c3` |

`seed` 是日历标签（calendar label），不是 Simio 随机数种子。共同集由 Python 与
Simio 读取同一批 CSV；独立集只用于非配对 Welch 复核，不能与共同集混用。

## 2. 实验

- 正式方案：`Revised_S1` … `Revised_S8`（8 个）。
- 套利对照：`Revised_ArbOffS1`、`Revised_ArbOffS3`。
- 每个实验 30 个场景；场景名沿用 `Seed20261026` … `Seed20261055`。
- 每个场景 `ReplicationsRequired = 1`、`Active = true`。

## 3. ArbOff 扩场景步骤

`Revised_ArbOffS1`、`Revised_ArbOffS3` 归档时只有 3 个场景。重跑前先扩到 30 个：

1. 用 `add_scenario` 为两个实验添加 `Seed20261029` … `Seed20261055`（共 27 个）。
2. 对每个新场景用 `set_scenario_control_value` 设置：
   - `CalendarRun`：按共同日历映射 1–10、12–31（`Seed20261055` 对应 31，跳过 11）；
   - `FeeRate = 0.003`；
   - `HighVolatility = 0`；
   - `HighLargeMix = 0`；
   - `EnableArbitrage = 0`；
   - `ArbFixedCostB = 25`；
   - `CustomerTolerance = 0.03`。
3. 设置 `ReplicationsRequired = 1`、`Active = true`。
4. 用 `get_experiment_scenarios` 复核 30 个场景及其控制值。

## 4. 共同日历运行与导出

1. 确认模型内嵌表或导入 `common/` 下四张 CSV；`TradeInputs` 8 列，
   `MarketInputs` 含 `HighVolPrice`。
2. 依次运行 10 个实验；正式 240 次归档已存在，重跑结果应与之一致。
3. 导出：

```bash
python simio/run_pack/export_simio_results.py \
  --experiments Revised_S1,Revised_S2,Revised_S3,Revised_S4,Revised_S5,Revised_S6,Revised_S7,Revised_S8,Revised_ArbOffS1,Revised_ArbOffS3 \
  --mode common \
  --calendar-dir simio/run_pack/common \
  --output simio/results/revised/common/Simio逐次运行结果.csv \
  --manifest simio/results/revised/common/manifest.json
```

## 5. 独立日历运行与导出

1. 从 `independent/` 读取四张表，用 `set_table_data` 分批写入（`clearExisting=true`、
   `startRow=0`；`TradeInputs` 每批 3000–5000 行）。
2. 独立集 RunID 为 1–30；实验场景的 `CalendarRun` 同样改为 1–30。
3. 场景名仍是 `Seed20261026` … `Seed20261055`，但输出 `seed` 必须重写为
   20281026–20281055。导出时加 `--seed-base 20281026 --seed-from-calendar-run`：

```bash
python simio/run_pack/export_simio_results.py \
  --experiments Revised_S1,Revised_S2,Revised_S3,Revised_S4,Revised_S5,Revised_S6,Revised_S7,Revised_S8,Revised_ArbOffS1,Revised_ArbOffS3 \
  --mode independent \
  --seed-base 20281026 \
  --seed-from-calendar-run \
  --calendar-dir simio/run_pack/independent \
  --output simio/results/revised/independent/Simio逐次运行结果.csv \
  --manifest simio/results/revised/independent/manifest.json
```

## 6. 极端值运行与导出

极端值使用独立的 `extreme/` 运行包，RunID 1–16，不得与主实验混合。

1. 用 `set_table_data` 分批导入四张表（`clearExisting=true`、`startRow=0`）。
2. 在现有 `Revised_S1` 中保留 30 个 `Seed*` 场景但设为 `Active=false`；按
   `extreme/scenarios.json` 新增 16 个场景（`X1` … `X10S3off`），设置
   `CalendarRun = run_id` 与六个控制值，`ReplicationsRequired=1`、`Active=true`。
3. 运行 `Revised_S1`，确认只运行 16 个 X 场景且各完成 1 次 replication。
4. 导出时用 `--mode extreme`、`--scenario-prefix X`、`--label-from-scenario`；
   seed 标签为 `90000000 + CalendarRun`：

```bash
python simio/run_pack/export_simio_results.py \
  --mode extreme \
  --experiments Revised_S1 \
  --scenario-prefix X \
  --label-from-scenario \
  --seed-base 90000000 \
  --seed-from-calendar-run \
  --calendar-dir simio/run_pack/extreme \
  --output simio/results/revised/extreme/simio/Simio逐次运行结果.csv \
  --manifest simio/results/revised/extreme/simio/manifest.json \
  --model simio/model/DeFiPool_Revised_20261127.spfx
```

`--seed-from-calendar-run` 在 common/independent 下仍为
`seed_base + (CalendarRun - 1)`；在 extreme 下为 `seed_base + CalendarRun`，
即 `90000000 + CalendarRun`（1–16 → 90000001–90000016）。Python 极端值证据使用
同一 seed 标签，两侧按场景名对照。
边界场景独立归档，不进入主实验均值/区间。

## 7. 失败停止规则

- 不启动、不修改、不保存业务逻辑；只做只读导出与输入表导入。
- `set_table_data` 失败、实验未完成、响应不可用、主实验场景数不是 30（极端值不是 16）、
  或主实验导出行数不是 300（极端值不是 16）：**立即停止**，保留运行包与错误报告，
  不覆盖已有归档，不伪造任何结果。
- 重跑共同日历时若与 246 行归档的 240 个正式行不一致：停止并报告，不覆盖归档。
- 导出后用 `contract.validate_manifest` 校验行数、唯一键、67 列顺序与三个 SHA256。
