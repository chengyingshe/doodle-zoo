"""Snapshot storage independent of the contents of individual records."""
import json
from typing import Any, Protocol
from .types import Snapshot


class RedisSnapshotStore:
    def __init__(self, redis, key: str, tombstones: str):
        self.redis, self.key, self.tombstones = redis, key, tombstones

    async def get(self) -> dict[str, Any]:
        raw = await self.redis.get(self.key)
        if not raw: return {}
        try: snapshot = json.loads(raw)
        except (ValueError, TypeError): return {}
        return snapshot

    async def save(self, snapshot: dict[str, Any]):
        # Atomic with lifecycle tombstones: an in-flight tick cannot resurrect
        # a deleted animal by saving an older copy of the snapshot.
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


class MemorySnapshotStore:
    def __init__(self):
        self._raw = '{}'
        self.tombstones: set[str] = set()

    async def get(self) -> Snapshot:
        return json.loads(self._raw)

    async def save(self, snapshot: Snapshot) -> None:
        self._raw = json.dumps({str(key): value for key, value in snapshot.items()
                                if str(key) not in self.tombstones}, ensure_ascii=False)


class RedisPostgresSnapshotStore:
    """DB first, cache second; reconcile via the loader after failed cache publication.

    The host supplies its transaction-local writer, authoritative loader and
    world lock. A failed save invalidates Redis so a restarted reader reloads SQL.
    """
    def __init__(self, pool, cache: RedisSnapshotStore, load, write):
        self.pool, self.cache, self.load, self.write = pool, cache, load, write

    async def get(self) -> Snapshot:
        raw = await self.cache.redis.get(self.cache.key)
        if raw is not None:
            return await self.cache.get()
        return await self.load(self.pool)

    async def save(self, snapshot: Snapshot) -> None:
        # Invalidate before DB commit. Failure at any subsequent point leaves
        # readers with SQL as the source of truth, not a stale cache.
        await self.cache.redis.delete(self.cache.key)
        async with self.pool.acquire() as conn, conn.transaction():
            await self.write(conn, snapshot)
        await self.cache.save(snapshot)
