"""Differential sources/trees batching gates on disposable Postgres schemas."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import os
import uuid

import pytest

pytestmark = pytest.mark.skipif(not os.getenv('WORKSHOP_TEST_DSN'), reason='requires isolated WORKSHOP_TEST_DSN')

FIXED = datetime(2040, 1, 1, 12, 0, tzinfo=timezone.utc)


@asynccontextmanager
async def database():
    import asyncpg
    dsn = os.environ['WORKSHOP_TEST_DSN']
    root = await asyncpg.connect(dsn)
    schema = 'sources_batch_' + uuid.uuid4().hex
    pool = None
    await root.execute(f'CREATE SCHEMA {schema}')
    try:
        await root.execute(f'SET search_path TO {schema}')
        await root.execute("""CREATE TABLE sources(id text PRIMARY KEY, stock int, updated_at bigint);
            CREATE TABLE trees(id text PRIMARY KEY, apples int, updated_at bigint);""")
        pool = await asyncpg.create_pool(dsn, min_size=2, max_size=4, server_settings={'search_path': schema})
        yield root, pool
    finally:
        if pool:
            await pool.close()
        await root.execute(f'DROP SCHEMA {schema} CASCADE')
        await root.close()


class FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return FIXED


async def legacy_ensure(conn, source_map, tree_ids, now_ms, crash_after=None):
    """Frozen pre-batch reference implementation."""
    done = 0
    for source_id in source_map:
        await conn.execute("INSERT INTO sources(id,stock,updated_at) VALUES($1,5,$2) ON CONFLICT(id) DO NOTHING", source_id, now_ms)
        done += 1
        if crash_after is not None and done >= crash_after:
            raise RuntimeError('injected crash')
    for tree_id in tree_ids:
        await conn.execute("INSERT INTO trees(id,apples,updated_at) VALUES($1,5,$2) ON CONFLICT(id) DO NOTHING", tree_id, now_ms)
    rows = await conn.fetch("SELECT id,stock,updated_at FROM sources FOR UPDATE")
    for row in rows:
        grown = max(0, (now_ms - int(row["updated_at"])) // 60000)
        if grown:
            await conn.execute("UPDATE sources SET stock=$2,updated_at=$3 WHERE id=$1", row["id"], min(5, row["stock"] + grown), now_ms)
    apple = await conn.fetchval("SELECT stock FROM sources WHERE id='apple-tree'")
    await conn.execute("UPDATE trees SET apples=$1 WHERE apples IS DISTINCT FROM $1", apple if apple is not None else 5)


async def observe(db):
    sources = [dict(r) for r in await db.fetch("SELECT id,stock,updated_at FROM sources ORDER BY id")]
    trees = [dict(r) for r in await db.fetch("SELECT id,apples,updated_at FROM trees ORDER BY id")]
    return sources, trees


def patch_clock(monkeypatch):
    from app.domain import legacy
    monkeypatch.setattr(legacy, 'datetime', FrozenDatetime)
    return legacy


async def seed_partial(db, legacy):
    now_ms = int(FIXED.timestamp() * 1000)
    ids = list(legacy.SOURCE_MAP)
    # Half the sources exist with stale stock; trees partially present.
    for sid in [x for x in ids if x != 'apple-tree'][:3]:
        await db.execute("INSERT INTO sources(id,stock,updated_at) VALUES($1,2,$2)", sid, now_ms - 180000)
    await db.execute("INSERT INTO sources(id,stock,updated_at) VALUES('apple-tree',1,$1)", now_ms - 60000)
    await db.execute("INSERT INTO trees(id,apples,updated_at) VALUES($1,3,$2)", list(legacy.TREE_IDS)[0], now_ms)


def test_sources_batch_matches_legacy(monkeypatch):
    async def run():
        legacy = patch_clock(monkeypatch)
        now_ms = int(FIXED.timestamp() * 1000)
        async with database() as (db, pool):
            await seed_partial(db, legacy)
            async with pool.acquire() as conn, conn.transaction():
                await legacy_ensure(conn, legacy.SOURCE_MAP, legacy.TREE_IDS, now_ms)
            expected = await observe(db)
            await db.execute("DELETE FROM sources")
            await db.execute("DELETE FROM trees")
            await seed_partial(db, legacy)
            async with pool.acquire() as conn, conn.transaction():
                await legacy._ensure_and_refresh_sources(conn)
            assert await observe(db) == expected
    asyncio.run(run())


@pytest.mark.parametrize('point', ['legacy_mid_loop', 'batch_mid'])
def test_sources_batch_crash_converges(monkeypatch, point):
    async def run():
        legacy = patch_clock(monkeypatch)
        now_ms = int(FIXED.timestamp() * 1000)
        async with database() as (db, pool):
            await seed_partial(db, legacy)
            if point == 'legacy_mid_loop':
                with pytest.raises(RuntimeError):
                    async with pool.acquire() as conn, conn.transaction():
                        await legacy_ensure(conn, legacy.SOURCE_MAP, legacy.TREE_IDS, now_ms, crash_after=2)
            else:
                # Crash between the two batched inserts: wrap conn.execute.
                class FlakyConn:
                    def __init__(self, real):
                        self._real = real
                        self.calls = 0

                    def __getattr__(self, name):
                        return getattr(self._real, name)

                    async def execute(self, *args, **kwargs):
                        self.calls += 1
                        if self.calls == 2:
                            raise RuntimeError('injected crash')
                        return await self._real.execute(*args, **kwargs)
                async with pool.acquire() as conn:
                    flaky = FlakyConn(conn)
                    with pytest.raises(RuntimeError):
                        async with conn.transaction():
                            await legacy._ensure_and_refresh_sources(flaky)
            # Transaction rolled back; the next call must converge to the
            # no-crash final state.
            async with pool.acquire() as conn, conn.transaction():
                await legacy._ensure_and_refresh_sources(conn)
            final = await observe(db)
            await db.execute("DELETE FROM sources")
            await db.execute("DELETE FROM trees")
            await seed_partial(db, legacy)
            async with pool.acquire() as conn, conn.transaction():
                await legacy_ensure(conn, legacy.SOURCE_MAP, legacy.TREE_IDS, now_ms)
            assert final == await observe(db)
    asyncio.run(run())


def test_sources_batch_concurrent_calls(monkeypatch):
    async def run():
        legacy = patch_clock(monkeypatch)
        now_ms = int(FIXED.timestamp() * 1000)
        async with database() as (db, pool):
            await seed_partial(db, legacy)

            async def call_new():
                async with pool.acquire() as conn, conn.transaction():
                    await legacy._ensure_and_refresh_sources(conn)
            await asyncio.gather(call_new(), call_new())
            final = await observe(db)
            await db.execute("DELETE FROM sources")
            await db.execute("DELETE FROM trees")
            await seed_partial(db, legacy)

            async def call_legacy():
                async with pool.acquire() as conn, conn.transaction():
                    await legacy_ensure(conn, legacy.SOURCE_MAP, legacy.TREE_IDS, now_ms)
            await asyncio.gather(call_legacy(), call_legacy())
            assert final == await observe(db)
    asyncio.run(run())
