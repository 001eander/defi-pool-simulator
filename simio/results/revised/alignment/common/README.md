# 共同输入统计等价报告

- 生成时间：2026-12-03T23:32:05.897279+00:00
- Python 结果：`simio/results/revised/python/common/Python逐次运行结果.csv`
- Simio 结果：`simio/results/revised/common/Simio逐次运行结果.csv`
- manifest：`simio/results/revised/common/manifest.json`
- 日历目录：`simio/run_pack/common`

## 结论

| 项目 | 结果 |
| --- | --- |
| 正式方案 | S1, S2, S3, S4, S5, S6, S7, S8 |
| 控制方案（仅不变量） | ArbOffS1, ArbOffS3 |
| 统计 family | 480 = 8 方案 × 60 指标 |
| 等价通过 | 480 / 480 |
| BH-FDR q=0.05 拒绝 | 480 |
| Bonferroni 硬门槛 | p ≤ 0.006250；通过 64、失败 0 |
| 不变量 | Python 通过；Simio 通过 |
| 总体 | 通过 |

## 多重比较

BH-FDR 对每个正式方案 × 非不变量指标的 TOST p 值组成 family（480 项），在 q=0.05 下控制 FDR。预注册关键指标集 K 共 8 项，要求 p ≤ 0.05/8 = 0.006250。

## 不变量

路径/守恒指标与核账残差按 spec §8.4 精确断言，不进入统计 family：

| 来源 | 检查 | 结果 | 失败行 |
| --- | --- | --- | --- |
| Python | `snapshots_eq_169` | 通过 | 0 |
| Python | `queue_mean_eq_0` | 通过 | 0 |
| Python | `completed_eq_recorded` | 通过 | 0 |
| Python | `recorded_events_identity` | 通过 | 0 |
| Python | `filled_path_eq_success` | 通过 | 0 |
| Python | `reserve_failure_path_eq_stock_reject` | 通过 | 0 |
| Python | `slippage_failure_path_eq_slip_reject` | 通过 | 0 |
| Python | `reserve_error_a_within_tolerance` | 通过 | 0 |
| Python | `reserve_error_b_within_tolerance` | 通过 | 0 |
| Python | `accounting_error_b_within_tolerance` | 通过 | 0 |
| Python | `arb_off_zero_trades` | 通过 | 0 |
| Simio | `snapshots_eq_169` | 通过 | 0 |
| Simio | `queue_mean_eq_0` | 通过 | 0 |
| Simio | `completed_eq_recorded` | 通过 | 0 |
| Simio | `recorded_events_identity` | 通过 | 0 |
| Simio | `filled_path_eq_success` | 通过 | 0 |
| Simio | `reserve_failure_path_eq_stock_reject` | 通过 | 0 |
| Simio | `slippage_failure_path_eq_slip_reject` | 通过 | 0 |
| Simio | `reserve_error_a_within_tolerance` | 通过 | 0 |
| Simio | `reserve_error_b_within_tolerance` | 通过 | 0 |
| Simio | `accounting_error_b_within_tolerance` | 通过 | 0 |
| Simio | `arb_off_zero_trades` | 通过 | 0 |

## 已知限制

- 控制方案 ArbOffS1 / ArbOffS3 只做 `ArbTrades == 0` 等不变量检查，不进入正式等价 family。
- 残差指标（ReserveErrorA/B、AccountingErrorB）既接受逐行不变量断言，也按 δ=1e-6 参与统计 family。
- 本报告只覆盖共同日历配对主门槛；独立日历 Welch 复核（T9）与极端值（T10）不在本报告范围。
