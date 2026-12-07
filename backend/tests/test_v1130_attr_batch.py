"""Differential attr_snapshots batching gates on disposable Postgres schemas."""
import asyncio
from contextlib import asynccontextmanager
import json
import os
import uuid

import pytest

pytestmark = pytest.mark.skipif(not os.getenv('WORKSHOP_TEST_DSN'), reason='requires isolated WORKSHOP_TEST_DSN')


@asynccontextmanager
async def database():
    import asyncpg
    dsn = os.environ['WORKSHOP_TEST_DSN']
    root = await asyncpg.connect(dsn)
    schema = 'attr_batch_' + uuid.uuid4().hex
    pool = None
    await root.execute(f'CREATE SCHEMA {schema}')
    try:
        await root.execute(f'SET search_path TO {schema}')
        await root.execute("""CREATE TABLE personas(animal_id bigint PRIMARY KEY,
            traits_now jsonb DEFAULT '{}', attrs_now jsonb DEFAULT '{}');
            CREATE TABLE attr_snapshots(animal_id bigint, snapshot_date date,
            state jsonb, traits_now jsonb, attrs_now jsonb,
            PRIMARY KEY(animal_id,snapshot_date));""")
        for aid in (1, 2, 3):
            await root.execute(
                "INSERT INTO personas(animal_id,traits_now,attrs_now) VALUES($1,$2::jsonb,$3::jsonb)",
                aid, json.dumps({'curiosity': aid}), json.dumps({'energy': aid * 10}))
        async def init_conn(conn):
            await conn.set_type_codec("json", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")
            await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")
        pool = await asyncpg.create_pool(dsn, min_size=1, max_size=3, server_settings={'search_path': schema}, init=init_conn)
        yield root, pool
    finally:
        if pool:
            await pool.close()
        await root.execute(f'DROP SCHEMA {schema} CASCADE')
        await root.close()


SNAPSHOT = {
    '1': {'state': {'satiety': 80}},
    '2': {'state': {'satiety': 60}},
    '3': {'state': {'satiety': 40}},
    'world': {'state': {}},
}


async def legacy_snapshot_daily(conn, snapshot, crash_after=None):
    """Frozen pre-batch reference: per-animal fetchrow + upsert."""
    done = 0
    for key, world in snapshot.items():
        if not str(key).isdigit():
            continue
        p = await conn.fetchrow("SELECT traits_now,attrs_now FROM personas WHERE animal_id=$1", int(key))
        if p:
            await conn.execute("""INSERT INTO attr_snapshots(animal_id,snapshot_date,state,traits_now,attrs_now) VALUES($1,(now() AT TIME ZONE 'Asia/Shanghai')::date,$2::jsonb,$3::jsonb,$4::jsonb)
              ON CONFLICT(animal_id,snapshot_date) DO UPDATE SET state=EXCLUDED.state,traits_now=EXCLUDED.traits_now,attrs_now=EXCLUDED.attrs_now""",
              int(key), world.get("state", {}), json.loads(p["traits_now"]) if isinstance(p["traits_now"], str) else dict(p["traits_now"]),
              json.loads(p["attrs_now"]) if isinstance(p["attrs_now"], str) else dict(p["attrs_now"]))
            done += 1
            if crash_after is not None and done >= crash_after:
                raise RuntimeError('injected crash')


def make_harness(pool):
    from app.world.animal_harness import AnimalHarness
    h = object.__new__(AnimalHarness)
    h.pool = pool
    return h


async def observe(db):
    rows = await db.fetch(
        "SELECT animal_id,state,traits_now,attrs_now FROM attr_snapshots ORDER BY animal_id")
    out = []
    for r in rows:
        out.append({k: (json.loads(v) if isinstance(v, str) else v) for k, v in dict(r).items()})
    return out


def test_attr_batch_matches_legacy():
    async def run():
        async with database() as (db, pool):
            async with pool.acquire() as conn:
                await legacy_snapshot_daily(conn, SNAPSHOT)
            expected = await observe(db)
            await db.execute("DELETE FROM attr_snapshots")
            await make_harness(pool).snapshot_daily(SNAPSHOT)
            assert await observe(db) == expected
            assert len(expected) == 3
    asyncio.run(run())


@pytest.mark.parametrize('point', ['legacy_mid_loop', 'batch_before', 'batch_after'])
def test_attr_batch_crash_converges_next_tick(point):
    async def run():
        async with database() as (db, pool):
            h = make_harness(pool)
            if point == 'legacy_mid_loop':
                async with pool.acquire() as conn:
                    with pytest.raises(RuntimeError):
                        await legacy_snapshot_daily(conn, SNAPSHOT, crash_after=1)
                partial = await observe(db)
                assert len(partial) == 1  # legacy leaves a partial day behind
            elif point == 'batch_before':
                class Boom:
                    async def fetch(self, *a, **k):
                        raise RuntimeError('injected crash')

                class Ctx:
                    async def __aenter__(self):
                        return Boom()

                    async def __aexit__(self, *a):
                        return False

                class StubPool:
                    def acquire(self):
                        return Ctx()
                with pytest.raises(RuntimeError):
                    await make_harness(StubPool()).snapshot_daily(SNAPSHOT)
                assert await observe(db) == []
            else:  # batch_after: statement committed, crash before tick ends
                await h.snapshot_daily(SNAPSHOT)
                assert len(await observe(db)) == 3
            # The next tick rewrites the whole day; final state must converge
            # to the no-crash result regardless of where the crash landed.
            await h.snapshot_daily(SNAPSHOT)
            final = await observe(db)
            await db.execute("DELETE FROM attr_snapshots")
            async with pool.acquire() as conn:
                await legacy_snapshot_daily(conn, SNAPSHOT)
            assert final == await observe(db)
    asyncio.run(run())
