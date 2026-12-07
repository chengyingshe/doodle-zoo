"""Shared tile-world model, movement interpolation and A* path finding."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from world_harness.grid import WorldGrid, advance_movement, movement_position

MAP_PATH = Path(__file__).parent.parent / "world_map.json"
HABITAT_SECTOR = {"草原":"grassland", "竹林":"bamboo", "水池":"pond", "雪地":"snow", "林地":"forest", "雨林":"rainforest"}

@lru_cache(maxsize=1)
def world_map() -> dict[str, Any]:
    return json.loads(MAP_PATH.read_text(encoding="utf-8"))

def animal_sector(animal: dict[str, Any] | None) -> str:
    animal = animal or {}
    if animal.get("habitat") == "绿洲":
        return "oasis"
    return HABITAT_SECTOR.get(str(animal.get("habitat", "")), str(animal.get("sector", "")))

_grid = WorldGrid(lambda: world_map(), animal_sector, lambda agent: animal_sector(agent) == "pond",
                  address_aliases={"oasis:rest": "oasis:social", "oasis:activity": "oasis:social"},
                  default_sector="forest", reset_on_migration=("forageTarget",))

safe_destination = _grid.safe_destination
is_walkable = _grid.is_walkable
tiles_of_address = _grid.tiles_of_address
interact_tiles = _grid.interact_tiles
nearest_walkable = _grid.nearest_walkable
find_path = _grid.find_path
_cached_route = _grid._cached_route
random_tile_in_arena = _grid.random_tile_in_arena
start_path = _grid.start_path
spawn_state = _grid.spawn_state
snapshot_needs_migration = _grid.snapshot_needs_migration
migrate_snapshot_state = _grid.migrate_snapshot_state
