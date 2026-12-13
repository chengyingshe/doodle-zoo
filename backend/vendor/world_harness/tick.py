"""Serialized ticks; the host provides the body of the decision tick."""

import asyncio
from typing import AsyncContextManager, Protocol
from dataclasses import dataclass, field
from collections.abc import Awaitable, Callable
from .rng import RngService
from .types import Event, Snapshot


@dataclass
class TickContext:
    snapshot: Snapshot = field(default_factory=dict)
    clock: dict = field(default_factory=dict)
    events: list[Event] = field(default_factory=list)
    rng: RngService | None = None
    data: dict = field(default_factory=dict)


class Lock(Protocol):
    def acquire(self, interval: float) -> AsyncContextManager: ...


class RedisLock:
    def __init__(self, redis, lock_key: str):
        self.redis, self.lock_key = redis, lock_key

    def acquire(self, interval):
        return self.redis.lock(self.lock_key, timeout=max(20, interval * 2), blocking_timeout=20)


class AsyncioLock:
    """Serialize ticks in one event loop; not a distributed lock."""
    def __init__(self):
        self._lock = asyncio.Lock()

    def acquire(self, interval):
        return self._lock


class TickEngine:
    def __init__(self, redis=None, lock_key: str | None = None, *, lock: Lock | None = None):
        if lock is not None:
            if redis is not None or lock_key is not None:
                raise TypeError('pass a Lock or (redis, lock_key)')
            self.lock = lock
        elif hasattr(redis, 'lock'):
            if lock_key is None:
                raise TypeError('lock_key is required with Redis')
            self.redis, self.lock_key = redis, lock_key  # legacy attributes
            self.lock = RedisLock(redis, lock_key)
        elif redis is not None and lock_key is None:
            self.lock = redis
        else:
            raise TypeError('pass a Lock or (redis, lock_key)')

    async def run(self, interval, tick_locked):
        async with self.lock.acquire(interval):
            await tick_locked()

    @staticmethod
    async def pipeline(ctx: TickContext, handlers: tuple[Callable[[TickContext], Awaitable[None]], ...]) -> None:
        for handler in handlers:
            await handler(ctx)


async def serialized_update(pool, key, update):
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute('SELECT pg_advisory_xact_lock($1::bigint)', key)
        return await update(conn)



def window_status(day, minute, window_day, start, end):
    if window_day < day or (window_day == day and minute >= end):
        return 'ended'
    if window_day != day or minute < start:
        return 'pending'
    return 'open'
