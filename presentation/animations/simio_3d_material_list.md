# Simio 3D 演示素材清单与录屏说明

## 1. 模型与实验

- 模型：`simio/model/DeFiPool_Revised_20261127.spfx`（Git LFS）
- 模型 SHA256：`34bab7bffd96bc1ecb9ce823e4bd3226aa27e77bc0c93735a66ccf8db13677a3`
- Simio 版本：`21.298.57236.0`
- 实验：`Revised_S1` … `Revised_S8`、`Revised_ArbOffS1`、`Revised_ArbOffS3`
- 推荐演示实验：`Revised_S3`（5% 波动，套利活跃，价差与储备变化最明显）
- 正式证据：`simio/results/revised/common/`、`simio/results/revised/independent/`

## 2. 3D 装饰文件

模型包 `Data/` 内已包含：

| 文件 | 用途 |
| --- | --- |
| `Data/Geometry/DeFiPool_3D_Decoration.glb.s3d` | 池 / 场景 3D 装饰模型 |
| `Data/Textures/DeFiPool_3D_Decoration.png` | 主贴图 |
| `Data/Textures/DeFiPool_3D_Decoration1.png` … `DeFiPool_3D_Decoration6.png` | 分面贴图 |
| `Data/Thumbnails/DeFiPool_3D_Decoration.glb.png` | 缩略图 |
| `Data/Geometry/Resource.s3d`、`Server.s3d`、`Sink.s3d`、`Source.s3d` | Simio 原生对象 3D 形状 |

模型内嵌四张输入表（`TradeInputs`、`AddInputs`、`RemoveInputs`、
`MarketInputs`），运行时读取模型内表。仓库 `simio/inputs/*.csv` 只是旧基准子集，
不能替代运行包。

## 3. 打开与检查 3D

1. 用 Simio `21.298.57236.0` 打开 `simio/model/DeFiPool_Revised_20261127.spfx`。
2. 在 `Facility` 窗口切换到 3D 视图（`View → 3D`），确认
   `DeFiPool_3D_Decoration.glb.s3d` 已加载、贴图无缺失。
3. 检查 `Experiments` 中 10 个实验及 30 个 `Seed20261026` … `Seed20261055` 场景。
4. 演示前用 `simio/run_pack/RUNBOOK.md` 导入对应日历；共同 / 独立 / 极端运行包
   不能混用。

## 4. 运行与录屏步骤

1. 选择 `Revised_S3`，`Active` 场景保留一个代表性 `CalendarRun`（例如 RunID 1）。
2. 设置动画速度（建议 8–20×），点击 `Run`。
3. 录制 60–90 秒，覆盖：
   - 实体从 `Source` 进入、在池对象前排队（处理时长为 0，无实际等待）；
   - 每小时市场时钟更新、套利执行后价格与储备变化；
   - 期末 67 项响应与 3D 场景。
4. 录屏建议 1920×1080、30 fps；Windows 可用 Xbox Game Bar（`Win+G`）或 OBS。
5. 录制后如需要，用 `simio/run_pack/export_simio_results.py` 导出响应宽表；
   3D 动画不产生逐小时快照。

## 5. 与 Python 动画的对照讲法

- 左屏：`presentation/animations/pool_trajectory.gif`（Python salabim 的 169 条
  小时快照）——展示储备、池内价 / 外部价、固定 1 份份额价值，是**数据真值**。
- 中屏：`presentation/animations/salabim_facility_view.gif`（salabim 设施视图）——
  与 Simio Facility 同名布局：四类事件源、流动性池、四个出口、8 项实时指标，
  以及按增量生成的实体流；由 `salabim_facility_view.py` 复现。
- 右屏：Simio 3D 录屏——展示实体流、池对象布局与 3D 装饰，是**过程直观**。
- 讲解口径：两套实现共享同一建模规范与同一批共同日历；事件顺序都是
  “市场更新（含套利）> LP 添加 / 移除 > 普通交易”，处理时长为 0。
- 注意：Simio 宽表只导出期末 67 项响应，**没有小时快照导出**；不要把 3D 录屏
  当作逐小时数值证据。逐小时曲线以 Python 快照与共同日历配对统计为准。

## 6. 已知限制

- Simio 无小时快照导出；X4 的撤出瞬间中间快照不可得，只能按期末 `Shares=1`、
  `LPShortfall>0`、储备 > 0 与 `ReserveErrorA/B ≤ 1e-6` 断言。
- X6 的 `TheoryIL` 下界用 0.9999（p=1e12、初始价 2.0 时解析值约 0.99999717）。
- 运行极端值包会替换内存输入表；未保存 `.spfx` 时磁盘模型 SHA256 不变，重跑
  共同 / 独立证据前需重新导入对应运行包。
- 动画为代表性单日历演示，不代表全部 30 个日历的均值。
