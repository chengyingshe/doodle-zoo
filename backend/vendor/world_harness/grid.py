"""Grid routing and arrival mechanics independent of host policies."""
from __future__ import annotations

import heapq
import logging
import math
import random
import time
from functools import lru_cache
from typing import Any, Iterable


PATH = 'path'
TILE = 'tile'
POSITION = 'pos'
PATH_STARTED_AT = 'pathStartedAt'
SPEED = 'speed'
FACING = 'facing'

_LOG = logging.getLogger(__name__)
_FALLBACK_RNG = random.Random(0)


def _movement_defaults(tile=None, started_at=0):
    tile = [0, 0] if tile is None else tile
    return {TILE: tile, PATH: [], PATH_STARTED_AT: started_at, SPEED: 2.5,
            FACING: 'right', POSITION: [float(v) for v in tile]}


_DEFAULT_MOVEMENT = _movement_defaults()


def arrived_routes(snapshot, agents, moving_ids, advance_movement):
    for agent_id in moving_ids:
        own, agent = snapshot.get(str(agent_id)), agents.get(agent_id)
        if not own or not agent or not advance_movement(own):
            continue
        yield agent_id, own, agent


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
    path=state.get(PATH) or []
    if not path:
        state[POSITION]=[float(v) for v in state.get(TILE, _DEFAULT_MOVEMENT[TILE])]; return True
    now_ms=now_ms if now_ms is not None else time.time()*1000
    pos,consumed=movement_position(state.get(TILE, _DEFAULT_MOVEMENT[TILE]),path,state.get(PATH_STARTED_AT,now_ms),state.get(SPEED, _DEFAULT_MOVEMENT[SPEED]),now_ms)
    state[POSITION]=pos
    if consumed:
        state[TILE]=list(path[consumed-1]); state[PATH]=path[consumed:]; state[PATH_STARTED_AT]=now_ms
    return not state.get(PATH)

class WorldGrid:
    advance_movement = staticmethod(advance_movement)

    def __init__(self, world_map, sector_of, water_allowed, *, address_aliases,
                 default_sector, reset_on_migration=()):
        self.world_map = world_map
        self.sector_of = sector_of
        self.water_allowed = water_allowed
        self.address_aliases = address_aliases
        self.default_sector = default_sector
        self.reset_on_migration = reset_on_migration
        self._route_map = None
        self._cached_route = lru_cache(maxsize=4096)(self._cached_route)
        self._components = lru_cache(maxsize=2)(self._components)
        self._neighbors = lru_cache(maxsize=2)(self._neighbors)

    def safe_destination(self, tile: Iterable[float]) -> bool:
        x, y = tile
        return self._safe_destination(x, y, self.world_map())

    @staticmethod
    def _safe_destination(x, y, world):
        return 2 <= x < world["width"] - 2 and 2 <= y < world["height"] - 2


    def is_walkable(self, x: int, y: int, agent: dict[str, Any] | None = None) -> bool:
        return self._is_walkable(x, y, agent, self.world_map())

    def _is_walkable(self, x, y, agent, world):
        if not (0 <= x < world["width"] and 0 <= y < world["height"]): return False
        if world["layers"]["collision"][y][x]: return False
        return world["layers"]["terrain"][y][x] != "water" or self.water_allowed(agent)

    def tiles_of_address(self, address: str) -> list[list[int]]:
        address = self.address_aliases.get(address, address)
        return self.world_map()["addressTiles"].get(address, [])

    def interact_tiles(self, object_id: str) -> list[list[int]]:
        return self.world_map()["objects"].get(object_id, {}).get("interactTiles", [])

    def nearest_walkable(self, tile: Iterable[float], agent: dict[str, Any] | None = None, max_radius: int = 121) -> tuple[int,int] | None:
        """Search rings strictly inside max_radius (default: through radius 120)."""
        return self._nearest_walkable(tile, agent, self.world_map(), max_radius)

    def _nearest_walkable(self, tile, agent, world, max_radius=121):
        x,y=(int(round(float(v))) for v in tile)
        if self._is_walkable(x,y,agent,world): return x,y
        for radius in range(1, max_radius):
            for dx in range(-radius, radius+1):
                for p in ((x+dx,y-radius),(x+dx,y+radius)):
                    if self._is_walkable(*p,agent,world): return p
            for dy in range(-radius+1,radius):
                for p in ((x-radius,y+dy),(x+radius,y+dy)):
                    if self._is_walkable(*p,agent,world): return p
        return None

    def find_path(self, start: Iterable[float], goal_tiles: Iterable[Iterable[int]], agent: dict[str, Any] | None = None) -> list[list[int]]:
        """Return four-direction A* route excluding start and including reached goal."""
        world = self.world_map()
        origin = self._nearest_walkable(start, agent, world)
        goals = {tuple(map(int,g)) for g in goal_tiles if len(g) >= 2}
        goals = {g for g in goals if self._safe_destination(*g, world) and self._is_walkable(*g, agent, world)}
        if origin is None or not goals: return []
        if origin in goals: return []
        if world is not self._route_map:
            self._cached_route.cache_clear()
            self._components.cache_clear()
            self._neighbors.cache_clear()
            self._route_map = world
        route = self._cached_route(origin, frozenset(goals), self.water_allowed(agent))
        return [list(tile) for tile in route]


    def _components(self, water_allowed):
        """Label four-direction walkable components for one terrain policy."""
        world = self._route_map
        width, height = world['width'], world['height']
        collision, terrain = world['layers']['collision'], world['layers']['terrain']
        labels = [0] * (width * height)
        walkable = [not collision[y][x] and (water_allowed or terrain[y][x] != 'water')
                    for y in range(height) for x in range(width)]
        component = 0
        for start, allowed in enumerate(walkable):
            if not allowed or labels[start]:
                continue
            component += 1
            labels[start] = component
            pending = [start]
            while pending:
                i = pending.pop()
                x, y = i % width, i // width
                for j in (i - 1 if x else i, i + 1 if x + 1 < width else i,
                          i - width if y else i, i + width if y + 1 < height else i):
                    if walkable[j] and not labels[j]:
                        labels[j] = component
                        pending.append(j)
        return labels

    def _neighbors(self, water_allowed):
        world = self._route_map
        width, height = world['width'], world['height']
        collision, terrain = world['layers']['collision'], world['layers']['terrain']
        allowed = bytes(not collision[y][x] and (water_allowed or terrain[y][x] != 'water')
                        for x in range(width) for y in range(height))
        result = []
        for i in range(len(allowed)):
            x, y = divmod(i, height)
            neighbors = []
            if x and allowed[i - height]: neighbors.append(i - height)
            if x + 1 < width and allowed[i + height]: neighbors.append(i + height)
            if y and allowed[i - 1]: neighbors.append(i - 1)
            if y + 1 < height and allowed[i + 1]: neighbors.append(i + 1)
            result.append(tuple(neighbors))
        return tuple(result)

    def _indexed_route(self, origin, goals, water_allowed, height):
        # x-major ids have exactly the same ordering as (x, y) tuples.
        start = origin[0] * height + origin[1]
        goal_ids = {x * height + y for x, y in goals}
        neighbors = self._neighbors(water_allowed)
        if len(goals) == 1:
            (gx, gy), = goals
            def h(i):
                x, y = divmod(i, height)
                return abs(x - gx) + abs(y - gy)
        elif len(goals) <= 4:
            goal_list = tuple(goals)
            def h(i):
                x, y = divmod(i, height)
                best = 10**9
                for gx, gy in goal_list:
                    d = abs(x - gx) + abs(y - gy)
                    if d < best:
                        best = d
                return best
        else:
            # Compute the same minimum Manhattan distance one column at a
            # time. Seed each goal row with its closest horizontal distance,
            # then propagate the minimum vertically in both directions.
            columns = {}
            def h(i):
                x, y = divmod(i, height)
                distances = columns.get(x)
                if distances is None:
                    distances = [10**9] * height
                    for gx, gy in goals:
                        dx = abs(x - gx)
                        if dx < distances[gy]:
                            distances[gy] = dx
                    for row in range(1, height):
                        above = distances[row - 1] + 1
                        if above < distances[row]:
                            distances[row] = above
                    for row in range(height - 2, -1, -1):
                        below = distances[row + 1] + 1
                        if below < distances[row]:
                            distances[row] = below
                    columns[x] = distances
                return distances[y]
        # Indexed routes are bounded to 65,536 cells by the caller. Dense
        # scratch avoids hashing for every edge; a simple route cannot reach
        # the sentinel cost (at most len(neighbors) - 1 steps).
        costs = [len(neighbors)] * len(neighbors)
        costs[start] = 0
        previous = [0] * len(neighbors)
        queue = [(h(start), 0, start)]
        while queue:
            _, cost, current = heapq.heappop(queue)
            if cost != costs[current]:
                continue
            if current in goal_ids:
                path = []
                while current != start:
                    path.append(divmod(current, height))
                    current = previous[current]
                return tuple(reversed(path))
            nc = cost + 1
            for nxt in neighbors[current]:
                if nc < costs[nxt]:
                    costs[nxt] = nc
                    previous[nxt] = current
                    heapq.heappush(queue, (nc + h(nxt), nc, nxt))
        return ()

    def _cached_route(self, origin, goals, water_allowed):
        # Goal iteration only feeds min(Manhattan distance); heap ties are
        # still resolved by the original (f, cost, (x, y)) tuple.
        world = self._route_map
        width, height = world['width'], world['height']
        if 0 < width * height <= 65536:
            labels = self._components(water_allowed)
            component = labels[origin[1] * width + origin[0]]
            if component and not any(labels[y * width + x] == component for x, y in goals):
                return ()
            return self._indexed_route(origin, goals, water_allowed, height)
        goal_list = tuple(goals)
        if len(goal_list) == 1:
            gx, gy = goal_list[0]
            def h(p): return abs(p[0]-gx)+abs(p[1]-gy)
        else:
            def h(p): return min(abs(p[0]-g[0])+abs(p[1]-g[1]) for g in goal_list)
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

    def random_tile_in_arena(self, sector: str, arena: str, agent: dict[str, Any] | None = None, rng: random.Random | None = None) -> list[int] | None:
        world = self.world_map()
        address = f"{sector}:{arena}"
        tiles = world['addressTiles'].get(self.address_aliases.get(address, address), [])
        choices = [t for t in tiles if self._safe_destination(*t, world)
                   and self._is_walkable(t[0], t[1], agent, world)]
        if rng is None:
            _LOG.warning('No RNG supplied for arena tile selection; using the shared seeded fallback')
            rng = _FALLBACK_RNG
        return list(rng.choice(choices)) if choices else None

    def start_path(self, state: dict[str, Any], goals: Iterable[Iterable[int]], agent: dict[str, Any], now_ms: float | None = None) -> list[list[int]]:
        advance_movement(state,now_ms)
        start=state.get(POSITION) or state.get(TILE) or _DEFAULT_MOVEMENT[TILE]
        anchor=self.nearest_walkable(start,agent)
        route=self.find_path(anchor or start,goals,agent)
        state[TILE]=list(anchor or start); state[POSITION]=[float(v) for v in state[TILE]]; state[PATH]=route
        state[PATH_STARTED_AT]=now_ms if now_ms is not None else time.time()*1000; state.setdefault(SPEED, _DEFAULT_MOVEMENT[SPEED])
        if route: state[FACING]="right" if route[0][0]>=state[TILE][0] else "left"
        return route

    def spawn_state(self, agent: dict[str, Any], rng: random.Random | None = None) -> dict[str, Any]:
        sector=self.sector_of(agent) or self.default_sector
        tile=self.random_tile_in_arena(sector,"rest",agent,rng) or list(self.nearest_walkable([2,2], agent) or [2,2])
        return {'worldVersion': self.world_map()['version'],
                **_movement_defaults(tile, int(time.time() * 1000))}


    def snapshot_needs_migration(self, state: dict[str, Any], agent: dict[str, Any]) -> bool:
        """A map-version change respawns movement only; agent state remains intact."""
        if state.get("worldVersion") != self.world_map()["version"]:
            return True
        tile = state.get(TILE) or state.get(POSITION) or [-1, -1]
        try:
            return not (0 <= float(tile[0]) < self.world_map()["width"] and 0 <= float(tile[1]) < self.world_map()["height"])
        except (TypeError, ValueError, IndexError):
            return True


    def migrate_snapshot_state(self, state: dict[str, Any], agent: dict[str, Any], rng: random.Random | None = None) -> bool:
        if not self.snapshot_needs_migration(state, agent):
            return False
        preserved = state.get("state")
        movement = self.spawn_state(agent, rng)
        state.update(movement)
        if preserved is not None:
            state["state"] = preserved
        state["phase"] = "acting"
        for field in self.reset_on_migration:
            state.pop(field, None)
        return True
