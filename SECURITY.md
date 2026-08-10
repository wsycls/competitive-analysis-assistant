# Security Policy

## Supported versions

当前项目处于 Alpha 阶段，只维护默认分支上的最新版本。

## Reporting a vulnerability

请使用 GitHub 仓库的 **Security → Report a vulnerability** 私下提交安全报告。不要在公开 Issue、Discussion 或日志中粘贴：

- API Key、Token、Cookie 或认证头；
- 用户上传内容和运行数据库；
- 未脱敏的路径、报告或业务数据；
- 能够直接利用漏洞的敏感生产细节。

报告建议包含受影响版本、复现条件、影响范围和可行的缓解建议。

## Deployment warning

默认 Web 服务用于本机开发，不包含完整的生产身份认证和租户隔离。公开部署前至少需要：

- HTTPS 和可信反向代理；
- 身份认证与授权；
- 严格 CORS allowlist；
- 上传大小、文件类型和速率限制；
- 独立的运行目录和最小文件权限；
- 密钥管理、审计和备份策略。

不要将含真实资料的 `runs/`、`real_inputs/` 或数据库发布到互联网。
