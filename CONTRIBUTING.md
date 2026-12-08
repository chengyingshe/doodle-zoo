# 参与贡献 Contributing

感谢你对涂鸦动物园的兴趣！这是一个持续运营中的开源项目，欢迎 issue、PR 与玩法建议。

## 报告问题

- Bug 请用 Bug 模板，写清复现步骤、期望与实际行为，最好附截图或录屏。
- 玩法与功能建议请用功能建议模板，说明你想解决的体验问题。

## 提交代码

1. Fork 仓库，从 `main` 切分支。
2. 改动尽量小而聚焦，一个 PR 做一件事。
3. 后端改动请跑 `make -C backend test` 与 `make -C backend lint` 并确保通过；涉及世界规则（需求衰减、加工、窗口时序、随机数顺序）的改动请附测试或仿真证据，并说明对确定性轨迹的影响。
4. 前端改动请在桌面与 390px 移动宽度下各看一遍，注意浮层与底部按钮不要互相遮挡。
5. 不要提交任何真实密钥、`.env` 或生产数据；新配置项加到 `.env.example` 并写占位值。
6. 从 `backend/` 运行 `python -m alembic revision -m "describe change"` 创建修订。采用 expand-only，审阅所有生成或手写 SQL；未配置 ORM metadata，不使用未经审查的 autogenerate。勿修改已发布的修订。

业务规则放 `domain`，HTTP 适配放 `api`，连接与外部服务放 `infra`，引擎宿主放 `world`。`domain` 不得导入 `api`，`infra` 不得导入业务。搬运 PR 每个模块提交都需聚焦测试和正式逐 tick 对比（1005/1005、无差异、逐字节相同）。

## 世界内容贡献

新区域、新物种、新配方都欢迎：区域包格式见 `scripts/world/README.md`，配方与数值在 `backend/app/workshop_config.json`。内容改动同样需要测试通过。

## 讨论

玩法讨论与设计取舍优先开 issue 说清楚再动手，避免大改动白做。核心数值（饱食/体力/心情衰减、加工效率公式、窗口语义）属于冻结规则，调整需要先在 issue 里达成一致。
