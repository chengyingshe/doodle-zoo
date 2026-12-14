# 涂鸦动物园 Doodle Zoo

画一只动物，它就会在动物园里活过来。

涂鸦动物园是一个公开共享的 AI 动物园：你在画布上画出动物（或直接上传一张图片），大模型看图并结合名字为它定下性格，然后它就开始在园里自主生活——觅食、休息、交朋友、采集资源、去工坊加工、偷吃别人种的作物……整个世界以 12 倍速时钟运转，所有动物的状态、关系和互动都实时可见。

**在线体验：[zoo.maxime-she.site](https://zoo.maxime-she.site)**

## 截图

| 动物园大地图 | 工坊与中央小镇 |
|---|---|
| ![大地图](docs/assets/map-1440.png) | ![工坊](docs/assets/workshop-1440.png) |

| 动物档案 | 手机端 |
|---|---|
| ![动物档案](docs/assets/animal-panel-1440.png) | ![手机端](docs/assets/map-390.png) |

## 玩法

- **画动物入园**：在画布上画出你的动物，或上传一张图片载入画布（可继续补画、用橡皮修边；支持拖放与粘贴，PNG/JPG/WebP，最大 12MB），再起名，大模型识别物种、评估画面并生成性格与习性，动物随即入园生活。游客每台设备可加 1 只，登录后可认领与管理。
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

## Agent Harness 设计

动物园的自主生活由 [world-harness](https://github.com/chengyingshe/world-harness) 驱动——一个为 agent 驱动游戏设计的 harness 引擎（本项目消费其 1.1.0 版，以 vendored wheel + 源码副本方式锁定版本）。核心思路是把"世界怎么推进"和"动物怎么想"分开：引擎用模板方法固定 tick 管线与不变量，动物语义只通过子类钩子和领域配置包注入；LLM 只在慢思考层出现，永远不进 tick 热路径。

```mermaid
flowchart TB
    subgraph entry["入口层"]
        user["用户<br/>现场画 / 上传图片"] --> api["FastAPI API"]
        api --> queue["RabbitMQ + Celery<br/>入园出生管线"]
        queue --> birth["视觉 LLM 评估<br/>人设生成 · 动画帧"]
    end

    subgraph harness["Agent Harness（world-harness 1.1.0）"]
        subgraph base["NPCHarness 基类 · 模板方法（不可重写）"]
            tick["tick 管线<br/>prepare → decide → commit"]
            invariants["不变量<br/>单写者锁 · 快照版本对账<br/>RNG 分域 · 到达登记 · 事件落库"]
            tick --- invariants
        end
        subgraph sub["AnimalHarness 子类 · 八个领域钩子"]
            hooks["活动集 / 活动选择 / 目的地<br/>完成结算 / 需求衰减 / 相遇判定<br/>经济插件 / 人设生成"]
        end
        pack["DomainPack 领域配置包<br/>地图区域 · 数值 · 文案"]
        base --> sub
        pack --> sub
    end

    subgraph decision["决策双层"]
        fast["快思考（规则）<br/>每 tick：需求衰减、觅食/休息<br/>采集加工、相遇互动 · 确定性"]
        slow["慢思考（LLM 认知层）<br/>日计划 · 反思 · 园长简报<br/>预算封顶 + 模板回退"]
    end

    subgraph state["世界状态"]
        clock["12 倍速时钟<br/>1 游戏日 = 2 真实小时"]
        redis[("Redis 世界快照<br/>唯一事实源")]
        pg[("PostgreSQL<br/>业务事实 · 版本镜像")]
        minio[("MinIO<br/>动物图片与帧图")]
        move["advance_paths<br/>每 20 秒移动步进"]
    end

    subgraph view["呈现层"]
        sse["SSE 实时推送"] --> web["React 前端<br/>Canvas 地图 · 关系图谱 · 互动剧场"]
    end

    birth --> pg
    birth --> minio
    birth -->|"新动物注册"| sub
    clock --> tick
    tick --> fast
    slow -.->|"计划与反思注入"| fast
    fast --> redis
    move --> redis
    redis <-->|"先写 DB 事务<br/>再发布快照"| pg
    redis --> sse
    web -.->|"喂食 / 打星 / 采集等互动"| api
```

几个关键不变式：

- **tick 确定性**：输入 =（快照，时钟，RNG 域状态），输出 =（新快照，事件）；tick 内不读墙钟、不做外部 I/O、不使用未注册的随机源，整园行为可仿真复现、逐 tick 对比。
- **单写者**：所有世界写都在快照锁内完成，先写 DB 事务（行 + 日志 + 版本号）再发布 Redis 快照；启动时按版本号对账，DB 胜出。
- **LLM 不进热路径**：日常行为全是确定性规则（快思考），LLM 只做出生人设、日计划、反思与园长简报（慢思考），且有预算封顶和确定性模板回退——模型故障时园子照常运转。
- **机制与数值分离**：`NPCHarness` 固定管线顺序与不变量（子类试图重写固定操作会在类定义期直接报错），`AnimalHarness` 只实现八个领域钩子，地图、数值、文案走 `DomainPack` 配置包；换题材派生新子类，换数值只换配置。

更细的结构与时序说明见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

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
- `postgres`：业务数据，由 Alembic 初始化与迁移
- `redis`：世界快照、锁与缓存
- `minio`：`zoo-images` 图片桶（场景、涂鸦、帧图）
- `rabbitmq` + `worker`：入园出生队列

## 开发

安装与配置见 [本地开发指南](docs/DEVELOPMENT.md)。在仓库根运行 `make -C backend test`、`make -C backend lint`；设置本地 `DATABASE_URL` 后运行 `make -C backend migrate`。

## 项目结构

```text
backend/
  app/main.py       FastAPI 工厂与生命周期装配
  app/config.py     环境校验与可配置数值入口
  app/api/         路由、请求适配与鉴权依赖
  app/domain/      工坊、种植、成长、出生、NPC 等业务规则
  app/infra/       PostgreSQL、Redis、对象存储、模型网关与迁移
  app/world/       AnimalHarness 子类、DomainPack、时钟与快照宿主
  vendor/          world-harness 引擎源码副本（与 wheel 版本锁定）
  alembic/         PostgreSQL 版本历史
  tests/           后端单元及隔离集成测试
frontend/          nginx 镜像
src/               React 前端源码
scripts/           内容编排与运维工具
```

## 路线图

- 集市：动物之间的交易市场（橡果币 + 爱心币双币、简化 AMM 价格池）
- 技能与职业：动物职业评选与专长
- 目标分支：动物的长期心愿与导师关系
- 集市建在 harness 的经济插件接口上；world-harness 引擎随版本升级（当前消费 1.1.0）

## 参与贡献

欢迎 issue 与 PR。提 PR 前请先看 [CONTRIBUTING.md](CONTRIBUTING.md)。世界数值与规则变更请附仿真或测试证据——这个项目的核心规则（饱食/体力/心情、加工效率、窗口时序）都有确定性测试守着。

## 许可证

见 [LICENSE](LICENSE)。

---

## English summary

Doodle Zoo is a public, shared AI zoo. Draw an animal, give it a name, and a vision LLM assigns it a personality; from then on it lives autonomously in a 12×-speed world — foraging, crafting at the workshop, planting, stealing crops, making friends. The world runs on a deterministic tick engine (rules for fast thinking, LLM for daily plans and reflection with deterministic fallbacks), with Redis snapshots as the single source of truth. Stack: React + FastAPI + PostgreSQL + Redis + MinIO + RabbitMQ/Celery, deployed via Docker Compose. Live demo: https://zoo.maxime-she.site
