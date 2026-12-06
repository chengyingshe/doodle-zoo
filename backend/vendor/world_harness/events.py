"""Event publication without host-specific reactions."""
import json
from datetime import date
from typing import Any


class EventBus:
    def __init__(self, redis, channel: str):
        self.redis, self.channel = redis, channel

    async def publish(self, event: dict[str, Any]):
        await self.redis.publish(self.channel, json.dumps(event, ensure_ascii=False, default=str))


async def persist_batch(pool, clock, batch, query, retention, *, strict, log):
    if not batch:
        return []
    batch = batch[-retention:]
    # The cutoff observes the pre-insert state of the same SQL statement.
    try:
        return await pool.fetch(query, batch, date.fromisoformat(clock['day']),
                                clock['hhmm'], retention - len(batch))
    except Exception:
        if strict:
            raise
        log.exception('Failed to persist interaction observation batch')
        return []


async def publish_batch(bus, rows, serialize, *, envelope, log):
    if not rows:
        return
    try:
        await bus.publish({'type': envelope, 'events': [serialize(row) for row in rows]})
    except Exception:
        log.exception('Failed to publish interaction observations; REST can recover them')
