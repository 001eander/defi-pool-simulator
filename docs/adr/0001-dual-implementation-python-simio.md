> 已被 ADR-0002 修订（2026-12-04）：建模规范成为唯一真相，双实现改为统计等价验收，pytest 只读结果文件。
>
> 以下内容保留为历史决策记录。

# ADR-0001：Python 与 Simio 双实现的组织方式

- 状态：已接受
- 日期：2026-11-20

## 背景

DeFi 流动性池案例需要同时展示两种建模方式：仓库内的 Python（salabim）实现，以及同组在 Simio 中搭建的完整流程模型。Simio 只能在 Windows + Simio 20.290 环境运行，而本仓库的开发与 CI 在 macOS 上完成。

如果两条路线各自独立抽样，随机数生成器不同，结果无法逐项对照；如果把 Python 的成交结果预先写入 Simio 输入，Simio 就退化成播放器，失去“独立实现”的验证意义。

## 决策

1. **Python 实现是规范实现与参数唯一来源。** 参数定义在 `src/defi_pool_simulator/parameters.py`，概念口径以 `GLOSSARY.md` 为准。
2. **Simio 通过“捕获的事件日历”与 Python 对照。** 输入表只包含到达时刻与随机属性（类别、方向、规模、外部价格路径），Simio 自行完成储备校验、恒定乘积报价、滑点判定、结算与统计。不使用相同种子的方式，因为两套引擎的随机数流不可比。
3. **Simio 产物以归档形式入库，Python 代码不承接 Simio 的运行。** 模型、输入、结果、验证 JSON 与公式快照放在 `simio/`；仓库不包含 Simio 自动化源码，CI 也不运行 Simio。
4. **模型文件用 Git LFS 管理，归档数据保持原始字节。** `*.spfx` 走 LFS；`simio/**/*.csv` 与 `simio/**/*.json` 标记为 `-text`，避免 `core.autocrlf=input` 把 CRLF 改为 LF，导致 `SHA256SUMS` 与历史清单失效。
5. **区分模型版本。** `DeFiPool_Final_20261106.spfx` 是与 `validation.json` 对应的已验证版本；`DeFiPool_20261113.spfx` 是后续编辑版，在产生新的验证结果前不作为证据。

## 后果

- 修改参数或输入分布后，必须重新捕获日历，并在 Windows 上重跑 Simio，才能恢复两条路线的一致性；仅改 Python 不会自动更新 Simio 结果。
- 代码评审与 CI 只能验证 Python 路线；Simio 的正确性依赖归档的 `validation.json`、`assignment_formulas.json` 与人工审阅。
- 克隆仓库后需要 `git lfs install && git lfs pull` 才能取得完整模型文件。
- 两个 `.spfx` 版本会长期并存；任何引用模型的地方都必须写明版本，避免把最新编辑版误当作已验证版。
- 若后续需要自动化闭环，应在 Windows 环境中单独维护导出、运行与对比脚本，而不是把 Simio 依赖引入本仓库的默认开发流程。
