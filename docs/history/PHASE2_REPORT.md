# 涂鸦动物园迁移二期报告

完成时间：2026-12-01（服务器时区）

## 实现内容

### 入园流水线

- 新增 `POST /api/animals/analyze` multipart 接口：接收原图、名字或随机名标记、deviceId。
- 原图写入 MinIO `drawings/`；视觉模型一次结构化分析种类、食性、6 维性格、5 项特性、逐项依据、小传、说话风格、园长点评。
- 分析完成即创建 animals/personas，无总分、无准入门槛；base 保存含依据的出生值，now 保存当前数值。
- 新增 birth_jobs 记录分析、生图、关系三个阶段、尝试次数、错误和 usage。
- 后台并行生成 walk1/walk2/eat/sleep 四帧到 `frames/`，缺帧重试接口为 `POST /api/animals/{id}/frames/retry`。
- 新动物与现有动物逐对结构化关系判断；规模较大时仅同栖息地候选调用模型，其余写中性边。
- 模型地址、模型名和密钥均只读环境变量；代码未写入任何实际地址、模型名或 secret。

### Agent harness 与世界循环

- 使用 AgentScope 2.0.12 的 Agent、Msg.name、OpenAIMultiAgentFormatter、observe/reply 模式。
- 每只动物在进程内有一个 Agent，system prompt 由出生性格、特性、小传和说话风格渲染；当前值和状态通过每轮感知摘要注入。
- AgentState 序列化到 PostgreSQL agent_states；后端启动时由 PG persona/agent state 和 MinIO 原图信息重建 Agent 池。
- FastAPI lifespan 启动 asyncio 世界循环；世界快照写 Redis `world:snapshot`，事件写 PostgreSQL world_events 并发布 Redis `world:events`。
- reply usage 写 agent_states usage；配置每日 token 预算后可自动退化到规则动作。

### 关系图谱、动态波动和面板

- relationships 保存类型、亲和、信任、来历和最近互动；规则互动实时更新边。
- 状态层为 satiety/energy/mood/vigilance（0–100）；成长层为 traits_now/attrs_now。
- 环境规则和双边互动规则均为纯规则，不调用 LLM。
- 实现基线 ± `DYNAMICS_SLOW_BAND`、每日漂移上限、状态钳制；回归参数已纳入配置。事件变化记录在 world_events.delta，每日快照写 attr_snapshots。
- mind 返回公开性格/特性依据、小传、关系和近期记忆。
- panel 强制 deviceId：主人返回四块完整数据；不匹配仅返回公开字段，不含实时状态、当前值变化明细和完整事件流。

### 旧接口平移

已迁移并保持旧客户端请求/响应形状：

- `GET /api/listAnimals`
- `GET/POST /api/state`
- `POST /api/interactAnimal`
- `POST /api/rateAnimal`
- `POST /api/collectFood`
- `POST /api/pickApple`
- `POST /api/addKeeperPoints`
- `POST /api/reviewDrawing`（兼容适配）
- `POST /api/admitAnimal`（兼容适配到新流水线）
- `POST /api/generateFrames`（兼容适配到新生图流程）

旧喂食/安抚入口写 world_events 并唤醒规则结算，不直接改 Redis 动态状态；库存、任务、积分、评分仍按旧行为写 PG。

## 新接口清单

| 接口 | 状态 |
|---|---|
| `POST /api/animals/analyze` | 已实现、实测 |
| `GET /api/animals/{id}/birth` | 已实现、实测 |
| `POST /api/animals/{id}/frames/retry` | 已实现、实测 |
| `GET /api/world/stream` | 已实现、实测 SSE |
| `GET /api/world/graph` | 已实现、实测 |
| `GET /api/animals/{id}/mind` | 已实现、实测 |
| `GET /api/animals/{id}/panel?deviceId=...` | 已实现、主人/访客实测 |
| `POST /api/world/events` | 已实现、实测 |
| `POST /api/admin/settle/environment/{id}` | 验收用手动环境结算，已实测 |
| `POST /api/admin/settle/pair/{id}/{id}` | 验收用手动双边结算，已实测 |

## 实测结果

### 完整入园和动作帧

- 使用仓库图片 `data/images/seed-1-bird-jiji.png` 入园“二期测试鸟”。
- analyze 返回 200，识别为 bird，animals/personas/birth_jobs 创建成功。
- 视觉分析耗时 14.42 秒；usage：prompt 1022、completion 645、total 1667 tokens。
- 第一次四帧生图完成但因 MinIO 通用主机名在共享网络解析到了别的项目 MinIO，写入失败；改用项目专属网络别名 `zoo-minio` 后通过 retry 补齐四帧，birth.frames_status=complete。
- 第二只测试动物“二期测试龟”同样完成分析、四帧和关系判断。
- `/api/listAnimals` 与新接口均出现动物。

### 面板权限

- owner deviceId 返回 `access=owner`，包括 currentState、attributes(base/now)、relationships、recentEvents、trend。
- 陌生 deviceId 返回 `access=public`，不含 currentState、attributes 当前变化、recentEvents、trend。

### 图谱和级联删除

- 两只测试动物入园后 `/api/world/graph` 返回 2 节点、1 条边；关系类型为“玩伴”，包含 affinity/trust/summary。
- 删除两只测试动物后 relationships/personas 等外键级联清理，最终 animals=0、relationships=0。

### 世界循环、事件和 SSE

- world_events 持续出现自主行动事件，Redis 快照正常更新。
- `POST /api/world/events` 喂食返回 queued；SSE 同步收到 `visitor_feed`；随后面板 satiety 变化至 100。
- SSE keepalive 和 Redis pub/sub 转发正常。

### 重启恢复

- 后端重启前后 agent_states 行存在，启动日志显示应用正常完成 startup；性格和关系均由 PG 保留并重建 Agent 池。
- 验证后删除测试动物，因此最终重启时为空 Agent 池，符合空园交付要求。

### 动态波动

- 手动环境结算 bad_weather：world_events.delta 记录 mood/energy/vigilance 状态变化、defense 和 boldness 成长变化。
- 手动双边 play：delta 记录双方 boldness 变化和 affinity +0.07。
- attr_snapshots 有记录；实测当前值仍在基线 ±2，单次/单日漂移受上限约束。

### 最终交付状态

- 五服务均 Up healthy。
- PostgreSQL：animals=0、relationships=0，空园交付。
- MinIO：28 个对象，测试 drawings/frames 已清除。
- `/health` 200；`/api/world/graph` 返回空 nodes/edges。
- 未 git commit、未 git push。

## 消耗

- 入园视觉分析：2 次（第一只明确记录 14.42 秒、1667 tokens；第二只调用成功）。
- 初始关系判断：1 次。
- 生图：首只初次 4 次 + retry 4 次，第二只 4 次；首次图片已经生成但写 MinIO 失败，因此发生额外 4 次重试。
- Agent tick 模型调用在测试期间发生，usage 持久化到 agent_states；测试动物删除后相应记录级联删除，未在报告保留无法可靠复核的汇总值。

## 已知限制和后续事项

- Docker Hub/PyPI 下载速度非常慢，完整 Dockerfile rebuild 未在本次时间窗口内完成；运行容器已通过本地镜像补齐 redis/minio 包并健康运行，requirements/Dockerfile 已正确更新，后续正常构建会固化相同依赖。
- 回归参数已配置，当前循环实现自然状态衰减；成长层“每日无刺激回归”尚未做独立的零点批处理，只在规则框架和参数中预留。
- 大事件关系摘要重述尚未单独实现阈值触发；入园关系摘要已由模型生成，日常数值互动使用规则。
- 管理结算接口是验收辅助接口，尚未加管理鉴权；上线公网前建议限制到内部网络或增加管理认证。

PHASE2 BLOCKED（核心二期功能与实测已完成；仍缺独立每日成长回归批处理和关系大事件摘要重述，且完整镜像 rebuild 因包下载过慢未跑完。）
