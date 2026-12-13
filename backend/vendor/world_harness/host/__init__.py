"""FastAPI host assembly for world-harness games.

Also carries the pre-1.0 assembly helpers (`start_decisions`,
`schedule_movement`) that existing hosts import from `world_harness.host`;
they lived in the old single-module `host.py`, which this package replaces.
"""
from world_harness.examples.host_assembly import start_decisions, schedule_movement

from .app import HostConfig, create_app
from .domain import DomainPackConfig, DomainPackError, load_domain_pack
from .store import InMemorySnapshotStore, RedisSnapshotAdapter, PostgresSnapshotAdapter


__all__ = ["HostConfig", "create_app", "DomainPackConfig", "DomainPackError", "load_domain_pack",
           "InMemorySnapshotStore", "RedisSnapshotAdapter", "PostgresSnapshotAdapter",
           "start_decisions", "schedule_movement"]
