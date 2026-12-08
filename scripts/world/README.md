# 世界区域包

`regions/*.json` 是世界编排的唯一场景数据源。`scripts/author_world.py` 先生成 240×160 的草地变体底图和主路网，再按文件名顺序拼装区域，自动生成岸线、栖息地围栏、装饰、交互格、地址索引和校验报告。

## 格式

```json
{
  "id": "example",
  "name": "示例区域",
  "rect": [6, 6, 20, 20],
  "kind": "scenic",
  "terrain": [{"op":"fill", "rect":[0,0,20,20], "type":"grass"}],
  "objects": [{"type":"bench", "x":8, "y":8, "blocking":false}],
  "arenas": [{"id":"social", "kind":"social", "rect":[3,3,10,8]}],
  "gates": [{"x":19,"y":10}],
  "decor": [{"type":"flower-bush", "density":0.01, "on":["grass"]}],
  "fence": false
}
```

- 坐标均相对 `rect` 左上角；`rect` 为 `[x,y,w,h]`。
- `kind`：`habitat | scenic | town`。
- `terrain`：
  - `fill`：`rect` 矩形填充。
  - `ellipse`：`center:[x,y]`、`radius:[rx,ry]`。
  - `ring`：椭圆环，额外支持 `inner`（默认 0.72）。
  - `path`：`points:[[x,y],...]` 折线及 `width`。
  - `scatter_mix`：在 `rect` 内用稳定哈希混铺；`base` 是底图，`mix` 是素材到比例的映射。
- `objects`：`type,x,y,w?,h?,sourceId?,name?,blocking?`。有 `sourceId` 的对象会生成食物源交互格。
- `arenas`：`kind` 为 `rest|forage|drink|activity|social`，形状使用 `rect` 或 `ellipse:[cx,cy,rx,ry]`。
- `gates`：围栏门洞和路网连通目标。
- `decor`：非碰撞装饰层，绘制于地形之上、动物之下。
- `fence`：仅栖息地区域应启用；门洞由 `gates` 自动切出。

## 新增区域上线

1. 在 `scripts/world/regions/` 新建 JSON（若扩展网格，同时调整相邻区域矩形和道路布局）。
2. 将引用的 PNG 放入 `public/tiles/ground/` 或 `public/tiles/objects/`。
3. 运行 `python3 scripts/author_world.py`；编排会检查每个栖息地 rest 到所有 activity/social、21 个食物源、所有 gate、水池水面，以及每项素材引用。
4. 运行 `cd backend && python3 -m pytest tests/test_world.py -s` 和 `npm run build`。
5. 提交并部署；正式发版由验收方打 tag。

编排失败时不会写出地图。区域 ID、食物 `sourceId` 一经上线应保持稳定，以保护地址索引和库存记录。

## 流式地图与图集

- `author_world.py` 同时导出 `frontend/public/world-v3/manifest.json` 和 24 个 40×40 分块。manifest 内含 4×4 主导地形缩略色板、区域、类型表、灯和食物源索引；分块保留完整图层与跨边界物体。
- `python3 scripts/world/build_atlas_v3.py`（Pillow 11.3.0）生成 `frontend/public/atlases-v3/` 的两张 WebP（quality 85）、PNG 回退与源矩形索引。Docker 构建也执行此步骤并校验已发布字节，不下载第三方素材。
- 两个目录使用一年 immutable 缓存。生成器拒绝覆盖内容不同的文件；后续地图或素材更改必须升级目录版本、manifest 图集 URL 和前端入口 URL，并同步 nginx/Vite 对应路径。不要删除旧版本来绕过校验。
- 前端首访仅请求 manifest、共享动物快照、视口块、图集；随后周边一圈，剩余块在空闲时单并发加载。平移会取消非可见请求并优先请求目标块。离屏 canvas 最多 12 块，缩放跨档按需重绘。
- `window.__zooStreaming` 提供 loadedIds、visibleIds、requests（priority）、cacheSize 和 marks，供验收定位；`zoo:palette`、`zoo:viewport-textured` 为绘制后的帧标记，`zoo:all-chunks` 表示数据全部到达，而非全世界已预渲染。

验收命令：

```bash
python3 scripts/test-loading-data.py
python3 scripts/test-loading-transport.py
docker compose exec -T backend python - < scripts/test-loading-api.py
node scripts/test-loading.mjs /home/ubuntu/zoo-loading
```

浏览器测试需本机 `playwright-core` 和 Chromium（可用 `CHROME` 指定路径）；通过临时回环代理连接真实容器，清缓存测冷加载、保留缓存测热加载，并覆盖平移、PNG 回退、错误重试、采集、动物面板和小地图。API 测试使用独立测试设备库存，并执行一次真实采集/投喂。

手动不打 tag 部署：`bash scripts/deploy-loading.sh`，使用 `/tmp/maxime-deploy.lock` 全机部署锁、逐服务构建及 `compose up --wait`。
