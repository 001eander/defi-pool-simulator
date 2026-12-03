# Python 独立日历 300 次证据

- 规范版本：`1.0.0`（`docs/modeling-spec.md` §5、§6）
- 日历模式：independent（Python 独立抽样；不参与共同日历配对门槛）
- 日历集合：`python_independent`
- 种子集：20271026–20271055（30 个；`seed` 是日历标签，不是引擎随机数种子）
- RunID：1–30
- 生成时间：2026-12-03T16:54:50Z

## 运行命令

```bash
PYTHONPATH=src .venv/Scripts/python.exe -m defi_pool_simulator run \
  --calendar python_independent --scenarios all --seeds all \
  --output-dir simio/results/revised/python/independent
```

## 场景网格（2×2×2 + 两个 ArbOff 对照）

| 方案 | fee | sigma | mix_level | 套利 |
| --- | ---: | ---: | ---: | --- |
| S1 | 0.003 | 0.02 | 0 | 开 |
| S2 | 0.003 | 0.02 | 1 | 开 |
| S3 | 0.003 | 0.05 | 0 | 开 |
| S4 | 0.003 | 0.05 | 1 | 开 |
| S5 | 0.005 | 0.02 | 0 | 开 |
| S6 | 0.005 | 0.02 | 1 | 开 |
| S7 | 0.005 | 0.05 | 0 | 开 |
| S8 | 0.005 | 0.05 | 1 | 开 |
| ArbOffS1 | 0.003 | 0.02 | 0 | 关 |
| ArbOffS3 | 0.003 | 0.05 | 0 | 关 |

## 行数与 SHA256

| 文件 | 行数（不含表头） | 列数 | SHA256 |
| --- | ---: | ---: | --- |
| `Python逐次运行结果.csv` | 300（10 方案 × 30 日历） | 74 | `20d562a07b493c8b52ca19695940885d59d4b1107835882d5f19c395074c0181` |
| `snapshots.csv` | 50,700（300 × 169） | 16 | `4d31a4a88e38677749ae44f4a4a80b5682415075ed082591681c9ce29753dedf` |
| `方案汇总.csv` | 670（10 × 67） | 8 | `bf86863d0b86806f19958bb03e75304376762bc4a9fe390b80b8f79380cf1392` |

`experiment.json` 记录 `spec_version`、`calendar_mode`、`calendar_set`、`seeds`、
`run_ids`、`scenarios`、`rows = 300`、`snapshot_rows = 50,700`、
`results_sha256` 与 `seed_semantics = calendar label`。

## 验收检查

- 唯一键 `(scenario, seed, input_id)`：300 行无重复。
- 每个方案恰好 30 个日历；每次运行 `Snapshots = 169`。
- 正式方案 S1–S8 的 `ArbTrades > 0`（119–160）；`ArbOffS1`、`ArbOffS3` 的 `ArbTrades = 0`。
- 高波动方案读取 `HighVolPrice`（逐小时冲击为低波动的 2.5 倍）。
- 高大单方案每方向订单笔数与名义 A 总量守恒（大单笔数 = `round(0.20 × N_base)`）。

本目录是一次性证据运行产物；CSV/JSON 以原始字节归档（`.gitattributes` 对
`simio/**/*.csv`、`simio/**/*.json` 设置 `-text`）。
