# 涂鸦动物园迁移三期报告

完成时间：2026-12-01（服务器时区 Asia/Shanghai）

## 1. 前端改造

- 新入园流程改为「画图 → 名字/随机名字 → `POST /api/animals/analyze` → 出生进度」。移除了种类选择、性格标签、园长打分、60 分门槛和特批页。
- 出生页轮询 `GET /api/animals/{id}/birth`，分别显示画面/性格分析、动作帧生成、关系判断进度；动作帧不完整时提供重试入口。
- 新增“我的动物”入口：同设备多只动物先显示列表；园区点击自己的动物、动物档案顶部均可直达完整面板。
- 新增动物面板四块：实时状态、出生基线/当前属性对比及原因、按亲密度排序的关系列表、近期动态。只按 `/panel` 返回字段渲染；owner 显示完整块，public 不自行推断权限。
- 新增全园关系图谱：节点为动物、边展示关系类型；可聚焦单只动物、查看全部关系、点击边查看亲密度/信任度/关系小传。
- 全局订阅 `/api/world/stream`，EventSource 断线自动重连；世界事件更新动作、位置、台词、播报并刷新聚合数据。
- 喂食、安抚、呼唤改走 `POST /api/world/events`；打星、采集、任务、排行榜继续对接 FastAPI 兼容接口。
- 原图、动作帧均直接使用后端返回的 MinIO URL。
- 保留六栖息地、中心广场、90px 像素碰撞、暗黑模式、分类食物、自创种类展示及现有采集/任务/排行榜能力。
- 仓库扫描未发现 `supabase.co`、`blob.vercel-storage.com`、Vercel 或 Supabase 运行时代码引用。

## 2. 构建和容器验证

- `npm --prefix /home/ubuntu/zoo run build`：通过（TypeScript 与 Vite production build 成功）。
- `git diff --check`：通过。
- `docker compose build frontend`：通过；容器内再次执行 production build 成功。
- `docker compose up -d --force-recreate frontend`：成功。
- `docker compose ps`：postgres、redis、minio、backend、frontend 五个服务均为 healthy。
- 从 frontend 容器实测 `/`、`/mine`、`/graph`、`/draw` 均返回 200（nginx SPA fallback）。

## 3. 完整入园与动作帧验证

- 用本地生成的 PNG 测试图调用 multipart 入园接口：HTTP 200，识别为 cat，分配到林地。
- 出生轮询结果：analysis=complete、frames=complete、relationships=complete。
- 动物列表返回 MinIO 原图 URL；frames 含 `walk1`、`walk2`、`eat`、`sleep` 四帧。前端按移动、喂食事件、睡眠状态切换对应帧。
- 创建第二只临时动物后，图谱为 2 个节点、1 条边，关系生成成功。

## 4. 面板权限、SSE 与旧功能实测

- 主人 deviceId 请求面板：HTTP 200、`access=owner`，含 `currentState`、`attributes`、`recentEvents`、`trend`，四块数据源齐全。
- 陌生 deviceId 请求同一面板：HTTP 200、`access=public`，不含上述 owner 字段；前端仅按返回字段展示公开档案、关系和公开动态。
- SSE：连接 `/api/world/stream` 返回 200；提交喂食事件后收到 `visitor_feed`。
- 喂食后状态层饱食值由 74.5 变为 100，随后 SSE 结算事件驱动面板刷新。
- 采集：`POST /api/collectFood` 返回 200，成功采到苹果。
- 打星：`POST /api/rateAnimal` 返回 200，测试设备评分为 5 星。
- 喂食：`POST /api/world/events` 返回 200、queued=true。

## 5. 清理与交付状态

- 删除两只验收动物及其 personas、birth_jobs、relationships、events、snapshots、agent states、测试设备、测试榜单记录，并清空 Redis 世界快照。
- 最终数据库：animals=0、relationships=0、world_events=0，保持空园交付。
- 未修改 DNS，也未修改 Traefik 全局配置。

## 6. Git

- 前端实现提交 SHA：ee09307；本报告补记提交的最终 SHA 见交付消息与 `git log -1`。
- 推送目标：`git@github.com:chengyingshe/doodle-zoo.git main`。

PHASE3 DONE
