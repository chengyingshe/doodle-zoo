# 涂鸦动物园 Doodle Zoo

画一只动物，它就会在动物园里活过来。

涂鸦动物园是一个公开共享的 AI 动物园：你在画布上画出动物，大模型看图并结合名字为它定下性格，然后它就开始在园里自主生活——觅食、休息、交朋友、采集资源、去工坊加工、偷吃别人种的作物……整个世界以 12 倍速时钟运转，所有动物的状态、关系和互动都实时可见。

**在线体验：[zoo.maxime-she.site](https://zoo.maxime-she.site)**

## 截图

| 动物园大地图 | 工坊与中央小镇 |
|---|---|
| ![大地图](docs/assets/map-1440.png) | ![工坊](docs/assets/workshop-1440.png) |

| 动物档案 | 手机端 |
|---|---|
| ![动物档案](docs/assets/animal-panel-1440.png) | ![手机端](docs/assets/map-390.png) |

## 玩法

- **画动物入园**：在画布上画出你的动物并起名，大模型识别物种、评估画面并生成性格与习性，动物随即入园生活。游客每台设备可加 1 只，登录后可认领与管理。
- **自主生活**：动物按 12 倍速游戏时钟生活（1 游戏日 = 2 真实小时），有饱食、体力、心情需求，会按栖息地与食性自主觅食、休息、喝水、夜行作息，还有天气、季节与世界事件。
- **采集与工坊**：动物会采集浆果、坚果、蜂蜜、木材等资源，在工坊排队加工成果酱、干果包、蜂蜜罐、木玩具等二级品，再进一步合成星星糖、月光石等三级收藏品；加工有工位、队列、效率与暂停恢复的完整规则。
- **种植**：花田与果园共 12 块地，种下的作物成熟后归属动物收获，动物也可能偷吃并记在心里。
- **社交与关系图谱**：动物相遇会串门、玩耍、理毛、帮忙采集甚至抢作物，亲密度随互动变化，关系图谱实时呈现全园社交网络。
- **互动剧场**：园中动态信息流记录每一次互动，地图上有成对气泡与连线演出，点动物可看它和朋友们的故事。
- **成长与收藏**：动物有等级与经验，加工出的三级品进入收藏墙，稀有的金橡果是加工时的幸运彩蛋。
- **NPC 管理员**：园长（真 AI）每天写园中简报、点评世界事件并能与访客对话；饲养员阿禾按规则给饿肚子的动物喂食；兽医小白安抚心情低落的动物。LLM 调用有服务端预算封顶与模板回退。
- **世界**：240×160 的世界共 16 个区域——草原、竹林、水池、雪地、雨林、沙滩海岸、雪山营地、竹林茶馆、湖心岛等，区域由 JSON 区域包编排生成。

## 技术栈

| 层 | 技术 |
|---|---|
| 前端 | Vite + React + TypeScript，Canvas 地图渲染，SSE 实时推送 |
| 后端 | FastAPI（Python 3.12），AgentScope 驱动动物认知（日计划/反思/人设） |
| 存储 | PostgreSQL 16（业务事实源）、Redis 7（世界快照与锁）、MinIO（动物图片） |
| 异步 | RabbitMQ + Celery（入园出生管线） |
| 部署 | Docker Compose，`v*` tag 触发 GitHub Actions 自动部署 |

核心设计：世界状态以 Redis 快照为唯一事实源、单写者 tick 管线推进；动物决策是"规则快思考 + LLM 慢思考"的混合——日常行为由确定性规则驱动（可仿真复现），日计划与反思由 LLM 生成并带确定性回退；数值全部配置化，机制与数值分离。

## 快速开始

```bash
git clone https://github.com/chengyingshe/doodle-zoo.git
cd doodle-zoo
cp .env.example .env   # 填入你自己的密钥与模型配置，切勿提交真实值
docker compose up -d --build
```

启动后访问前端端口即可看到动物园。`.env.example` 列出了全部变量：数据库与对象存储凭据、LLM 与生图模型的 OpenAI 兼容端点（`LLM_BASE_URL` / `IMAGE_BASE_URL` 等）、管理员账号等。没有 LLM 配置时动物仍可按规则生活，但出生评估与园长对话需要模型服务。

主要服务：

- `frontend`：nginx 托管 Vite 构建产物
- `backend`：FastAPI，`GET /health` 健康检查，世界 tick 与全部 API
- `postgres`：业务数据，初始化 SQL 在 `backend/migrations/`（迁移脚本可重跑）
- `redis`：世界快照、锁与缓存
- `minio`：`zoo-images` 图片桶（场景、涂鸦、帧图）
- `rabbitmq` + `worker`：入园出生队列

## 开发

```bash
# 后端测试（需要隔离的测试数据库，见 backend 测试文件头注释）
python3 -m pytest backend -q

# 世界地图编排：区域包在 scripts/world/regions/*.json
python3 scripts/author_world.py
python3 -m pytest backend/test_world.py -s
```

区域格式、素材约定与新增区域上线步骤见 [`scripts/world/README.md`](scripts/world/README.md)。部署细节见 [`DEPLOY.md`](DEPLOY.md)。

## 项目结构

```text
backend/        FastAPI 后端：harness（世界 tick 与动物决策）、工坊、种植、NPC、出生管线
frontend/       前端构建（nginx 镜像）
src/            React 前端源码：地图、动物面板、关系图谱、互动剧场
scripts/        世界编排与运维脚本
seed-animals/   初始动物素材
public/         场景等静态素材
docs/           架构说明与历史阶段报告
```

## 路线图

- 集市：动物之间的交易市场（橡果币 + 爱心币双币、简化 AMM 价格池）
- 技能与职业：动物职业评选与专长
- 目标分支：动物的长期心愿与导师关系
- Agent Harness 可复用提取：将动物驱动引擎抽成通用 NPC 世界引擎，供其他游戏项目复用

## 参与贡献

欢迎 issue 与 PR。提 PR 前请先看 [CONTRIBUTING.md](CONTRIBUTING.md)。世界数值与规则变更请附仿真或测试证据——这个项目的核心规则（饱食/体力/心情、加工效率、窗口时序）都有确定性测试守着。

## 许可证

见 [LICENSE](LICENSE)。

---

## English summary

Doodle Zoo is a public, shared AI zoo. Draw an animal, give it a name, and a vision LLM assigns it a personality; from then on it lives autonomously in a 12×-speed world — foraging, crafting at the workshop, planting, stealing crops, making friends. The world runs on a deterministic tick engine (rules for fast thinking, LLM for daily plans and reflection with deterministic fallbacks), with Redis snapshots as the single source of truth. Stack: React + FastAPI + PostgreSQL + Redis + MinIO + RabbitMQ/Celery, deployed via Docker Compose. Live demo: https://zoo.maxime-she.site
