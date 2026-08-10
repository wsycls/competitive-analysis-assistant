# Competitive Analysis Web Agent

一个面向竞品研究的 Python Web/CLI 原型：将产品描述、应用商店数据和用户提供的市场资料整理为可追溯的结构化分析产物。

> 当前版本：`0.2.0a0`（Alpha）。核心模型、数据导入、RAG、工作流编排和报告模块已经具备可运行实现，但部分复杂恢复路径与全量回归测试仍在修复。请勿将本项目视为生产就绪服务。

## 核心原则

- 所有事实应携带来源、定位信息和置信度。
- 未找到的数据保持为空，不使用生成内容冒充真实数据。
- 演示数据必须显式标记为 `demo_mode=true`。
- 默认禁止网络调用；外部 API 和 LLM 必须由用户主动配置。
- 真实报告、运行数据库和用户输入不进入公开 Git 仓库。

## 功能概览

| 模块 | 状态 | 说明 |
|---|---|---|
| 数据模型与 Schema | 可用 | 产品、竞品、来源、证据等结构化模型 |
| CLI 与会话持久化 | 可用 | 创建任务、查询状态和导入数据 |
| App Store 发现 | 需要网络 | 使用公开搜索接口；失败时不会伪造数据 |
| Google Play 适配器 | 可选 | 需要安装 `stores` 依赖组 |
| 七麦等第三方平台 | 文件导入/占位 | 在线企业 API 未接入 |
| RAG 文档处理 | 可用 | PDF 解析、SQLite FTS5、BM25 和证据抽取 |
| Web API/UI | Alpha | FastAPI 接口与单页操作界面 |
| 10 阶段工作流 | Alpha | 主路径可运行，部分异常恢复路径仍在回归 |
| `stages_v2` | 实验性 | 尚未作为默认公共工作流 |
| Anthropic/OpenAI-compatible HTTP Client | 未实现 | 当前代码仍为接口骨架；可使用规则模式或 `claude_cli` |

已知限制和当前测试状态见 [docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md)。

## 环境要求

- Python 3.12+
- Windows、macOS 或 Linux
- pip

## 安装

### Windows PowerShell

```powershell
git clone https://github.com/<YOUR_ACCOUNT>/<YOUR_REPOSITORY>.git
cd <YOUR_REPOSITORY>

py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[web,rag,stores,dev]"
```

### macOS / Linux

```bash
git clone https://github.com/<YOUR_ACCOUNT>/<YOUR_REPOSITORY>.git
cd <YOUR_REPOSITORY>

python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[web,rag,stores,dev]"
```

如果不需要 Web、RAG 或 Google Play 支持，可以只安装核心依赖：

```bash
pip install -e .
```

## 配置

复制环境变量模板：

```powershell
Copy-Item .env.example .env
```

macOS/Linux：

```bash
cp .env.example .env
```

默认安全配置为：

```dotenv
LLM_ENABLED=false
LLM_PROVIDER=none
ALLOW_NETWORK=false
```

不要提交 `.env`、API Key、运行数据库或用户上传资料。

## 快速验证

```powershell
python cli.py --doctor
python -m pytest tests/test_models tests/test_lib tests/test_contracts -q
```

项目安装后也可以使用控制台命令：

```powershell
competitive-analysis --doctor
```

## CLI 示例

```powershell
# 规则模式解析产品描述
python cli.py "面向 Z 世代的短视频社交平台" --json --validate

# 查看内置示例
python cli.py --list-examples

# 创建并启动工作流
python cli.py workflow-start --description "面向 Z 世代的短视频社交平台"

# 查询工作流状态
python cli.py workflow-status --run-id <RUN_ID>

# 从当前门禁继续
python cli.py workflow-resume --run-id <RUN_ID>
```

工作流命令支持 `--json` 时，stdout 应只包含 JSON，日志写入 stderr。调用方还应检查退出码：

| 退出码 | 含义 |
|---:|---|
| 0 | 成功或工作流完成 |
| 1 | 程序错误 |
| 2 | 正常停在人工门禁 |

## Web 服务

```powershell
python -m uvicorn api.app:app --host 127.0.0.1 --port 8000
```

打开 `http://127.0.0.1:8000`。

建议默认只监听回环地址。公开部署前必须额外配置身份认证、反向代理、HTTPS、上传大小限制和允许的 CORS 来源。

## 项目结构

```text
ccstudy/
├── adapters/       # 外部数据源适配器
├── api/            # FastAPI 应用和路由
├── docs/           # 架构、数据和已知问题说明
├── examples/       # 小型演示案例
├── lib/            # 配置、校验、会话和通用工具
├── models/         # 数据模型
├── rag/            # 文档解析、索引、检索和证据处理
├── services/       # 工作流与业务服务
├── stages/         # 当前主工作流阶段
├── stages_v2/      # 实验性工作流
├── templates/      # Web/报告模板
├── tests/          # 单元和集成测试
├── cli.py          # CLI 入口
└── pyproject.toml  # 依赖、打包和工具配置
```

`runs/`、`real_inputs/`、`.venv/`、SQLite 数据库和日志均为本地内容，不属于公开源码。

## 测试和质量检查

核心离线检查：

```powershell
ruff check --select E9,F63,F7,F82 .
python -m pytest tests/test_models tests/test_lib tests/test_contracts -q
```

完整回归：

```powershell
python -m pytest -m "not requires_network and not requires_api_key"
```

完整回归当前仍包含已知失败，因此发布状态标记为 Alpha。网络和真实 API 测试必须显式选择运行，并且不应成为默认 CI 的外部依赖。

## 数据与版权

仓库不分发第三方行业报告或真实用户输入。需要市场资料时，请从权利人或官方网站自行获取，并确认使用和再分发权限。详见 [docs/data_sources.md](docs/data_sources.md)。

## 贡献

提交代码前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)。安全问题请按照 [SECURITY.md](SECURITY.md) 私下报告，不要在公开 Issue 中粘贴 API Key、用户输入或未脱敏报告。

## 许可证

源代码采用 [MIT License](LICENSE)。第三方数据、报告和商标不因本项目许可证而获得再授权。
