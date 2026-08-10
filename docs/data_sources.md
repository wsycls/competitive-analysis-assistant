# Data Sources and Redistribution Policy

## Public repository policy

公开仓库只包含源代码、小型合成样例和测试夹具，不包含：

- 用户上传的产品描述或业务数据；
- 工作流运行目录和 SQLite 数据库；
- 第三方付费报告；
- 无法确认再分发许可的行业 PDF、Excel 或 Word 文件；
- API 响应缓存、日志和检索索引。

上述内容默认位于 `real_inputs/`、`runs/` 或本地数据库中，并由 `.gitignore` 排除。

## Adding a public fixture

公开测试夹具必须满足：

1. 数据由贡献者自行创建，或明确允许再分发。
2. 不包含个人身份信息、访问令牌、客户名称或内部路径。
3. 使用最小数据量覆盖测试，不上传完整生产导出。
4. 在文件或相邻 README 中标明 `synthetic`、来源和许可。
5. 演示工作流产生的事实必须标记 `demo_mode=true`。

## Referencing external reports

需要复现实验时，建议只记录：

```text
title
publisher
official_url
accessed_at
sha256
license_or_terms
```

使用者应自行从官方来源下载，并独立确认使用条款。MIT License 仅覆盖本仓库源代码，不覆盖第三方报告、商标或数据集。
