# Simio 极端值运行包（X1–X10）

本运行包冻结 X1–X10 的共享输入，用于 Simio 与 Python 两侧独立运行。
边界场景**独立归档**，不与主实验 240/300 次运行混合，也不进入主实验均值与
95% 置信区间。

## 文件

| 文件 | 说明 |
| --- | --- |
| `TradeInputs.csv` | 交易表，8 列，含 `HighMixClass, HighMixAmount` |
| `AddInputs.csv` | LP 添加表，6 列 |
| `RemoveInputs.csv` | LP 移除表，6 列 |
| `MarketInputs.csv` | 市场表，7 列，含 `HighVolPrice` |
| `scenarios.json` | 每个子场景的 `CalendarRun`、控制值、X 编号与预期断言 |
| `SHA256SUMS` | 四张表、`scenarios.json` 与 `README.md` 的哈希 |

`seed` 是日历标签（calendar label），不是 Simio 随机数种子。每个子场景在
表中占一个 `RunID`；Simio 实验场景的 `CalendarRun` 必须等于
`scenarios.json` 中的 `calendar_run`。两侧统一标定为
`seed = 90000000 + CalendarRun`（1–16 → 90000001–90000016）。

## 在 Simio 中导入与运行

1. 先备份当前模型（仓库外保留副本），不要修改业务逻辑。
2. 用 `set_table_data` 分批写入四张表（`clearExisting=true`、`startRow=0`）：
   - `TradeInputs` 8 列，含 `HighMixClass/HighMixAmount`；
   - `MarketInputs` 7 列，含 `HighVolPrice`。
3. 建议为每个子场景建一个实验，命名为 `Revised_X1`、`Revised_X2` …（见
   `scenarios.json` 的 `experiment` 字段，共 16 个）。每个实验
   只放一个场景（场景名任意，例如 `SeedExtreme`）。这样现有
   `export_simio_results.py` 会把实验名去掉 `Revised_` 前缀后作为结果
   `scenario`，与 Python 的 `extreme_runs.csv` 对齐。
4. 对每个场景设置 `CalendarRun = calendar_run`，以及 `FeeRate`、
   `HighVolatility`、`HighLargeMix`、`EnableArbitrage`、`ArbFixedCostB`、
   `CustomerTolerance` 六项控制值；`ReplicationsRequired = 1`、`Active = true`。
5. 依次运行全部实验并导出 67 项响应，归档到
   `simio/results/revised/extreme/simio/`，不要覆盖主实验归档。
   也可以用一个 `Extreme` 实验承载 16 个场景；但现有导出脚本以实验名作为
   结果 `scenario`，此时需按场景拆分导出或扩展导出器，避免 16 行同名。

## 边界输入注意事项

- **实数 Amount**：X1 的 `1e-9 A` 与 X3 的小数订单要求 `Amount` 列支持实数；
  若表格被定义为整数，必须先修正表类型再导入，不能四舍五入。
- **X3 滑点边界**：费率 0，第一笔滑点为 `0.03-1e-9`（成交），第二笔为
  `0.03+1e-9`（拒绝）；两张订单都使用 A→B。
- **X9 套利边界**：外部价分别令套利利润为 `25-1e-9`（不成交）与
  `25+1e-9`（成交一笔）；价格必须保留完整精度。
- **X6 价格下限**：原始输入 `1e-12` 已按规范钳制为 `1e-9` 后写入市场表。
- **X5 零波动**：市场表 `Price` 恒为 2.0；套利开启但利润不足以覆盖 25 B。

## 导出示例

```bash
EXPERIMENTS=$(python -c "import json; print(','.join( \
  s['experiment'] for s in json.load( \
    open('simio/run_pack/extreme/scenarios.json', encoding='utf-8') \
  )['scenarios']))")

python simio/run_pack/export_simio_results.py \
  --experiments "$EXPERIMENTS" \
  --mode common \
  --seed-from-calendar-run --seed-base 90000000 \
  --calendar-dir simio/run_pack/extreme \
  --output simio/results/revised/extreme/simio/Simio逐次运行结果.csv \
  --manifest simio/results/revised/extreme/simio/manifest.json
```

`--mode common` 只是沿用现有 manifest 字段；`calendar_mode` 的语义仍是
“边界场景独立归档”。导出后请用 `contract.validate_manifest` 校验行数、
唯一键与哈希。若 `set_table_data` 失败、实验未完成或响应不可用：立即停止，
保留运行包与错误报告，不伪造结果。

## 子场景清单

| 场景 | X 编号 | RunID | 说明 |
| --- | --- | --- | --- |
| X1 | X1 | 1 | 趋近零交易：费率 0，A→B 输入 1e-9 A。 |
| X2 | X2 | 2 | 超大输入：A→B 输入 5,000,000 A，大于初始 x。 |
| X3 | X3 | 3 | 3% 容忍度边界：费率 0，两笔 A→B 订单的滑点分别为 0.03-1e-9（成交）与 0.03+1e-9（拒绝）。 |
| X4 | X4 | 4 | 超额撤出：远大于 x 的移除请求后保留 1 份，随后一笔普通订单。 |
| X5 | X5 | 5 | 零波动率：平坦价格路径，套利开启。 |
| X6a | X6 | 6 | 价格趋近下限：原始输入 1e-12 被钳制到 1e-9。 |
| X6b | X6 | 7 | 价格极大值：外部价格 1e12。 |
| X7 | X7 | 8 | 份额下限后的再次撤出：第一次撤到 1 份，第二次被跳过。 |
| X8base | X8 | 9 | 高大单守恒基准版：同一基准日历，HighLargeMix = 0。 |
| X8mix | X8 | 10 | 高大单守恒变换版：同一基准日历，HighLargeMix = 1。 |
| X9a | X9 | 11 | 套利固定成本边界：profit = 25 - 1e-9，不套利。 |
| X9b | X9 | 12 | 套利固定成本边界：profit = 25 + 1e-9，执行一笔套利。 |
| X10S1on | X10 | 13 | 关闭套利对照：同一标准日历，S1（低波动）套利开启。 |
| X10S1off | X10 | 14 | 关闭套利对照：同一标准日历，S1（低波动）套利关闭。 |
| X10S3on | X10 | 15 | 关闭套利对照：同一标准日历，S3（高波动）套利开启。 |
| X10S3off | X10 | 16 | 关闭套利对照：同一标准日历，S3（高波动）套利关闭。 |
