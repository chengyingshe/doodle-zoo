"""Serialized ticks; the host provides the body of the decision tick."""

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


class TickEngine:
    def __init__(self, redis, lock_key: str):
        self.redis, self.lock_key = redis, lock_key

    async def run(self, interval, tick_locked):
        lock = self.redis.lock(self.lock_key, timeout=max(20, interval * 2), blocking_timeout=20)
        async with lock:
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
