"""Shared tile-world model, movement interpolation and A* path finding."""
from __future__ import annotations

import heapq
import json
import math
import random
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

MAP_PATH = Path(__file__).with_name("world_map.json")
HABITAT_SECTOR = {"草原":"grassland", "竹林":"bamboo", "水池":"pond", "雪地":"snow", "林地":"forest", "雨林":"rainforest"}

@lru_cache(maxsize=1)
def world_map() -> dict[str, Any]:
    return json.loads(MAP_PATH.read_text(encoding="utf-8"))

def animal_sector(animal: dict[str, Any] | None) -> str:
    animal = animal or {}
    if animal.get("habitat") == "绿洲":
        return "oasis"
    return HABITAT_SECTOR.get(str(animal.get("habitat", "")), str(animal.get("sector", "")))

def safe_destination(tile: Iterable[float]) -> bool:
    x, y = tile
    world = world_map()
    return 2 <= x < world["width"] - 2 and 2 <= y < world["height"] - 2


def is_walkable(x: int, y: int, animal: dict[str, Any] | None = None) -> bool:
    world = world_map()
    if not (0 <= x < world["width"] and 0 <= y < world["height"]): return False
    if world["layers"]["collision"][y][x]: return False
    return world["layers"]["terrain"][y][x] != "water" or animal_sector(animal) == "pond"

def tiles_of_address(address: str) -> list[list[int]]:
    address = {"oasis:rest":"oasis:social", "oasis:activity":"oasis:social"}.get(address, address)
    return world_map()["addressTiles"].get(address, [])

def interact_tiles(object_id: str) -> list[list[int]]:
    return world_map()["objects"].get(object_id, {}).get("interactTiles", [])

def nearest_walkable(tile: Iterable[float], animal: dict[str, Any] | None = None) -> tuple[int,int] | None:
    x,y=(int(round(float(v))) for v in tile)
    if is_walkable(x,y,animal): return x,y
    for radius in range(1, 121):
        for dx in range(-radius, radius+1):
            for p in ((x+dx,y-radius),(x+dx,y+radius)):
                if is_walkable(*p,animal): return p
        for dy in range(-radius+1,radius):
            for p in ((x-radius,y+dy),(x+radius,y+dy)):
                if is_walkable(*p,animal): return p
    return None

_route_map = None

def find_path(start: Iterable[float], goal_tiles: Iterable[Iterable[int]], animal: dict[str, Any] | None = None) -> list[list[int]]:
    """Return four-direction A* route excluding start and including reached goal."""
    origin = nearest_walkable(start, animal)
    goals = {tuple(map(int,g)) for g in goal_tiles if len(g) >= 2}
    goals = {g for g in goals if safe_destination(g) and is_walkable(*g,animal)}
    if origin is None or not goals: return []
    if origin in goals: return []
    global _route_map
    world = world_map()
    if world is not _route_map:
        _cached_route.cache_clear()
        _route_map = world
    route = _cached_route(origin, frozenset(goals), animal_sector(animal) == "pond")
    return [list(tile) for tile in route]


@lru_cache(maxsize=4096)
def _cached_route(origin, goals, water_allowed):
    # Goal iteration only feeds min(Manhattan distance); heap ties are
    # still resolved by the original (f, cost, (x, y)) tuple.
    goal_list = tuple(goals)
    if len(goal_list) == 1:
        gx, gy = goal_list[0]
        def h(p): return abs(p[0]-gx)+abs(p[1]-gy)
    else:
        def h(p): return min(abs(p[0]-g[0])+abs(p[1]-g[1]) for g in goal_list)
    world = world_map()
    width, height = world['width'], world['height']
    collision, terrain = world['layers']['collision'], world['layers']['terrain']
    queue=[(h(origin),0,origin)]; came={}; costs={origin:0}; reached=None
    while queue:
        _f,cost,current=heapq.heappop(queue)
        if cost != costs.get(current): continue
        if current in goals: reached=current; break
        x,y=current
        for nxt in ((x-1,y),(x+1,y),(x,y-1),(x,y+1)):
            nx, ny = nxt
            if not (0 <= nx < width and 0 <= ny < height): continue
            if collision[ny][nx] or (not water_allowed and terrain[ny][nx] == 'water'): continue
            nc=cost+1
            if nc < costs.get(nxt,10**9):
                costs[nxt]=nc; came[nxt]=current; heapq.heappush(queue,(nc+h(nxt),nc,nxt))
    if reached is None: return ()
    result=[]
    while reached != origin: result.append(reached); reached=came[reached]
    result.reverse(); return tuple(result)

def random_tile_in_arena(sector: str, arena: str, animal: dict[str, Any] | None = None, rng: random.Random | None = None) -> list[int] | None:
    choices=[t for t in tiles_of_address(f"{sector}:{arena}") if safe_destination(t) and is_walkable(t[0],t[1],animal)]
    return list((rng or random).choice(choices)) if choices else None

def movement_position(tile: Iterable[float], path: list[list[int]], started_at_ms: float, speed: float, now_ms: float | None = None) -> tuple[list[float], int]:
    """Interpolate a route. Returns floating position and number of consumed waypoints."""
    start=[float(v) for v in tile]; now_ms=now_ms if now_ms is not None else time.time()*1000
    remaining=max(0.0,(now_ms-float(started_at_ms))/1000*max(.01,float(speed)))
    current=start; consumed=0
    for waypoint in path:
        target=[float(waypoint[0]),float(waypoint[1])]
        distance=math.dist(current,target)
        if distance <= remaining+1e-9:
            remaining-=distance; current=target; consumed+=1
        else:
            ratio=remaining/distance if distance else 1
            current=[current[0]+(target[0]-current[0])*ratio,current[1]+(target[1]-current[1])*ratio]
            break
    return [round(current[0],4),round(current[1],4)],consumed

def advance_movement(state: dict[str, Any], now_ms: float | None = None) -> bool:
    """Advance persisted path anchor; return True once destination is reached."""
    path=state.get("path") or []
    if not path:
        state["pos"]=[float(v) for v in state.get("tile",[0,0])]; return True
    now_ms=now_ms if now_ms is not None else time.time()*1000
    pos,consumed=movement_position(state.get("tile",[0,0]),path,state.get("pathStartedAt",now_ms),state.get("speed",2.5),now_ms)
    state["pos"]=pos
    if consumed:
        state["tile"]=list(path[consumed-1]); state["path"]=path[consumed:]; state["pathStartedAt"]=now_ms
    return not state.get("path")

def start_path(state: dict[str, Any], goals: Iterable[Iterable[int]], animal: dict[str, Any], now_ms: float | None = None) -> list[list[int]]:
    advance_movement(state,now_ms)
    start=state.get("pos") or state.get("tile") or [0,0]
    anchor=nearest_walkable(start,animal)
    route=find_path(anchor or start,goals,animal)
    state["tile"]=list(anchor or start); state["pos"]=[float(v) for v in state["tile"]]; state["path"]=route
    state["pathStartedAt"]=now_ms if now_ms is not None else time.time()*1000; state.setdefault("speed",2.5)
    if route: state["facing"]="right" if route[0][0]>=state["tile"][0] else "left"
    return route

def spawn_state(animal: dict[str, Any], rng: random.Random | None = None) -> dict[str, Any]:
    sector=animal_sector(animal) or "forest"
    tile=random_tile_in_arena(sector,"rest",animal,rng) or list(nearest_walkable([2,2], animal) or [2,2])
    return {"worldVersion": world_map()["version"], "tile":tile,"path":[],"pathStartedAt":int(time.time()*1000),"speed":2.5,"facing":"right","pos":[float(tile[0]),float(tile[1])]}


def snapshot_needs_migration(state: dict[str, Any], animal: dict[str, Any]) -> bool:
    """A map-version change respawns movement only; animal needs remain intact."""
    if state.get("worldVersion") != world_map()["version"]:
        return True
    tile = state.get("tile") or state.get("pos") or [-1, -1]
    try:
        return not (0 <= float(tile[0]) < world_map()["width"] and 0 <= float(tile[1]) < world_map()["height"])
    except (TypeError, ValueError, IndexError):
        return True


def migrate_snapshot_state(state: dict[str, Any], animal: dict[str, Any], rng: random.Random | None = None) -> bool:
    if not snapshot_needs_migration(state, animal):
        return False
    preserved = state.get("state")
    movement = spawn_state(animal, rng)
    state.update(movement)
    if preserved is not None:
        state["state"] = preserved
    state["phase"] = "acting"
    state.pop("forageTarget", None)
    return True
