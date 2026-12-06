"""Snapshot storage independent of the contents of individual records."""
import json
from typing import Any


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
