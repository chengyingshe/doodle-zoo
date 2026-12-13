"""Snapshot storage independent of the contents of individual records."""
import json
from typing import Any, Protocol
from .types import Snapshot


def filter_tombstones(snapshot: Snapshot, tombstones) -> Snapshot:
    """Mirror the atomic Redis filter for JSON object keys, without mutating inputs."""
    deleted = {str(key) for key in tombstones}
    return {str(key): value for key, value in snapshot.items() if str(key) not in deleted}


class RedisSnapshotStore:
    def __init__(self, redis, key: str, tombstones: str):
        self.redis, self.key, self.tombstones = redis, key, tombstones

    async def get(self, *, default=None) -> Snapshot:
        result = await self._get_cached()
        if result is None:
            return {} if default is None else default
        return result

    async def _get_cached(self) -> Snapshot | None:
        raw = await self.redis.get(self.key)
        if not raw:
            return None
        try:
            return json.loads(raw)
        except (ValueError, TypeError):
            return None

    async def invalidate(self) -> None:
        await self.redis.delete(self.key)

    async def save(self, snapshot: dict[str, Any]):
        # Atomic with lifecycle tombstones: an in-flight tick cannot resurrect
        # a deleted agent by saving an older copy of the snapshot.
        await self.redis.eval("""
          local snap = cjson.decode(ARGV[1])
          for _, aid in ipairs(redis.call('SMEMBERS', KEYS[2])) do
            snap[aid] = nil
          end
          redis.call('SET', KEYS[1], cjson.encode(snap))
          return 1
        """, 2, self.key, self.tombstones, json.dumps(snapshot, ensure_ascii=False))


async def sync_state(pool, redis, key, expected, persist, publish, event_type, event_key):
    async with pool.acquire() as conn, conn.transaction():
        changed = await persist(conn)
    await redis.set(key, json.dumps(expected, ensure_ascii=False))
    if changed:
        await publish({'type': event_type, event_key: expected})
    return expected


async def read_state(redis, key, read_persisted):
    raw = await redis.get(key)
    if raw:
        return json.loads(raw)
    result = await read_persisted()
    await redis.set(key, json.dumps(result, ensure_ascii=False))
    return result


class SnapshotStore(Protocol):
    async def get(self) -> Snapshot: ...
    async def save(self, snapshot: Snapshot) -> None: ...


async def sync(store: SnapshotStore, expected: Snapshot, persist, publish) -> Snapshot:
    """Persist first; publish the saved snapshot only when persistence reports a change."""
    changed = await persist()
    await store.save(expected)
    if changed:
        await publish(expected)
    return expected


async def read(store: SnapshotStore, read_persisted) -> Snapshot:
    """Read through an empty cache, populating it from the authoritative reader."""
    cached = await store.get()
    if cached:
        return cached
    result = await read_persisted()
    await store.save(result)
    return result


class MemorySnapshotStore:
    def __init__(self):
        self._raw = '{}'
        self.tombstones: set[str] = set()

    async def get(self) -> Snapshot:
        return json.loads(self._raw)

    async def save(self, snapshot: Snapshot) -> None:
        self._raw = json.dumps(filter_tombstones(snapshot, self.tombstones), ensure_ascii=False)


class RedisPostgresSnapshotStore:
    """DB first, cache second; reconcile via the loader after failed cache publication.

    The host supplies its transaction-local writer, authoritative loader and
    world lock. A failed save invalidates Redis so a restarted reader reloads SQL.
    """
    def __init__(self, pool, cache: RedisSnapshotStore, load, write):
        self.pool, self.cache, self.load, self.write = pool, cache, load, write

    async def get(self) -> Snapshot:
        missing = object()
        snapshot = await self.cache.get(default=missing)
        if snapshot is not missing:
            return snapshot
        return await self.load(self.pool)

    async def save(self, snapshot: Snapshot) -> None:
        # Invalidate before DB commit. Failure at any subsequent point leaves
        # readers with SQL as the source of truth, not a stale cache.
        await self.cache.invalidate()
        async with self.pool.acquire() as conn, conn.transaction():
            await self.write(conn, snapshot)
        await self.cache.save(snapshot)
