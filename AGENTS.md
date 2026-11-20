# defi-pool-simulator

去中心化金融（DeFi）流动性池仿真 —— 决策仿真课程实践案例。

## Agent skills

### Issue tracker

Issues 托管在 GitHub Issues，使用 `gh` CLI 读写。See `docs/agents/issue-tracker.md`.

### Triage labels

使用五个标准标签：`needs-triage`、`needs-info`、`ready-for-agent`、`ready-for-human`、`wontfix`。See `docs/agents/triage-labels.md`.

### Domain docs

Single-context 布局：根目录 `GLOSSARY.md` + `docs/adr/`。See `docs/agents/domain.md`.

## 项目结构

```text
src/defi_pool_simulator/   仿真包源码（src 布局）
simio/                     Simio 建模路线归档（模型、输入、结果、验证）
tests/                     功能测试，随新功能开发建立
scripts/                   课程文档处理脚本
docs/adr/                  架构决策记录
docs/agents/               Agent 工作流说明
docs/diagrams/             流程图 Mermaid 源码与渲染图
docs/*.docx                课程模板、案例材料与提交稿
pyproject.toml             依赖、ruff 与 mypy 配置
.pre-commit-config.yaml    pre-commit 钩子（ruff、mypy）
uv.lock                    依赖锁定
```

## 测试

测试只在开发新功能时作为功能测试编写，不写无意义的简单测试（如导入成功、版本号非空）。
