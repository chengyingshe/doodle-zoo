"""Shared tile-world model, movement interpolation and A* path finding."""
from __future__ import annotations

from typing import Any

from world_harness.grid import WorldGrid, advance_movement, movement_position

from .domain_pack import HABITAT_SECTOR, GRID_OPTIONS, world_map

def animal_sector(animal: dict[str, Any] | None) -> str:
    animal = animal or {}
    if animal.get("habitat") == "绿洲":
        return "oasis"
    return HABITAT_SECTOR.get(str(animal.get("habitat", "")), str(animal.get("sector", "")))

_grid = WorldGrid(lambda: world_map(), animal_sector, lambda agent: animal_sector(agent) == "pond",
                  **GRID_OPTIONS)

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
