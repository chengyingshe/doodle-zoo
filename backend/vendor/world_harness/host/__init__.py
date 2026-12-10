"""FastAPI host assembly for world-harness games.

Also carries the pre-1.0 assembly helpers (`start_decisions`,
`schedule_movement`) that existing hosts import from `world_harness.host`;
they lived in the old single-module `host.py`, which this package replaces.
"""
import asyncio

from .app import HostConfig, create_app
from .domain import DomainPackConfig, DomainPackError, load_domain_pack
from .store import InMemorySnapshotStore, RedisSnapshotAdapter, PostgresSnapshotAdapter


def start_decisions(loop):
    return asyncio.create_task(loop())


def schedule_movement(scheduler, advance, *, seconds, job_id):
    return scheduler.add_job(advance, 'interval', seconds=seconds, id=job_id,
                             max_instances=1, coalesce=True)


__all__ = ["HostConfig", "create_app", "DomainPackConfig", "DomainPackError", "load_domain_pack",
           "InMemorySnapshotStore", "RedisSnapshotAdapter", "PostgresSnapshotAdapter",
           "start_decisions", "schedule_movement"]
