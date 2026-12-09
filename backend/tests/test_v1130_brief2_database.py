"""Real Postgres gates, always in a disposable UUID schema; never public tables."""
import asyncio
from contextlib import asynccontextmanager
from copy import deepcopy
from datetime import date
import os
from pathlib import Path
from types import SimpleNamespace
import uuid

import pytest
from app.domain import workshop
from app.domain import planting

from conftest import BACKEND

pytestmark = pytest.mark.skipif(not os.getenv('WORKSHOP_TEST_DSN'), reason='requires isolated WORKSHOP_TEST_DSN')
DAY = date(2040, 1, 1)


@asynccontextmanager
async def database():
    import asyncpg
    dsn = os.environ['WORKSHOP_TEST_DSN']
    root = await asyncpg.connect(dsn)
    schema = 'brief2_db_' + uuid.uuid4().hex
    pool = None
    await root.execute(f'CREATE SCHEMA {schema}')
    try:
        await root.execute(f'SET search_path TO {schema}')
        await root.execute("""CREATE TABLE animals(id bigint PRIMARY KEY, name text DEFAULT '动物',
            exp integer DEFAULT 0, level integer DEFAULT 1);
            INSERT INTO animals(id) VALUES(1),(2);
            CREATE TABLE users(id bigint PRIMARY KEY, nickname text DEFAULT '', keeper_points integer DEFAULT 0);
            INSERT INTO users(id) VALUES(7);
            CREATE TABLE devices(device_id text PRIMARY KEY, pick_count integer DEFAULT 0, keeper_points integer DEFAULT 0);
            -- Mirror production 006_generative_behaviors.sql, except the event_id
            -- foreign key: this fixture does not create world_events.
            CREATE TABLE animal_memories(
                id bigserial PRIMARY KEY,
                animal_id bigint NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
                event_id bigint,
                happened_at timestamptz NOT NULL DEFAULT now(),
                importance integer NOT NULL DEFAULT 1 CHECK (importance BETWEEN 1 AND 10),
                content text NOT NULL,
                metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
                UNIQUE (animal_id, event_id)
            );
            CREATE TABLE exp_daily(animal_id bigint, game_date date, source text, amount integer,
                PRIMARY KEY(animal_id,game_date,source));
            CREATE TABLE exp_events(animal_id bigint, game_date date, source text, amount integer);""")
        for name in ('017_planting.sql', '018_workshop.sql', '019_workshop_revision.sql', '020_tick_scan_indexes.sql'):
            await root.execute((BACKEND / 'alembic/versions/baseline_sql' / name).read_text())
        # Production startup replays migrations, so the revisions must be rerunnable.
        await root.execute((BACKEND / 'alembic/versions/baseline_sql/019_workshop_revision.sql').read_text())
        await root.execute((BACKEND / 'alembic/versions/baseline_sql/020_tick_scan_indexes.sql').read_text())
        pool = await asyncpg.create_pool(dsn, min_size=2, max_size=6, server_settings={'search_path': schema})
        yield root, pool
    finally:
        if pool:
            await pool.close()
        await root.execute(f'DROP SCHEMA {schema} CASCADE')
        await root.close()


def own(bag=None):
    return {'sector': 'grassland', 'state': {'satiety': 80, 'energy': 80, 'mood': 60},
            'inventory': {'bag': bag or {}, 'collection': {}, 'version': 0}}


def test_committed_inventory_survives_failed_publication_and_equal_version_conflict(caplog):
    async def run():
        async with database() as (db, pool):
            published = {'1': own({'berry': 3})}
            async with pool.acquire() as conn, conn.transaction():
                await workshop.mirror(conn, 1, published['1'])
            changed = deepcopy(published)
            changed['1']['inventory']['bag']['berry'] = 4
            changed['1']['inventory']['collection']['golden_acorn'] = 1
            async def publish():
                raise RuntimeError('snapshot transport unavailable')
            with pytest.raises(RuntimeError):
                async with pool.acquire() as conn, conn.transaction():
                    await workshop.mirror(conn, 1, changed['1'])
                await publish()
            assert published['1']['inventory']['version'] == 1
            async with pool.acquire() as conn, conn.transaction():
                await workshop.reconcile(conn, published)
            assert published['1']['inventory'] == changed['1']['inventory']
            assert published['1']['inventory']['version'] == 2
            assert await db.fetchval('SELECT min(version) FROM animal_inventory') == 2
            published['1']['inventory']['bag']['berry'] = 999
            async with pool.acquire() as conn, conn.transaction():
                await workshop.reconcile(conn, published)
            assert published['1']['inventory']['bag']['berry'] == 4
            assert 'DB wins' in caplog.text
    asyncio.run(run())


def test_craft_id_replay_and_pity_survive_restart(monkeypatch):
    monkeypatch.setattr(workshop, 'roll_byproduct', lambda rng=None: False)
    async def run():
        async with database() as (db, pool):
            harness = SimpleNamespace(pool=pool, _workshop_events=[])
            snapshot = {'1': own()}
            snapshot['1']['craftPity'] = 14
            observations = []
            for index in range(2):
                animal = snapshot['1']
                job = {'craft_id': str(uuid.uuid4()), 'recipe': 'star_candy', 'progress': 1,
                       'state': 'crafting', 'station': 0, 'startedAt': 1000,
                       'reserved': {'honey_jar': 1, 'jam': 1}}
                animal['crafting'] = job
                async with pool.acquire() as conn, conn.transaction():
                    await workshop.mirror(conn, 1, animal)
                stale = deepcopy(snapshot)
                await workshop.recover(harness, snapshot, {'day': DAY.isoformat()}, now=2000, observations=observations)
                version = snapshot['1']['inventory']['version']
                await workshop.recover(harness, stale, {'day': DAY.isoformat()}, now=2000, observations=observations)
                assert stale['1']['inventory'] == snapshot['1']['inventory']
                assert stale['1']['crafting'] is None
                assert await db.fetchval('SELECT count(*) FROM craft_log WHERE craft_id=$1', job['craft_id']) == 1
                assert await db.fetchval('SELECT version FROM animal_inventory_version WHERE animal_id=1') == version
                # New process starts with no in-memory pity or inventory.
                snapshot = {'1': own()}
                async with pool.acquire() as conn, conn.transaction():
                    await workshop.reconcile(conn, snapshot)
                assert snapshot['1']['craftPity'] == (15 if index == 0 else 0)
            wall = snapshot['1']['inventory']['collection']
            assert wall == {'star_candy': 2, 'golden_acorn': 1}
            assert snapshot['1']['inventory']['bag'] == {}
            assert await db.fetchval('SELECT count(*) FROM craft_log WHERE byproduct') == 1
            assert await db.fetchval('SELECT sum(crafted_t3) FROM gather_stats_daily') == 2
            assert await db.fetchval('SELECT count(*) FROM animal_memories') == 2
            assert len(harness._workshop_events) == 2
            assert [(row['event_type'], row['params']['tier'], row['params']['golden_acorn'])
                    for row in observations] == [('craft_done', 3, False), ('craft_done', 3, True)]
    asyncio.run(run())


def test_help_database_unique_constraint_under_concurrency():
    async def run():
        import asyncpg
        async with database() as (db, pool):
            async def insert():
                async with pool.acquire() as conn:
                    return await conn.execute('INSERT INTO help_gather_log VALUES($1,$2,$3)', 'd:same', 1, DAY)
            results = await asyncio.gather(*(insert() for _ in range(6)), return_exceptions=True)
            assert sum(isinstance(r, str) for r in results) == 1
            assert sum(isinstance(r, asyncpg.UniqueViolationError) for r in results) == 5
            assert await db.fetchval('SELECT count(*) FROM help_gather_log') == 1
            await db.execute('INSERT INTO help_gather_log VALUES($1,$2,$3)', 'd:same', 2, DAY)
    asyncio.run(run())


def test_harvest_and_theft_cas_same_observed_version():
    async def run():
        async with database() as (db, pool):
            plot = await db.fetchval("SELECT id FROM garden_plots WHERE region='meadow' ORDER BY id LIMIT 1")
            await planting.plant(db, plot, 'apple', 'u:7', DAY)
            await db.execute("UPDATE garden_plots SET state='ready', remaining=3 WHERE id=$1", plot)
            version = await db.fetchval('SELECT version FROM garden_plots WHERE id=$1', plot)
            barrier = asyncio.Event()
            seen = 0
            class ObservedConnection:
                def __init__(self, conn): self.conn = conn
                def __getattr__(self, key): return getattr(self.conn, key)
                async def fetchrow(self, sql, *args):
                    nonlocal seen
                    row = await self.conn.fetchrow(sql, *args)
                    if sql == 'SELECT * FROM garden_plots WHERE id=$1':
                        seen += 1
                        if seen == 2: barrier.set()
                        await asyncio.wait_for(barrier.wait(), 5)
                    return row
            async def act(harvest):
                async with pool.acquire() as conn:
                    wrapped = ObservedConnection(conn)
                    if harvest:
                        return await planting.harvest(wrapped, plot, 'd:harvest', snapshot={'1': own()})
                    return await planting.animal_eat(wrapped, plot, 2)
            results = await asyncio.gather(act(True), act(False), return_exceptions=True)
            assert sum(isinstance(r, dict) for r in results) == 1
            assert all(r is None or isinstance(r, (dict, planting.PlantingError)) for r in results)
            row = await db.fetchrow('SELECT * FROM garden_plots WHERE id=$1', plot)
            assert row['version'] == version + 1
            harvested = isinstance(results[0], dict)
            assert row['remaining'] == (0 if harvested else 2)
            assert row['state'] == ('empty' if harvested else 'ready')
            assert await db.fetchval('SELECT keeper_points FROM users WHERE id=7') == (2 if harvested else 0)
            assert (await db.fetchval('SELECT sum(qty) FROM animal_inventory') or 0) == (3 if harvested else 0)
    asyncio.run(run())
