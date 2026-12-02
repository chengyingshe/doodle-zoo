# 涂鸦动物园

一期自托管骨架：Vite + React 前端、FastAPI 后端、PostgreSQL 16、MinIO、Redis 7，统一由 Docker Compose 运行。

## 启动

生产环境变量保存在仓库外的 `/home/ubuntu/.zoo-prod.env`。仓库中的 `.env.example` 仅列变量名和非敏感示例。

```bash
docker compose config -q
docker compose up -d --build
```

服务：

- `frontend`：nginx 托管 Vite 构建产物
- `backend`：FastAPI 单进程，`GET /health`、`GET /api/state`、一期占位的动物面板接口
- `postgres`：业务事实源；初始化 SQL 位于 `backend/migrations/`
- `minio`：`zoo-images` 图片桶，使用 `scenes/`、`drawings/`、`frames/` 前缀
- `redis`：AOF 持久化，为后续世界状态和会话提供存储

一期从空库开始，不导入历史动物、设备或访客数据。`meta` 仅初始化 `id=1, next_id=1, next_custom_id=1`。

## API

```text
GET /health
GET /api/state
GET /api/animals/{id}/panel  # 一期固定返回 501
```

`GET /api/state` 从 PostgreSQL 读取 `meta` 和 `animals`；空园返回空 `animals` 数组。

## 图片

仓库自带的 `public/scenes/*.png` 上传到 `scenes/`，`seed-animals/*.png` 上传到 `drawings/`。前端通过同源 `/img/zoo-images/...` 读取对象。

## 世界地图编排

240×160 世界由 `scripts/world/regions/*.json` 区域包生成。区域格式、素材约定、连通性校验和新增区域上线步骤见 [`scripts/world/README.md`](scripts/world/README.md)。

```bash
python3 scripts/author_world.py
python3 -m pytest backend/test_world.py -s
```

## 部署

详见 `DEPLOY.md`。`.github/workflows/deploy.yml` 仅由 `v*` tag 触发，不创建或修改生产环境文件，也不修改 DNS。
