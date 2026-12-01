# 涂鸦动物园迁移二期补缺报告

完成时间：2026-12-01（服务器时区 Asia/Shanghai）

## 1. 每日成长回归批处理

- 在 FastAPI lifespan 内启动 `AsyncIOScheduler(timezone="Asia/Shanghai")`，每天 00:00 执行 `daily-growth-regression`，并设置单实例与合并补跑。
- 回归为纯规则计算，不调用 LLM：按 `DYNAMICS_REGRESSION_RATE` 向出生基线移动，受 `DYNAMICS_SLOW_BAND`（默认 ±2）和当日 `DYNAMICS_DAILY_DRIFT_CAP` 约束。
- 每只动物写 `attr_snapshots` 和 `world_events.action=daily_growth_regression`；批次写 `job_runs`，包含状态、起止时间和处理统计。
- 增加管理端点：`POST /api/admin/settle/daily-regression`。
- 手动验证创建两条临时动物记录，将 boldness 设为 6（基线 5）、speed 设为 4（基线 5），调用后分别变为 5.9 与 4.1；`attr_snapshots` 和 `world_events.delta.growth` 均有记录，方向朝基线且未越过基线 ±2。验证记录随后全部清理。

## 2. 关系大事件摘要重述

- 双边结算先规则更新 affinity/trust，再计算该次变化幅度。
- 当变化幅度达到 `RELATIONSHIP_SUMMARY_THRESHOLD`（默认 0.15），或事件属于捕食、结交、冲突等重大事件集合时，调用模型，仅重写对应 `(a_id,b_id)` 关系边的 `summary`，并可更新 `kind`。
- 日常小变动不满足阈值且不是重大事件时不调用模型。
- 手动验证以 `chase_caught` 触发重大事件：接口返回 `summaryRewritten=true`，目标边摘要从测试占位文案改写为事件小传；数据库仅有一条临时关系边，因此未影响其他边。验证记录随后清理。

## 3. Docker 完整重建与运行验证

- `docker compose build --no-cache backend` 成功；因公网下载极慢，干净构建耗时约 84 分钟，最终安装 108 个依赖并包含 APScheduler。
- `docker compose build` 成功，backend/frontend 两个本地镜像均构建完成。
- `docker compose up -d --force-recreate` 后五个服务全部 `Up (healthy)`。
- 运行容器镜像 ID 与刚构建的 `zoo-prod-backend:latest`、`zoo-prod-frontend:latest` 镜像 ID 分别完全一致，不是旧容器补包结果。
- 容器内验证：`GET /health` 返回 200；`GET /api/state?deviceId=phase2b-check` 返回 200。

## 4. 管理结算接口鉴权

- 使用仓库外环境变量 `ADMIN_TOKEN`；若不存在则通过 `openssl rand` 生成并写入 `/home/ubuntu/.zoo-prod.env`，文件权限保持 600。报告及命令输出未记录密钥值。
- 所有 `POST /api/admin/settle/*` 端点统一要求 `X-Admin-Token` 请求头，常量时间比较：缺失返回 401，错误返回 403。
- 验证：无请求头调用每日回归端点返回 401；带正确请求头返回 200。
- `.env.example` 仅增加空的变量名示例，没有 secret。

## 5. 测试残留清理

- 清理前确认 11 条旧 `world_events` 均无 actor/target，内容与二期报告中的动作、喂食、环境和双边验收一致，且 animals/relationships/personas 均为 0。
- 删除 11 条旧记录；本期临时验收动物、关系、快照、事件和 job_runs 也已清理。
- 最终数据库计数：animals=0、relationships=0、personas=0、world_events=0、attr_snapshots=0、job_runs=0，空园状态不变。

## 6. 其他验证

- `python3 -m py_compile backend/app/*.py` 通过。
- `npm run build` 通过。
- `docker compose config -q` 通过。
- `git diff --check` 通过。
- `DEPLOY.md` 已在仓库中，并明确注明 `DEPLOY_SSH_KEY`。
- 仓库 secret 模式扫描未发现实际 token、密码、私钥或 API key。

## 7. Git 提交与推送

- 已创建单一提交 `zoo: phase1 infra + phase2 harness`。
- 使用 `git -c http.version=HTTP/1.1 push origin main` 推送三次均失败：两次为远端 TLS 连接异常，一次为当前非交互环境无法读取 GitHub 用户名。按任务约束未改用其他复制方式，也未继续超次数重试。

PHASE2B BLOCKED（代码、验证、部署与单一提交均完成；仅 origin main 推送在三次 HTTP/1.1 尝试后仍失败。）
