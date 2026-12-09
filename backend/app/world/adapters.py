"""zoo adapters for the reusable world-harness contracts.

The adapters deliberately delegate to the existing deterministic workshop and
Postgres memory semantics; they do not introduce a second source of truth.
"""
from datetime import date
import json
from world_harness.economy import EconomyPlugin
from world_harness.memory import MemoryEntry
from ..domain import workshop


async def append_memory_conn(conn, agent_id, content, importance=3, metadata=None,
                             event_id=None, happened_at=None):
    """Canonical SQL boundary for the common MemoryStore contract."""
    await conn.execute(
        """INSERT INTO animal_memories(animal_id,event_id,happened_at,importance,content,metadata)
           VALUES($1,$2,COALESCE($3::timestamptz,now()),$4,$5,$6::text::jsonb)
           ON CONFLICT(animal_id,event_id) DO NOTHING""",
        agent_id, event_id, happened_at, importance, content,
        json.dumps(metadata or {}, ensure_ascii=False))


class ZooEconomyAdapter:
    """EconomyPlugin facade over the unchanged zoo workshop implementation."""
    def __init__(self, harness=None):
        self.harness = harness

    def target_recipe(self, agent):
        bag = workshop.inventory(agent)
        return workshop.persistent_target(agent, bag, int(agent.get("id", 0)))

    async def try_start(self, agent, ctx):
        # Workshop admission remains in workshop.tick; this hook exposes the
        # same target/admission decision without moving its call site.
        target = self.target_recipe(agent)
        return target if target and workshop.admitted(agent["state"], target) else None

    async def complete(self, agent, ctx):
        return await workshop._complete(self.harness, int(agent["id"]), agent,
                                        ctx.get("clock"), ctx.get("now"))

    async def release(self, agent, ctx):
        workshop.release_reservation(agent, int(agent["id"]), ctx.get("resources", []))

    async def quote(self, request, ctx):
        return {"recipe": self.target_recipe(request), "request": request}

    async def trade(self, quote, ctx):
        return quote

    async def ledger(self, entry, ctx) -> None:
        # craft_log/gather_stats are written by the existing workshop
        # transaction; the hook is intentionally an observation boundary.
        return None


class PostgresMemoryStore:
    """MemoryStore adapter preserving the animal_memories schema and retention."""
    def __init__(self, pool, retention=2000):
        self.pool, self.retention = pool, retention

    async def append(self, agent_id: int, entry: MemoryEntry) -> None:
        async with self.pool.acquire() as conn, conn.transaction():
            await append_memory_conn(conn, agent_id, entry.content, importance=entry.weight,
                                     metadata=entry.metadata, happened_at=entry.day)
            await conn.execute(
                """DELETE FROM animal_memories WHERE animal_id=$1 AND id NOT IN
                   (SELECT id FROM animal_memories WHERE animal_id=$1 ORDER BY happened_at DESC,id DESC LIMIT $2)""",
                agent_id, self.retention)

    async def recall(self, agent_id: int, query) -> list[MemoryEntry]:
        rows = await self.pool.fetch(
            "SELECT happened_at,content,importance,metadata FROM animal_memories WHERE animal_id=$1 ORDER BY happened_at DESC",
            agent_id)
        def entry(row):
            metadata = row["metadata"] or {}
            if isinstance(metadata, str):
                metadata = json.loads(metadata)
            return MemoryEntry(row["happened_at"].date() if hasattr(row["happened_at"], "date") else row["happened_at"], row["content"], row["importance"], metadata)
        return [item for row in rows if query((item := entry(row)))]

    async def summarize_day(self, agent_id: int, day: date):
        return await self.recall(agent_id, lambda entry: entry.day == day)
