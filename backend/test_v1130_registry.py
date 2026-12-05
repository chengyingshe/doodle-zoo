"""Born-animal registry gates: incremental birth detection on disposable schemas."""
import asyncio
from contextlib import asynccontextmanager
import os
import uuid

import pytest

pytestmark = pytest.mark.skipif(not os.getenv('WORKSHOP_TEST_DSN'), reason='requires isolated WORKSHOP_TEST_DSN')


@asynccontextmanager
async def database():
    import asyncpg
    dsn = os.environ['WORKSHOP_TEST_DSN']
    root = await asyncpg.connect(dsn)
    schema = 'registry_' + uuid.uuid4().hex
    pool = None
    await root.execute(f'CREATE SCHEMA {schema}')
    try:
        await root.execute(f'SET search_path TO {schema}')
        await root.execute("""CREATE TABLE animals(id bigint PRIMARY KEY, name text DEFAULT '动物',
            species text DEFAULT 'cat', species_label text DEFAULT '猫', diet text,
            custom_foods text[], habitat text DEFAULT 'forest', nocturnal boolean DEFAULT false,
            created_at timestamptz DEFAULT now(), birth_status text DEFAULT 'born',
            exp integer DEFAULT 0, level integer DEFAULT 1);
            CREATE TABLE personas(animal_id bigint PRIMARY KEY, rendered_prompt text,
            traits_base jsonb DEFAULT '{}', attrs_base jsonb DEFAULT '{}', backstory text, voice text,
            traits_now jsonb DEFAULT '{}', attrs_now jsonb DEFAULT '{}');""")
        pool = await asyncpg.create_pool(dsn, min_size=1, max_size=3, server_settings={'search_path': schema})
        yield root, pool
    finally:
        if pool:
            await pool.close()
        await root.execute(f'DROP SCHEMA {schema} CASCADE')
        await root.close()


class FakeRedis:
    def __init__(self):
        self.deleted = set()

    async def smembers(self, key):
        assert key == 'world:deleted'
        return {str(x) for x in self.deleted}


def make_harness(pool, redis):
    from app.harness import AnimalHarness
    h = object.__new__(AnimalHarness)
    h.pool = pool
    h.redis = redis
    h.agents = {}
    h.locks = {}
    h._meta = {}
    h._pending_ids = set()
    h._max_animal_id = 0
    h._gap_watch = {}
    h._registry_ready = False
    h.added = []

    async def add_agent(data):
        h.added.append(int(data['id']))
        h.agents[int(data['id'])] = None
    h.add_agent = add_agent
    return h


async def born(db, aid, persona=True):
    await db.execute("INSERT INTO animals(id,birth_status) VALUES($1,'born')", aid)
    if persona:
        await db.execute("INSERT INTO personas(animal_id) VALUES($1)", aid)


def test_registry_gap_id_birth_detected():
    async def run():
        async with database() as (db, pool):
            redis = FakeRedis()
            h = make_harness(pool, redis)
            await born(db, 1)
            await born(db, 2)
            await h._ensure_registry()
            h.agents = {1: None, 2: None}  # restore already added these
            await born(db, 4)  # id 3 allocated but not yet committed
            await h._refresh_registry()
            assert h.added == [4]
            assert h._gap_watch == {3: 1}  # created, then probed once
            await born(db, 3)  # late commit lands below the high-water mark
            await h._refresh_registry()
            assert h.added == [4, 3]
            assert h._gap_watch == {}
            assert set(h._meta) == {1, 2, 3, 4}
    asyncio.run(run())


def test_registry_pending_flip():
    async def run():
        async with database() as (db, pool):
            h = make_harness(pool, FakeRedis())
            await born(db, 1)
            await h._ensure_registry()
            h.agents = {1: None}
            await db.execute("INSERT INTO animals(id,birth_status) VALUES(5,'analyzing')")
            await h._refresh_registry()
            assert h.added == []
            # Queued ids above the born high-water mark are caught by the
            # born scan when they flip; below it the gap watch tracks them.
            assert h._pending_ids == set()
            await db.execute("UPDATE animals SET birth_status='born' WHERE id=5")
            await db.execute("INSERT INTO personas(animal_id) VALUES(5)")
            await h._refresh_registry()
            assert h.added == [5]
            assert h._pending_ids == set()
            assert h._meta[5]['id'] == 5
    asyncio.run(run())


def test_registry_persona_less_born_retries():
    async def run():
        async with database() as (db, pool):
            h = make_harness(pool, FakeRedis())
            await h._ensure_registry()
            await born(db, 6, persona=False)
            await h._refresh_registry()
            assert h.added == []
            assert h._pending_ids == {6}
            assert 6 in h._meta  # metadata is status-based, like the old scan
            await db.execute("INSERT INTO personas(animal_id) VALUES(6)")
            await h._refresh_registry()
            assert h.added == [6]
            assert h._pending_ids == set()
    asyncio.run(run())


def test_registry_tombstone_prunes():
    async def run():
        async with database() as (db, pool):
            redis = FakeRedis()
            h = make_harness(pool, redis)
            await born(db, 7)
            await h._ensure_registry()
            h.agents = {7: None}
            assert 7 in h._meta
            redis.deleted.add(7)
            await db.execute("DELETE FROM animals WHERE id=7")
            await h._refresh_registry()
            assert 7 not in h._meta
            assert h.added == []
    asyncio.run(run())


def test_registry_metadata_contract_immutable_after_birth():
    # Metadata columns are written only by the birth transaction
    # (birth_pipeline), so the registry cache is exact. If a future feature
    # edits metadata at runtime, this contract test must be revisited.
    async def run():
        async with database() as (db, pool):
            h = make_harness(pool, FakeRedis())
            await born(db, 8)
            await h._ensure_registry()
            assert h._meta[8]['name'] == '动物'
            await h._refresh_registry()
            assert h._meta[8]['name'] == '动物'
    asyncio.run(run())
