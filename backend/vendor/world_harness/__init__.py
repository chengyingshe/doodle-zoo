"""Deterministic runtime engine for agent-driven games.

Hosts inject all policy (map, terrain, phase labels, decision bodies);
the engine owns clock, routing, registry, events, snapshots and
serialized ticks. Zero dependencies, standard library only.
"""

from .clock import WorldClock
from .economy import EconomyEngine, EconomyError, EconomyPlugin, NullEconomy, Recipe, ProductionJob, TradeOrder
from .events import EventBus
from .grid import WorldGrid
from .harness import DomainPack, NPCHarness, Settlement
from .registry import (
    filter_candidates,
    initialize,
    resolve_gaps,
    resolve_pending,
    track_new,
)
from .rng import RngService
from .snapshot import (
    MemorySnapshotStore,
    RedisPostgresSnapshotStore,
    RedisSnapshotStore,
    SnapshotStore,
)
from .tick import TickContext, TickEngine
from .types import Event, GameTime, Snapshot, Tile

__all__ = [
    "WorldClock",
    "EconomyEngine",
    "EconomyError",
    "EconomyPlugin",
    "NullEconomy",
    "Recipe",
    "ProductionJob",
    "TradeOrder",
    "WorldGrid",
    "NPCHarness",
    "Settlement",
    "DomainPack",
    "RngService",
    "TickEngine",
    "TickContext",
    "EventBus",
    "RedisSnapshotStore",
    "MemorySnapshotStore",
    "RedisPostgresSnapshotStore",
    "SnapshotStore",
    "GameTime",
    "Tile",
    "Event",
    "Snapshot",
    "initialize",
    "track_new",
    "resolve_gaps",
    "resolve_pending",
    "filter_candidates",
]
