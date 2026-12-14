# 架构说明

涂鸦动物园是一个"确定性世界引擎 + LLM 认知"的混合系统。本文只讲结构与不变式，数值细节以代码与 `backend/app/workshop_config.json` 为准。

## 世界推进

- 世界以 12 倍速时钟运行：1 游戏日 = 2 真实小时。决策 tick 每 3 真实分钟（36 游戏分钟）推进一次，移动由 `advance_paths` 每 20 秒步进。
- 世界快照存 Redis（`world:snapshot`），是动物状态（饱食/体力/心情、位置、背包等）的唯一事实源；所有写在 `lock:world:snapshot` 锁内完成：先写 DB 事务（行 + 日志 + 版本号），再发布快照。启动时按版本号对账，DB 胜出。
- tick 是确定性的：输入 =（快照， 时钟， RNG 域状态），输出 =（新快照， 事件）。tick 内不读墙钟、不做外部 I/O、不使用未注册的随机源——这让整园行为可仿真复现、可逐 tick 对比。

## 动物决策

- 快思考（规则）：需求衰减、觅食/休息/喝水等生存行为、采集目标与加工目标选择、相遇互动判定，全部确定性规则，按性格参数（勤奋度等）微调。
- 慢思考（LLM）：出生时的人设生成、每日计划与反思，经 AgentScope 调用 OpenAI 兼容模型；LLM 不可用时有确定性模板回退，园子不会因为模型故障停摆。
- 到达注册：动物走进工坊格子时由 `advance_paths` 注册到达意图，加工窗口在决策 tick 上结算——这条时序是生产验证过的修复，改动移动或窗口逻辑时请先读对应测试。

## 主要模块（backend/app）

- `harness.py`：世界 tick 管线、快照存取、活动选择与完成、相遇处理、动物注册表
- `workshop.py`：工坊加工（工位/队列/预留与扣除/效率/暂停恢复）、背包与收藏墙、镜像对账
- `planting.py`：花田与果园、收获归属与防偷吃竞态
- `interactions.py`：互动事件记录与模板文案（园中动态、朋友列表）
- `director.py` / `npc.py`：园长（LLM 简报/点评/对话，预算封顶）与饲养员/兽医（规则）
- `birth_pipeline.py`：入园出生管线（分析→出生），元数据只在出生完成事务写入
- `growth.py` / `progression.py`：经验、等级、成就播报
- `world.py`：地图、寻路与移动步进

## 后端分层

`api → domain → infra`；`world` 负责引擎宿主并组合业务规则、基础设施和 `world_harness`，`world/geometry.py` 与时钟可供业务使用。`main.py` 是组合根。禁止 domain 导入 api、infra 导入业务。出生入口位于 `domain/birth.py`，NPC 位于 `domain/npc/`。

## 部署

Docker Compose 单机部署；`v*` tag 触发 GitHub Actions，经受限部署密钥 SSH 到服务器执行部署脚本（串行构建、容器与路由双层健康检查）。细节见根目录 `DEPLOY.md`。后端建池前在独立线程中运行 Alembic；空库执行 `upgrade head`，无版本表且检测到 `meta` 和 `animals` 的完整旧库先 stamp `0001_baseline`，已有版本表按历史升级。迁移错误阻止启动。旧库必须先核实已完成原 22 个迁移。

## Agent Harness

动物驱动由 world-harness 引擎（当前消费 1.1.0，vendored wheel + `backend/vendor/world_harness` 源码副本锁定版本）提供：`NPCHarness` 基类以模板方法固定 tick 管线与不变量（单写者锁、快照版本对账、RNG 分域、到达登记、事件落库，固定操作不可被子类重写），`AnimalHarness`（`backend/app/world/animal_harness.py`）只实现八个领域钩子（活动集、活动选择、目的地、完成结算、需求衰减、相遇判定、经济插件、人设生成），地图与数值走 `DomainPack` 配置包。本项目系统 workflow 图见仓库根 README「系统 Workflow」；引擎框架设计图见 world-harness 仓库 README「Architecture」。集市（动物交易）将在引擎的经济插件接口上实现。
