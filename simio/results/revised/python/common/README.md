# Python 共同日历 300 次证据

- 规范版本：`1.0.0`（`docs/modeling-spec.md` §5、§6）
- 日历模式：common（共同日历；Python 与 Simio 读取同一批输入表）
- 日历集合：`common`
- 种子集：20261026–20261055（30 个；`seed` 是日历标签，不是引擎随机数种子）
- RunID：1–10、12–31（跳过历史边界日历 11）
- 生成时间：2026-12-03T16:54:50Z

## 运行命令

```bash
PYTHONPATH=src .venv/Scripts/python.exe -m defi_pool_simulator run \
  --calendar common --scenarios all --seeds all \
  --output-dir simio/results/revised/python/common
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
| `Python逐次运行结果.csv` | 300（10 方案 × 30 日历） | 74 | `95695362e52f5335642a502ff582ffacf2c7b6e53c2bde914f71be368d4d1a57` |
| `snapshots.csv` | 50,700（300 × 169） | 16 | `3ed2de66a91c6f8653f6114110747ee7f941e28b7ec519b6a1a98bf1949e753a` |
| `方案汇总.csv` | 670（10 × 67） | 8 | `c54e36a65c014a855c3240a4de1a7a9cc1253db8bd8bab8089eb6d992191ce9c` |

`experiment.json` 记录 `spec_version`、`calendar_mode`、`calendar_set`、`seeds`、
`run_ids`、`scenarios`、`rows = 300`、`snapshot_rows = 50,700`、
`results_sha256` 与 `seed_semantics = calendar label`。

## 验收检查

- 唯一键 `(scenario, seed, input_id)`：300 行无重复。
- 每个方案恰好 30 个日历；每次运行 `Snapshots = 169`。
- 正式方案 S1–S8 的 `ArbTrades > 0`（113–158）；`ArbOffS1`、`ArbOffS3` 的 `ArbTrades = 0`。
- 高波动方案读取 `HighVolPrice`（逐小时冲击为低波动的 2.5 倍）。
- 高大单方案每方向订单笔数与名义 A 总量守恒（大单笔数 = `round(0.20 × N_base)`）。

本目录是一次性证据运行产物；CSV/JSON 以原始字节归档（`.gitattributes` 对
`simio/**/*.csv`、`simio/**/*.json` 设置 `-text`）。
