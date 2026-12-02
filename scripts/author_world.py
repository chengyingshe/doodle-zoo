#!/usr/bin/env python3
"""Author the deterministic five-layer Doodle Zoo tile world and validate connectivity."""
from __future__ import annotations

import argparse
import json
import random
from collections import deque
from pathlib import Path

W, H, TILE = 120, 80, 32
SECTORS = {
    "grassland": (2, 2, 36, 34, "grass"),
    "bamboo": (42, 2, 36, 34, "bamboo-floor"),
    "pond": (82, 2, 36, 34, "sand"),
    "snow": (2, 44, 36, 34, "snow"),
    "forest": (42, 44, 36, 34, "forest-floor"),
    "rainforest": (82, 44, 36, 34, "rainforest-floor"),
}
SOURCE_SPECS = {
    "apple-tree": ("forest", "fruit-tree", "fruit-tree", (67, 57), (2, 2), "苹果树"),
    "carrot-patch": ("grassland", "veg-patch", "veg-patch", (28, 23), (1, 1), "胡萝卜地"),
    "bamboo-grove": ("bamboo", "bamboo", "bamboo", (68, 22), (1, 1), "竹林"),
    "berry-bush": ("rainforest", "bush", "bush", (108, 58), (1, 1), "浆果丛"),
    "nut-tree": ("forest", "tree", "tree", (70, 61), (2, 2), "坚果树"),
    "fish-pond": ("pond", "fish", "fish", (89, 18), (1, 1), "鱼塘"),
    "banana-tree": ("rainforest", "banana-tree", "banana-tree", (104, 62), (2, 2), "香蕉树"),
    "grass-meadow": ("grassland", "grass-patch", "grass-patch", (24, 25), (1, 1), "青草地"),
    "leaf-tree": ("forest", "tree", "tree", (65, 63), (2, 2), "大树"),
    "veg-patch": ("grassland", "veg-patch", "veg-patch", (31, 27), (1, 1), "青菜地"),
    "watergrass": ("pond", "reeds", "reeds", (112, 17), (1, 1), "水草丛"),
    "seed-feeder": ("rainforest", "feeder", "feeder", (110, 63), (1, 1), "谷物槽"),
    "bug-log": ("forest", "bug-log", "bug-log", (61, 59), (1, 1), "朽木虫窝"),
    "hunting-ground": ("grassland", "bone", "bone", (27, 29), (1, 1), "猎场"),
    "stream-fish": ("forest", "fish", "fish", (44, 65), (1, 1), "溪鱼"),
    "snow-fish": ("snow", "fish", "fish", (28, 65), (1, 1), "冰湖鱼洞"),
    "feed-meat": ("plaza", "feed-bowl", "feed-bowl", (53, 40), (1, 1), "饲料站·肉块"),
    "feed-bone": ("plaza", "feed-bowl", "feed-bowl", (59, 40), (1, 1), "饲料站·肉骨头"),
    "feed-honey": ("plaza", "beehive", "beehive", (65, 40), (1, 1), "饲料站·蜂蜜"),
}


def matrix(value):
    return [[value for _ in range(W)] for _ in range(H)]


def rect(layer, x, y, w, h, value):
    for yy in range(max(0, y), min(H, y + h)):
        for xx in range(max(0, x), min(W, x + w)):
            layer[yy][xx] = value


def cells(x, y, w, h):
    return [(xx, yy) for yy in range(y, y + h) for xx in range(x, x + w)]


def build_world():
    terrain, collision = matrix("grass"), matrix(0)
    sector, arena, object_layer = matrix(""), matrix(""), matrix("")
    objects = {}

    # Impassable outer tree/fence ring.
    for x in range(W): collision[0][x] = collision[H - 1][x] = 1
    for y in range(H): collision[y][0] = collision[y][W - 1] = 1

    for sid, (x, y, w, h, ground) in SECTORS.items():
        rect(terrain, x, y, w, h, ground); rect(sector, x, y, w, h, sid)
        # Broad, connected arena regions; paths remain arena=path.
        rect(arena, x + 3, y + 3, 10, 8, "rest")
        rect(arena, x + 14, y + 10, 14, 12, "activity")
        rect(arena, x + 21, y + 19, 11, 10, "forage")
        # Fence habitat perimeter, opened at road-facing gates.
        for xx, yy in cells(x, y, w, 1) + cells(x, y + h - 1, w, 1) + cells(x, y, 1, h) + cells(x + w - 1, y, 1, h):
            collision[yy][xx] = 1

    # Central roads and habitat gates.
    rect(terrain, 2, 38, 116, 3, "dirt-path"); rect(arena, 2, 38, 116, 3, "path")
    for x in (38, 39, 40, 41, 78, 79, 80, 81):
        rect(terrain, x, 2, 1, 76, "dirt-path"); rect(arena, x, 2, 1, 76, "path")
    gates = [(36,35),(37,35),(58,35),(59,35),(96,35),(97,35),(36,44),(37,44),(58,44),(59,44),(96,44),(97,44)]
    for x, y in gates:
        collision[y][x] = 0; terrain[y][x] = "dirt-path"; arena[y][x] = "path"
        # Join each gate vertically to the main road.
        ya, yb = sorted((y, 39))
        for yy in range(ya, yb + 1): collision[yy][x] = 0; terrain[yy][x] = "dirt-path"; arena[yy][x] = "path"

    # Plaza overlays the central belt but preserves a road through it.
    rect(terrain, 44, 36, 33, 8, "plaza"); rect(sector, 44, 36, 33, 8, "plaza"); rect(arena, 44, 36, 33, 8, "plaza")
    rect(arena, 44, 38, 33, 3, "path")

    # Water habitat: sand bank, large water body and walkable bridge.
    rect(terrain, 87, 7, 27, 23, "sand")
    rect(terrain, 89, 9, 23, 19, "water")
    # A dry west-bank activity lawn remains reachable to non-aquatic visitors.
    rect(arena, 83, 10, 5, 12, "activity")
    rect(arena, 87, 7, 27, 2, "drink"); rect(arena, 87, 28, 27, 2, "drink")
    rect(arena, 87, 9, 2, 19, "drink"); rect(arena, 112, 9, 2, 19, "drink")
    rect(terrain, 86, 17, 29, 2, "bridge"); rect(arena, 86, 17, 29, 2, "path")

    # Habitat water features and drink banks.
    features = [
        ("grassland", 7, 25, "water"), ("bamboo", 47, 24, "water"),
        ("snow", 24, 63, "ice"), ("forest", 44, 65, "water"),
        ("rainforest", 87, 65, "water"),
    ]
    for sid, x, y, ground in features:
        bank = cells(x - 1, y - 1, 6, 1) + cells(x - 1, y + 3, 6, 1) + cells(x - 1, y, 1, 3) + cells(x + 4, y, 1, 3)
        for xx, yy in bank:
            if 0 <= xx < W and 0 <= yy < H and sector[yy][xx] == sid:
                terrain[yy][xx] = "sand"; arena[yy][xx] = "drink"; collision[yy][xx] = 0
        rect(terrain, x, y, 4, 3, ground)
        if ground == "water": rect(collision, x, y, 4, 3, 1)

    def add_object(oid, typ, sprite, x, y, w=1, h=1, source_id=None, name="", blocking=True):
        occupied = cells(x, y, w, h)
        for xx, yy in occupied:
            object_layer[yy][xx] = oid
            if blocking: collision[yy][xx] = 1
        objects[oid] = {"type": typ, "sprite": sprite, "tiles": [[xx, yy] for xx, yy in occupied],
                        "sourceId": source_id, "name": name, "interactTiles": []}

    # Food sources are stable IDs so inventory and address lookup share identity.
    for source_id, (_sid, typ, sprite, (x, y), (w, h), name) in SOURCE_SPECS.items():
        add_object(source_id, typ, sprite, x, y, w, h, source_id, name)

    add_object("plaza-hut", "hut", "hut", 70, 37, 2, 2, name="园丁小屋")

    # Deterministic sparse decoration, away from arenas, water and gates.
    rng = random.Random(20261202)
    deco_sprite = {"grassland":"rock", "bamboo":"bamboo", "pond":"reeds", "snow":"pine", "forest":"tree", "rainforest":"palm"}
    for sid, (x, y, w, h, _g) in SECTORS.items():
        placed = 0
        while placed < 8:
            xx, yy = rng.randrange(x + 2, x + w - 2), rng.randrange(y + 2, y + h - 2)
            if collision[yy][xx] or object_layer[yy][xx] or arena[yy][xx] in ("rest", "activity", "forage", "drink", "path"):
                continue
            oid = f"decor-{sid}-{placed}"
            sprite = deco_sprite[sid]
            add_object(oid, sprite, sprite, xx, yy, name=sprite)
            placed += 1

    # Fence visual instances only where a habitat boundary remains blocked.
    n = 0
    for sid, (x, y, w, h, _g) in SECTORS.items():
        boundary = cells(x,y,w,1)+cells(x,y+h-1,w,1)+cells(x,y,1,h)+cells(x+w-1,y,1,h)
        for xx, yy in dict.fromkeys(boundary):
            if collision[yy][xx] and not object_layer[yy][xx]:
                add_object(f"fence-{n}", "fence", "fence", xx, yy, name="围栏")
                n += 1

    # Compute interaction tiles after all collision is final.
    for obj in objects.values():
        adjacent = set()
        occupied = {tuple(t) for t in obj["tiles"]}
        for x, y in occupied:
            for nx, ny in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
                if 0 <= nx < W and 0 <= ny < H and (nx,ny) not in occupied and collision[ny][nx] == 0:
                    adjacent.add((nx,ny))
        obj["interactTiles"] = [list(t) for t in sorted(adjacent, key=lambda p:(p[1],p[0]))]

    address = {}
    for y in range(H):
        for x in range(W):
            if sector[y][x] and arena[y][x]:
                address.setdefault(f"{sector[y][x]}:{arena[y][x]}", []).append([x,y])
    for obj in objects.values():
        if not obj.get("interactTiles"): continue
        x, y = obj["tiles"][0]
        sid, aid = sector[y][x] or "plaza", arena[y][x] or "forage"
        address.setdefault(f"{sid}:{aid}:{obj['type']}", []).extend(obj["interactTiles"])

    return {"version": 1, "width": W, "height": H, "tileSize": TILE,
            "layers": {"terrain":terrain, "collision":collision, "sector":sector, "arena":arena, "object":object_layer},
            "objects":objects, "addressTiles":address,
            "sectorRects": {k:[x,y,w,h] for k,(x,y,w,h,_g) in SECTORS.items()}}


def reachable(world, start, aquatic=False):
    terrain, collision = world["layers"]["terrain"], world["layers"]["collision"]
    seen, q = {start}, deque([start])
    while q:
        x,y=q.popleft()
        for p in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
            nx,ny=p
            if not (0<=nx<W and 0<=ny<H) or p in seen or collision[ny][nx]: continue
            if terrain[ny][nx] == "water" and not aquatic: continue
            seen.add(p); q.append(p)
    return seen


def validate(world, verbose=True):
    addresses, objects = world["addressTiles"], world["objects"]
    targets = []
    for sid in SECTORS:
        targets.append((f"{sid} activity", addresses[f"{sid}:activity"]))
        targets.append((f"{sid} drink", addresses[f"{sid}:drink"]))
    targets.append(("central plaza", addresses["plaza:plaza"]))
    targets += [(f"food {oid}", obj["interactTiles"]) for oid,obj in objects.items() if obj.get("sourceId")]
    checks = 0
    for sid in SECTORS:
        starts = addresses[f"{sid}:rest"]
        if not starts: raise AssertionError(f"{sid}: no rest tiles")
        seen = reachable(world, tuple(starts[0]), aquatic=(sid == "pond"))
        for label, tiles in targets:
            if not any(tuple(t) in seen for t in tiles): raise AssertionError(f"{sid} rest cannot reach {label}")
            checks += 1
    pond_seen = reachable(world, tuple(addresses["pond:rest"][0]), aquatic=True)
    water = [(x,y) for y,row in enumerate(world["layers"]["terrain"]) for x,v in enumerate(row) if v=="water" and world["layers"]["collision"][y][x]==0]
    if not water or not any(t in pond_seen for t in water): raise AssertionError("pond rest cannot reach water surface")
    if verbose: print(f"CONNECTIVITY OK: 6 rest origins, {len(targets)} targets each, {checks} routes reachable; pond water reachable ({len(water)} water tiles).")


def main():
    parser=argparse.ArgumentParser(); parser.add_argument("--output", default="backend/app/world_map.json"); parser.add_argument("--validate-only", action="store_true")
    args=parser.parse_args(); world=build_world(); validate(world)
    if not args.validate_only:
        out=Path(args.output); out.parent.mkdir(parents=True,exist_ok=True); out.write_text(json.dumps(world,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
        print(f"WROTE {out}: {W}x{H}, 5 layers, {len(world['objects'])} objects, {len(world['addressTiles'])} addresses")

if __name__ == "__main__": main()
