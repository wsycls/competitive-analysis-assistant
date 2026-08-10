# Known Issues

本文件记录 `0.2.0a0` 的公开限制，避免 README、代码和测试对项目成熟度产生不一致描述。

## Workflow regression

- Stage 10 报告校验失败后的重试路径仍有回归用例失败。
- 部分 Stage 8/10 恢复路径没有正确清理 `last_error`。
- RAG 状态统计失败时，诊断警告的返回契约仍需统一。
- 少数测试模式仍可能触发 App Store 网络适配器，离线测试隔离需要继续完善。

## Legacy CLI

- `workflow-start`、`workflow-status`、`workflow-resume` 是当前工作流入口。
- 旧的 `run`、`resume` 会话命令仍包含原型提示，不应作为主工作流入口。

## LLM providers

- `none`：可用，使用规则和人工流程。
- `claude_cli`：可选，需要用户本机安装并登录对应 CLI。
- `anthropic`：HTTP Client 尚未实现。
- `openai_compatible`：HTTP Client 尚未实现。

即使 `.env.example` 中保留未来 provider 名称，也不代表对应网络客户端已经可用。

## Workflow versions

- `stages/` 与 `services/workflow_orchestrator.py` 是当前主要实现。
- `stages_v2/` 与 `workflow_orchestrator_v2.py` 属于实验性分支，尚未合并为默认工作流。

## Packaging

源码克隆和 editable install 是当前主要使用方式。构建 wheel 时应通过 CI 验证 CLI 和模板资源能够被正确安装。

## Release criteria

从 Alpha 提升到稳定版之前，应满足：

1. 默认离线测试不访问外部网络。
2. 完整离线回归全部通过。
3. Ruff 致命规则和未定义名称检查全部通过。
4. 从 wheel 安装后的 CLI、Web 首页和报告模板冒烟测试通过。
5. README 能力矩阵与实际实现一致。
