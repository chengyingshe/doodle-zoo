"""Event publication without host-specific reactions."""
import json
from copy import deepcopy
from dataclasses import dataclass
from datetime import date
from logging import Logger
from typing import Protocol

from .types import Event


class EventSink(Protocol):
    async def publish(self, event: Event) -> None: ...


def validate_event(event: Event) -> None:
    """Reject invalid envelopes before they can be published or queued."""
    if not isinstance(event, dict) or not isinstance(event.get('type'), str):
        raise ValueError('event type must be a string')
    if 'tick' in event and type(event['tick']) is not int:
        raise ValueError('event tick must be an integer')


class RedisEventBus:
    def __init__(self, redis, channel: str):
        self.redis, self.channel = redis, channel

    async def publish(self, event: Event) -> None:
        validate_event(event)
        await self.redis.publish(self.channel, json.dumps(event, ensure_ascii=False, default=str))


EventBus = RedisEventBus  # Deprecated compatibility name.


class MemoryEventBus:
    def __init__(self):
        self.events: list[Event] = []

    async def publish(self, event: Event) -> None:
        validate_event(event)
        self.events.append(deepcopy(event))


@dataclass(frozen=True)
class PersistBatchConfig:
    query: str
    retention: int
    strict: bool
    log: Logger


@dataclass(frozen=True)
class PublishBatchConfig:
    envelope: str
    log: Logger


async def persist_batch(pool, clock, batch, query=None, retention=None, *, strict=None, log=None,
                        config: PersistBatchConfig | None = None):
    """Persist observations; the SQL writer is independent of the event sink."""
    if config is None:
        config = PersistBatchConfig(query, retention, strict, log)
    if not batch:
        return []
    batch = batch[-config.retention:]
    # The cutoff observes the pre-insert state of the same SQL statement.
    try:
        return await pool.fetch(config.query, batch, date.fromisoformat(clock['day']),
                                clock['hhmm'], config.retention - len(batch))
    except Exception:
        if config.strict:
            raise
        config.log.exception('Failed to persist observation batch')
        return []


async def publish_batch(bus: EventSink, rows, serialize, *, envelope=None, log=None,
                        config: PublishBatchConfig | None = None):
    if config is None:
        config = PublishBatchConfig(envelope, log)
    if not rows:
        return
    try:
        event = {'type': config.envelope, 'events': [serialize(row) for row in rows]}
        validate_event(event)
        await bus.publish(event)
    except Exception:
        config.log.exception('Failed to publish observations; persisted rows can be used for recovery')
