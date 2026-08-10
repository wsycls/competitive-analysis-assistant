# Contributing

感谢参与 Competitive Analysis Web Agent。

## Development setup

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[web,rag,stores,dev]"
```

## Before opening a pull request

至少运行：

```powershell
ruff check --select E9,F63,F7,F82 .
python -m pytest tests/test_models tests/test_lib tests/test_contracts -q
python cli.py --doctor
```

如果修改工作流、API、RAG 或报告生成，还应运行对应测试目录。涉及网络或真实 API 的测试必须使用 marker 标记，默认离线测试不得依赖外部服务。

## Code and data rules

- 不提交 `.env`、API Key、Cookie、登录态或用户数据。
- 不提交 `runs/`、SQLite 数据库、日志、虚拟环境和缓存。
- 不提交无法确认再分发许可的报告或平台导出。
- 未知事实保持为空，不用生成值冒充真实采集结果。
- 合成测试数据必须明确标注。
- 新功能应同步更新 README、已知问题和测试。

## Pull request scope

建议一个 PR 只解决一个明确问题，并包含：

1. 变更目的；
2. 主要实现；
3. 验证命令和结果；
4. 数据/兼容性影响；
5. 尚未解决的问题。

不要在同一 PR 中混入大规模格式化、生成文件或无关重构。

