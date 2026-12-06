# 涂鸦动物园一期实施报告

实施日期：2026-12-01
工作目录：`/home/ubuntu/zoo`
Compose project：`zoo-prod`

## 1. 完成内容

### 仓库与清理

- 按任务书删除旧 `/home/ubuntu/zoo` 与 `/data/disk/projects/zoo-prod`，随后从公开 GitHub 仓库以 HTTP/1.1、depth 1 成功克隆。
- 未使用任何其他来源的代码副本。
- 从零建库，未导入任何历史动物、设备、榜单或访客数据。
- 删除旧 `api/` serverless 实现、旧数据库 schema、历史数据快照和旧存储相关脚本。
- 全仓静态检查确认不再存在任务书禁止的旧服务域名、变量名或客户端依赖。

### Docker Compose

`/home/ubuntu/zoo/docker-compose.yml` 定义且实际运行五个服务：

1. `postgres`：PostgreSQL 16
2. `redis`：Redis 7，AOF 已开启
3. `minio`：MinIO latest
4. `backend`：Python 3.11 + FastAPI，单 worker
5. `frontend`：nginx 托管 Vite 构建产物

内部网络为 `zoo-prod-net`；frontend、backend、minio 同时接入外部 `traefik-net`。Traefik 标签实现：

- `Host(zoo.maxime-she.site)` → frontend
- `Host(...) && PathPrefix(/api)` → backend，优先级高于 frontend
- `Host(...) && PathPrefix(/img)` → MinIO，去除 `/img` 前缀

数据 bind mount：

- `/data/disk/projects/zoo-prod/postgres`
- `/data/disk/projects/zoo-prod/minio`
- `/data/disk/projects/zoo-prod/redis`

未修改 DNS 或 Traefik 全局配置。

### 环境变量

- 重写 `/home/ubuntu/.zoo-prod.env`，权限为 `600`。
- PostgreSQL 和 MinIO 凭证由 `openssl rand` 新生成。
- 模型 API key 从既有环境文件读取后仅写入生产 env，执行过程、日志和本报告均未输出其值。
- env 包含数据库、Redis、MinIO、LLM、视觉模型、生图模型及动态参数完整配置。
- 仓库只保留无 secret 的 `.env.example`。

### 后端

文件位置：

- `backend/app/main.py`
- `backend/requirements.txt`
- `backend/Dockerfile`

已实现：

- `GET /health` → `{"status":"ok"}`
- `GET /api/state` → 从 PostgreSQL 读取 `meta` 与 `animals`
- `GET /api/animals/{id}/panel` → HTTP 501，留待二期

`agentscope==2.0.12` 已精确锁定，并在运行中的 backend 容器内成功 import，实际版本输出为 `2.0.12`。数据访问使用 `asyncpg` 直连 PostgreSQL。

### 数据库 schema

迁移文件：`backend/migrations/001_initial.sql`

已创建原有七表：

- `meta`
- `animals`
- `custom_species`
- `keeper_board`
- `devices`
- `trees`
- `sources`

新增四表：

- `personas`
- `relationships`
- `world_events`
- `attr_snapshots`

`animals` 保留原字段并增加 `diet`、`attrs jsonb`、`traits jsonb`、`image_key`；`personas` 包含性格/特性基线值与当前值、小传、说话风格、园长点评、原图 key 和 prompt 留档字段。

初始化只写入一行：`meta(id=1, next_id=1, next_custom_id=1)`。

### 图片与 MinIO

初始化脚本：`scripts/init-minio.sh`

仅使用 Git 仓库已有文件，未从任何外部旧对象存储下载数据：

- `scenes/`：22 个对象
- `drawings/`：6 个对象
- `frames/`：0 个对象
- 总对象数：28

前端场景与装饰图片已改为同源 `/img/zoo-images/scenes/...`。

### 前端

- `frontend/Dockerfile` 使用 Node 22 构建 Vite，然后由 nginx 提供静态文件。
- `frontend/nginx.conf` 支持 SPA fallback 与容器健康检查。
- 本地和镜像内 `npm run build` 均通过。
- npm audit 报告 2 个上游依赖漏洞（1 moderate、1 high）；本期未执行可能引入 breaking change 的 `npm audit fix --force`。

### CI/CD

- Workflow：`.github/workflows/deploy.yml`
- 部署说明：`DEPLOY.md`
- 触发：推送 `v*` tag
- 使用 `DEPLOY_SSH_KEY` 登录服务器。
- 部署前只检查 env 文件存在、权限正确、关键变量非空，不输出值。
- `git -c http.version=HTTP/1.1 fetch origin --tags` 最多重试 3 次，失败间隔 30 秒。
- checkout 精确 tag 后执行 `docker compose up -d --build` 并检查 backend 健康。
- 未创建 GitHub secret；未 commit；未 push。

## 2. 验证结果

### 容器

最终五个服务均为 running/healthy：

- backend：healthy
- frontend：healthy
- minio：healthy
- postgres：healthy
- redis：healthy

### API 与 Traefik（未改 DNS）

使用本机回环地址和 `--resolve zoo.maxime-she.site:443:127.0.0.1` 验证：

- frontend `/`：HTTP 200
- backend `/api/state`：HTTP 200
- MinIO 图片 `/img/zoo-images/scenes/park-map.png`：HTTP 200
- backend 容器内 `/health`：HTTP 200，返回 `{"status":"ok"}`
- backend 容器内 `/api/state`：HTTP 200，返回 `meta` 和 `animals: []`
- `/api/animals/1/panel`：HTTP 501

`/api/state` 实际响应：

```json
{"meta":{"id":1,"next_id":1,"next_custom_id":1},"animals":[]}
```

### PostgreSQL 表与行数

| 表 | 行数 |
|---|---:|
| meta | 1 |
| animals | 0 |
| custom_species | 0 |
| keeper_board | 0 |
| devices | 0 |
| trees | 0 |
| sources | 0 |
| personas | 0 |
| relationships | 0 |
| world_events | 0 |
| attr_snapshots | 0 |

`meta` 内容为 `1 | 1 | 1`。空业务表符合“从零开始”的要求。

### Redis

`appendonly` 实际值为 `yes`。

### 静态检查

- `docker compose config -q`：通过
- `npm run build`：通过
- `git diff --check`：通过
- 禁止的旧服务域名、变量名全仓 grep：无结果
- `/home/ubuntu/.zoo-prod.env` 权限：`600`

## 3. 验证命令

```bash
cd /home/ubuntu/zoo
docker compose config -q
docker compose ps -a
docker compose exec -T backend python -c 'import agentscope; print(agentscope.__version__)'
docker compose exec -T backend python -c 'import urllib.request; print(urllib.request.urlopen("http://localhost:8000/health").read())'
docker compose exec -T postgres psql -U zoo -d zoo -c '\dt'
docker compose exec -T postgres psql -U zoo -d zoo -c 'select * from meta;'
curl -k --resolve zoo.maxime-she.site:443:127.0.0.1 https://zoo.maxime-she.site/api/state
curl -k --resolve zoo.maxime-she.site:443:127.0.0.1 -I https://zoo.maxime-she.site/img/zoo-images/scenes/park-map.png
npm run build
git diff --check
```

## 4. 缺失图片清单

仓库不存在以下资源，因此按要求未自行从外部旧对象存储下载：

- 任何新动物原画
- 任何 AI 动作帧：`walk1`、`walk2`、`eat`、`sleep`
- 设计文档演示中的第四只动物“小芙芙”原画及动作帧
- 非仓库自带的历史用户动物图片

仓库已有的 22 张场景/装饰图和 6 张动物 PNG 均已上传。

## 5. 未完成或注意事项

- 未修改 DNS；当前公网域名仍按任务书所述指向旧站点。服务器侧路由已通过本机回环验证。
- 未创建 GitHub secret；需要人工添加 `DEPLOY_SSH_KEY`。
- 未执行 tag 部署，因为任务书禁止 commit/push，workflow 只能在提交并推送 tag 后实跑。
- 本期按范围只实现后端骨架，不实现二期 Agent/Harness、入园流程或前端业务改造；现有旧前端会调用尚未在一期实现的旧写接口，这些调用会得到 404，属于明确排除的后续范围。
- `npm audit` 有 1 moderate、1 high；构建与运行不受影响，建议后续单独评估升级，避免强制升级导致前端 breaking change。
- MinIO 使用任务书要求的 `latest` 标签；实际拉取版本可从容器 image metadata 查询。生产稳定后建议经人工批准固定 digest。

PHASE1 DONE
