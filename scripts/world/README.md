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
4. 运行 `python3 -m pytest backend/test_world.py -s` 和 `npm run build`。
5. 提交并部署；正式发版由验收方打 tag。

编排失败时不会写出地图。区域 ID、食物 `sourceId` 一经上线应保持稳定，以保护地址索引和库存记录。
