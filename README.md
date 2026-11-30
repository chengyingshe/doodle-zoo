# 涂鸦动物园 · 部署版

公共动物园网站：访客画动物、选种类、命名，AI 园长审核（60 分过关，可特批），通过的动物进入所有人共用的动物园，可手动控制或自主运动。

技术栈：Vite + React + TypeScript 纯静态前端，Vercel Serverless Functions 做后端（`api/`），结构化数据存 Supabase Postgres（项目 doodle-zoo），图片存 Vercel Blob，本地开发时自动回退到 `data/` 目录。

> 只负责代码与构建，**不要**在这里部署、建 Vercel 项目或设环境变量——部署是下一步。

## 本地跑起来

```bash
npm install
npm run dev:api   # 终端 1：本地 API，http://localhost:3001
npm run dev       # 终端 2：前端，http://localhost:5173（/api 代理到 3001）
```

只看构建产物：`npm run build && npm run preview`（preview 不带 API，后端需另起 `dev:api` 或部署后才有）。

本地默认**没有** `BLOB_READ_WRITE_TOKEN`，自动用 `data/zoo.json` + `data/images/` 做存储，全流程可跑通。`data/` 是本地开发数据，不要提交正式数据。

## 环境变量（部署阶段配置，代码里只读环境变量）

| 变量 | 用途 |
|---|---|
| `SUB2API_KEY` | AI 审核（`POST /api/reviewDrawing`）与动作帧生成（`POST /api/generateFrames`，`/images/edits`）调用中转站的 key。中转站 `https://sub2api.chengying-she.top/v1`，审核模型 `gpt-5.6-sol`、生图模型 `gpt-image-2`。**绝不要把 key 写进代码、README 或任何文件。** |
| `BLOB_READ_WRITE_TOKEN` | Vercel Blob 读写 token。只存图片（动物画），结构化数据已迁到 Supabase。没有它时图片回退存 `data/images/`。 |
| `SUPABASE_URL` | Supabase 项目地址，如 `https://<ref>.supabase.co`。 |
| `SUPABASE_SERVICE_ROLE_KEY` | Supabase service_role key（服务端专用，绕过 RLS）。后端经 PostgREST 读写 `meta/animals/custom_species/keeper_board/devices/trees/sources` 7 张表，表结构见 `supabase/schema.sql`。没有这两个变量时自动回退本地 `data/`。 |

## 种子数据（3 只原有动物）

```bash
# 本地回退模式（无 token）：写入 data/zoo.json + data/images/
npm run seed
# 部署后（有 token）：写入 Blob
BLOB_READ_WRITE_TOKEN=... npm run seed
```

脚本：`scripts/seed.mjs`，读取 `seed-animals/seed.json` + 3 张 PNG，上传图片、写入记录（保留原 id、时间、分数、评语、亲密度等）。重复跑会按 id 覆盖，不会重复。注意：鸟“唧唧”记录里的栖息地是林地，按现行分配迁移为**雨林**。API 在数据 JSON 不存在时从空开始，种子没跑网站也能打开。

种子动物：唧唧（鸟，82 分，雨林）、小王八犊子（乌龟，80 分，水池）、大虱子（狮子，78 分，草原）。

## API

基路径 `/api`，`deviceId` 是前端存在 localStorage 里的本设备标识（只用于“每设备每只限一次”等校验）。

| 接口 | 说明 |
|---|---|
| `POST /api/reviewDrawing` | `{ imageData: "data:image/png;base64,...", species }` → `{ score, verdict, comment, suggestion, passed }`。60 分过关。服务端调中转站 chat/completions（vision），60 秒超时、一次自动重试；失败返回真实原因。 |
| `POST /api/admitAnimal` | `{ imageData, species, name, artistName, review, deviceId?, specialApproval? }` → `{ animal }`。图片存 Blob（本地回退存 `data/images/`），动物存入共享数据，栖息地按种类自动分配。 |
| `GET /api/listAnimals?deviceId=...` | `{ animals（最新在前，含 imageUrl、ratingAvg/ratingCount、亲密度、等级、喂食/玩耍次数、satiety、myStars、isMine）, recentArtists, keeperBoard（本周）, popular（≥3 人评过，按平均分排） }` |
| `POST /api/rateAnimal` | `{ animalId, stars(1-5), deviceId, nickname? }` → `{ animal }`。每设备每只限一次（重复 409）、不能给自己打分（403）；同时给动物 +2 亲密度，打分者 +3 饲养员积分。 |
| `POST /api/interactAnimal` | `{ animalId, action: "feed" \| "play" \| "soothe", deviceId?, nickname? }` → `{ animal, apples?, leveledUp }`。喂食扣 1 个服务端苹果库存（不够 409）、恢复饱腹（`lastFedAt` 更新）、+10 亲密度；玩耍 +8；安抚 +6。亲密度满 50 升一级。喂食 +5、安抚 +4 饲养员积分。 |
| `POST /api/addKeeperPoints` | `{ nickname, points }` → `{ nickname, points（本周新总分）, week }` |
| `GET /api/state?deviceId=...` | `{ apples, tasks（今日 3 个：喂 3 只 / 评 2 只 / 好友一起玩，含进度与是否已领）, achievements（已解锁的 9 个成就）, newAchievements, trees（3 棵果树余量）, keeperPoints }` |
| `POST /api/state` | `{ deviceId, claimTask: "feed" \| "rate" \| "play" }` → 完成任务领 +3 苹果。 |
| `POST /api/pickApple` | `{ deviceId, treeId: "forest" \| "grassland" \| "rainforest" }` → `{ apples, treeApples, trees }`。每棵树最多 5 个苹果，采完约每 60 秒长回 1 个。 |
| `POST /api/generateFrames` | `{ animalId, deviceId, poses? }` → `{ frames, generated, failed }`。以动物自己的原画为参照，用 gpt-image-2 `/images/edits` 并行生成动作帧：walk1/walk2（走路两步）、eat（低头吃）、sleep（蜷着睡带 Z），存 Blob `animals/<id>-<pose>.png`，写回动物 `frames` 字段。只接受动物主人的 deviceId（403 否则）；植物 400；已有的帧会跳过，只补缺失的（重试只生成缺的）。单次约 40 秒。 |

饱腹：服务端按 `lastFedAt` 时间戳算，`satiety = 100 - 经过分钟数 / 2`，喂食后重置；低饱腹行为（变慢、走向果树）在前端按状态模拟。

## 三件升级（2026-11-30）

- **装饰图透明底**：广场/栖息地的 9 张装饰物图（售票亭、喷泉、花坛、长椅、蘑菇、木牌、木桥、苹果树、喂食站）原是 RGB 不透明 PNG，贴在场景上像白底矩形。现用本地 rembg `u2netp` 抠图（alpha 拉伸 [30,180]→[0,255]、0.6px 羽化）后传到 Blob 原路径覆盖，前端加 `?v=2` 破缓存。6 张食物来源图（香蕉树、浆果丛、胡萝卜地、鱼塘、花坛原图、坚果树）是完整风景照，故意保持不透明，以圆角卡片形式展示。原图备份在 `public/scenes/backup-opaque-2026-11-30/`。注：gpt-image-2 的 edits 抠图会凭空加光晕、BiRefNet 在本机 6GB 内存上 OOM，都不适用。
- **碰撞检测**：动物是固定 84px 的圆盘、位置却是舞台百分比坐标，所以碰撞必须按屏幕像素算（第一版用 % 距离 4.5，桌面和手机上都还叠在一起）。现每 700ms 的移动 tick 里：移动时先试算落点，落点会撞上别人就改走单轴、都不行就原地不动（`collidesAt`，不会穿身而过）；tick 末再做一次成对分离兜底（`separatePositions`，最小中心距 90px = 一张圆盘 + 小间隙，按舞台实测尺寸换算回百分比）。捕食/逃跑/好友判定也同步改成像素（追 200、逃 170、抓 100、玩 120），抓 100 略大于分离下限 90 所以狮子仍能抓兔子。植物不参与；键盘手动控制也受同样的碰撞限制。
- **AI 动作帧**：入园后前端自动调 `POST /api/generateFrames`（约 40 秒，失败时前端 15 秒轮询、2 分钟内重试一次缺失的帧），新动物入园即进园、帧到后自动换上；老动物用 `scripts/backfill_frames.py` 补（同提示词，直接调 edits + Blob + SQL）。播放规则：移动中 walk1/walk2 每 tick 交替；喂食后 6 秒内显示 eat；夜间且 20 秒没动显示 sleep；其余时间原画。帧存在 Supabase `animals.frames`（jsonb）里，经 `Animal.frames` → `publicAnimal` → 前端 `frameFor()`。

## 玩法实现对照

- 画布：笔刷/颜色/橡皮/撤销；种类 20 种、栖息地 6 个（分配见 `src/data.ts`）。
- 捕食：狮子追兔子/鸟、猫追鸟、老虎追兔子/鹿、狐狸追兔子/鸟；猎物逃跑、受惊后需喂食/安抚。
- 友好配对：同种靠近一起玩；熊猫–兔子、大象–长颈鹿、企鹅–鸟、猴子–鸟、孔雀–鸟、河马–乌龟。
- 任务/成就/积分榜/园长播报/抚摸安抚/园区地图/资料卡/最近画师/30 秒自动刷新，见前端 `src/App.tsx`。
- 场景图：`public/scenes/`，14 张绘本风 AI 生图（园区全景地图 1、栖息地地面 6、装饰 6、园长肖像 1），全部用进场景（地图视图与地图牌、栖息地背景、喷泉/售票亭/苹果树/木牌/木桥/长椅、园长气泡与审核卡）。

## 已知限制

- 存储是 Supabase Postgres 的读-改-写，有理论竞态（两个请求同时写会互相覆盖）。数据量小、并发低，当前够用；流量变大后再改成逐字段 SQL 更新。
- 2026-11-30 结构化数据从 Vercel Blob 迁到 Supabase：之前 DB 是 Blob 里一个 JSON 文档（`db/zoo.json`，后改为版本化 `db/zoo-<时间戳>-<随机>.json`），读经 Blob CDN 缓存（s-maxage=300）最长 5 分钟是旧的；而 `GET /api/state`（首页加载 + 每 30 秒自动刷新）每次都把读到的库原样写回，于是刚入园的动物会被之后几分钟内的一次 state 刷新用旧快照永久覆盖删除——表现为“入园成功提示出现，但动物始终没进园”。先用版本化文件名修复，2026-11-30 晚彻底迁到 Supabase Postgres（强一致读，写完立刻可见），7 张表、3 只种子动物、16 台访客设备与 1 条饲养员榜记录全部迁入，备份在 `data/zoo-backup-2026-11-30.json`；Blob 里的旧版本文件留作备份，未删除。
- 本地回退存储（`data/`）只供开发测试，Vercel 上无持久磁盘，不要依赖它。
- `npm run preview` 只提供静态前端，API 需部署后或本地 `dev:api` 才有。
- 中转站偶尔返回 403/超时，生图与审核调用都带重试；审核失败时前端会显示真实原因。
