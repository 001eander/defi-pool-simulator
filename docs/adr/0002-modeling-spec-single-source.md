# ADR-0002：以建模规范为唯一真相，双实现转向统计等价

- 状态：已接受
- 日期：2026-12-04
- 修订：ADR-0001

## 背景

ADR-0001 将 Python（salabim）定为规范实现、Simio 通过捕获的事件日历逐项对照，并以 11-06 版的 `validation.json` 作为验收证据。第 5 次课之后，课程证据基线已切换为 `DeFiPool_Revised_20261127.spfx`：8 个正式方案 × 30 份输入日历，加入每小时套利、固定 1 份份额的持币对照、池级损益与资金核账，共 67 项响应；另有两个关闭套利的对照实验。

旧做法有三个问题：

1. 两份实现各自演化，没有一份共同的业务定义，无法证明「同一规范的两个实现」；
2. 逐格一致要求锁定随机数生成器与浮点运算顺序，把实现细节误当成模型语义，且一次重跑不一致就会阻塞验收；
3. 旧验收材料（11-06 `validation.json`、lesson-5 结果）描述的是已经退役的模型，继续留在验收路径会误导后续工作。

## 决策

1. **建模规范是唯一真相。** 新增 `docs/modeling-spec.md`，实现中立地定义实体、状态、参数、事件顺序、公式、67 项指标、方案网格、极端值场景与统计验收规则。Python 与 Simio 都以它为准；代码、结果 CSV 与幻灯片口径必须回溯到规范。规范不固定随机数生成器、浮点运算顺序或内部结构。

2. **双实现以统计等价验收。** 主门槛是 30 份共同日历上的配对差 95% 区间落在预注册 δ 内（金额/计数 1%，比例 0.1 个百分点，残差 1e-6 绝对）；复核是独立日历上的非配对 Welch 区间。BH-FDR 控制场景×指标 family，预注册关键指标集用 Bonferroni 硬门槛。路径与守恒指标按不变量精确断言，不进入统计 family。

3. **pytest 只读结果文件。** 测试套件不启动、不驱动 Simio。Simio 由 agent 或人工按运行包执行并导出宽表 CSV + manifest；pytest 读取带 manifest 的结果文件，校验 schema、哈希与统计等价。manifest 必须绑定规范版本、模型哈希、Simio 版本、日历模式与标识、方案网格、重复次数与输入表行数。

4. **逐格一致退役。** 旧 `simio/validation/validation.json`、`assignment_formulas.json`、`SHA256.20261106.json` 以及 11-06 / 11-13 / lesson-5 模型只作为历史保留，不再出现在当前验收路径。`simio/validation/revised_alignment.json` 是修订版的逐格核对记录，保留为 provenance，但不是验收标准；当前验收标准是 §8 的统计等价。

5. **provenance 显式化。** 修订版模型走 Git LFS；结果 CSV、对齐报告与 `simio/SHA256SUMS` 绑定哈希。文档记录 Simio 版本 21.298.57236.0，并说明模型内嵌输入表与仓库 `simio/inputs/*.csv`（仅覆盖旧基准子集）不一致，避免误用输入。

## 后果

- 修改参数、分布或公式时，先更新 `docs/modeling-spec.md`，再分别修改 Python 与 Simio，并重新生成共同日历与独立日历结果；只改一侧不再构成合规。
- 两套实现可以在抽样、舍入、内部结构和合法大单重分配上不同，但不能在分布、事件顺序、公式、指标定义、守恒恒等式和 3% 容忍度上不同。
- 测试默认快速、确定性、不依赖 Simio；带 `alignment` marker 的测试在缺少匹配 manifest 时跳过，在 manifest 存在但不一致时失败。完整 300 次证据运行是一次性命令，不进入默认快速套件。
- 旧模型与旧验证 JSON 仍可追溯，但任何引用都必须明确标注「历史」，不得作为当前结论的证据。
- 克隆仓库后仍需 `git lfs install && git lfs pull` 取得修订版模型；归档 CSV/JSON 保持原始字节（`.gitattributes` 中 `-text`）。

## 参见

- `docs/modeling-spec.md`
- `docs/adr/0001-dual-implementation-python-simio.md`（已被本 ADR 修订）
- `GLOSSARY.md`
- `simio/README.md`
