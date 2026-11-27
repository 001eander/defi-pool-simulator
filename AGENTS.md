# defi-pool-simulator

去中心化金融（DeFi）流动性池仿真 —— 决策仿真课程实践案例。

## Agent skills

### Issue tracker

Issues 托管在 GitHub Issues，使用 `gh` CLI 读写。See `docs/agents/issue-tracker.md`.

### Triage labels

使用五个标准标签：`needs-triage`、`needs-info`、`ready-for-agent`、`ready-for-human`、`wontfix`。See `docs/agents/triage-labels.md`.

### Domain docs

Single-context 布局：根目录 `GLOSSARY.md` + `docs/adr/`。See `docs/agents/domain.md`.

## Simio 建模

涉及 Simio 桌面软件的任何工作（建模、改模型、跑仿真、看结果）前，先完整阅读 `docs/agents/simio.md` 并遵循其中的指导。

如果你是 Claude Code，你也可以直接使用 simio subagent。

MCP 服务器在 `.mcp.json` 和 `.pi/mcp.json` 中配置：

- `simio-desktop-interact`：通过 `http://localhost:51310` 操作已运行的 Simio 桌面程序
- `simio-documentation`：查询 Simio 文档、建模概念与示例模型

## 测试

测试只在开发新功能时作为功能测试编写，不写无意义的简单测试（如导入成功、版本号非空）。
