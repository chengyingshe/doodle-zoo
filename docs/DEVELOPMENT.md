# 本地后端开发

使用 Python 3.12。生产 Compose 的挂载路径面向服务器，不要直接用它启动本地数据库。创建本地 `.env`（基于 `.env.example`），使用本地地址和独立凭据，并配置本地 Redis、MinIO 图片桶、Celery broker 与模型端点。可使用开发专用容器，例如：

```bash
docker run --rm -d --name zoo-dev-pg -p 127.0.0.1:55432:5432 -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16-alpine
docker run --rm -d --name zoo-dev-redis -p 127.0.0.1:56379:6379 redis:7-alpine
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt ./vendor/world-harness pytest ruff
export DATABASE_URL=postgresql://postgres@127.0.0.1:55432/postgres
make migrate
make test
make lint
```

启动 API 前，把开发环境变量导出到当前 shell，再从 `backend/` 运行 `python -m uvicorn app.main:app --reload`。测试若需运行 PostgreSQL 用例，将 `WORKSHOP_TEST_DSN`、`PLANTING_TEST_DSN` 和 `ZOO_TEST_DATABASE_URL` 指向独立、可丢弃的数据库，绝不指向生产库。

新增区域见 [区域包说明](../scripts/world/README.md)，新增配方更新 `backend/app/workshop_config.json` 与对应测试。新增修订使用 `python -m alembic revision -m "describe change"`，然后在隔离库执行 `make migrate`。发布流程见 [DEPLOY.md](../DEPLOY.md)。

world-harness 由 `backend/vendor/world-harness` git submodule 提供，当前固定在
v1.1.0（提交 `55c228d`）。同步更新：
`git submodule update --remote backend/vendor/world-harness`，然后运行全量测试，
再创建发布 tag 并部署。要固定到指定版本：
`git -C backend/vendor/world-harness checkout <tag-or-commit>`，回到主仓库提交
submodule 指针。
Zoo 通过 `Settlement` 注入结算操作，由内核固定社交、快照、资源与事件顺序。
工坊的逐动物数据库版本仍是持久化版本；启动、决策和移动在原锁内走统一对账入口，
Redis 发布不另造版本号。
