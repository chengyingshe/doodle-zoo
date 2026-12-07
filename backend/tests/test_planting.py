"""Pure rules plus opt-in real Postgres concurrency gates (PLANTING_TEST_DSN)."""
import asyncio
from datetime import date, timedelta
import json
import os
from pathlib import Path
import uuid

import pytest

from app.domain.planting import (CROPS, MEADOW_TILES, PlantingError, advance_growth, animal_eat,
                          forage_sources, growth_progress, harvest, plant, plot_binding, visitor_key)
from app.world.geometry import world_map, is_walkable

from conftest import BACKEND

DAY = date(2037, 4, 1)


def test_bindings_are_existing_v3_assets():
    w = world_map()
    assert w['version'] == 3
    assert all(any(d['x'] == x and d['y'] == y and d['type'] == 'flower-bush'
                   for d in w['decor']) for x, y in MEADOW_TILES)
    positions = set()
    for region in ('meadow', 'orchard'):
        for i in range(6):
            b = plot_binding(region, i)
            positions.add(tuple(b['tile']))
            assert b['interactTiles']
            assert all(is_walkable(*t) for t in b['interactTiles'])
            assert not set(map(tuple, b['tiles'])) & set(map(tuple, b['interactTiles']))
    assert len(positions) == 12


def test_progress_daily_idempotent_rain_and_catchup():
    assert growth_progress(0, DAY, DAY, 2, lambda _: 'rain') == (0, DAY, None)
    p, last, ready = growth_progress(0, DAY, DAY+timedelta(days=1), 2, lambda _: 'rain')
    assert (p, ready) == (1.5, None)
    assert growth_progress(p, last, last, 2)[0] == 1.5
    assert growth_progress(p, last, DAY+timedelta(days=5), 2)[2] == DAY+timedelta(days=2)
    assert growth_progress(0, DAY, DAY+timedelta(days=1), 1)[2] == DAY+timedelta(days=1)
    assert growth_progress(0, DAY, DAY-timedelta(days=1), 1)[0] == 0


def test_identity_and_crops():
    assert visitor_key({'id': 123}, 'ignored') == 'u:123'
    assert visitor_key(None, 'device') == 'd:device'
    with pytest.raises(PlantingError):
        visitor_key()
    assert {k: (v['days'], v['yield']) for k, v in CROPS.items()} == {
        'apple': (2, 3), 'carrot': (1, 2), 'seed': (1, 2), 'berry': (2, 3), 'grass': (1, 3)}


@pytest.mark.skipif(not os.environ.get('PLANTING_TEST_DSN'), reason='set isolated PLANTING_TEST_DSN for real DB gate')
def test_real_postgres_transactions():
    asyncio.run(_database_gate())


async def _database_gate():
    import asyncpg
    schema = 'planting_test_' + uuid.uuid4().hex
    root = await asyncpg.connect(os.environ['PLANTING_TEST_DSN'])
    await root.execute(f'CREATE SCHEMA {schema}')
    pool = None
    try:
        await root.execute(f'SET search_path TO {schema}')
        # Minimal actual shared-schema fields, with the same inventory defaults.
        await root.execute('''CREATE TABLE devices(device_id text PRIMARY KEY,
            inventory jsonb NOT NULL DEFAULT '{"apple":3,"grass":2,"seed":1}',
            keeper_points integer NOT NULL DEFAULT 0,pick_count integer NOT NULL DEFAULT 0);
            CREATE TABLE users(id bigint PRIMARY KEY,nickname text NOT NULL DEFAULT '',
            inventory jsonb NOT NULL DEFAULT '{"apple":3,"grass":2,"seed":1}',
            keeper_points integer NOT NULL DEFAULT 0,pick_count integer NOT NULL DEFAULT 0);
            INSERT INTO users(id,nickname) VALUES(1,'园长');''')
        sql = (BACKEND / 'alembic/versions/baseline_sql').joinpath('017_planting.sql').read_text()
        await root.execute(sql)
        await root.execute(sql)  # migration rerunnable
        await root.execute("CREATE TABLE animals(id bigint PRIMARY KEY, name text DEFAULT '测试动物'); INSERT INTO animals(id) VALUES(42)")
        await root.execute((BACKEND / 'alembic/versions/baseline_sql').joinpath('018_workshop.sql').read_text())
        await root.execute((BACKEND / 'alembic/versions/baseline_sql').joinpath('019_workshop_revision.sql').read_text())
        snapshot = {'42': {'sector': 'grassland', 'inventory': {'bag': {'apple': 3}, 'collection': {}, 'version': 0}}}
        pool = await asyncpg.create_pool(os.environ['PLANTING_TEST_DSN'], min_size=1, max_size=8,
                                         server_settings={'search_path': schema})
        async def call(fn, *args):
            async with pool.acquire() as conn:
                return await fn(conn, *args, **({'snapshot': snapshot, 'animal_id': 42} if fn is harvest else {}))
        ids = [r['id'] for r in await root.fetch('SELECT id FROM garden_plots ORDER BY id')]
        assert len(ids) == 12
        results = await asyncio.gather(*(call(plant, i, 'apple', 'u:1', DAY) for i in ids[:4]), return_exceptions=True)
        assert sum(isinstance(r, dict) for r in results) == 3
        assert sum(isinstance(r, PlantingError) for r in results) == 1
        planted = [r['plot']['id'] for r in results if isinstance(r, dict)]
        await call(advance_growth, DAY+timedelta(days=1), lambda _: 'rain')
        assert await root.fetchval('SELECT min(progress) FROM garden_plots WHERE state=\'growing\'') == 1.5
        assert await call(advance_growth, DAY+timedelta(days=1), lambda _: 'rain') == []
        assert len(await call(advance_growth, DAY+timedelta(days=2))) == 3
        sources = await call(forage_sources)
        assert len(sources) == 3 and all(s['weight'] == .3 for s in sources)
        eaten = await call(animal_eat, planted[0], 42)
        assert eaten['memory']['importance'] == 3 and '园长' in eaten['memory']['text']
        results = await asyncio.gather(call(harvest, planted[0], 'd:a'), call(harvest, planted[0], 'd:b'), return_exceptions=True)
        winners = [r for r in results if isinstance(r, dict)]
        assert len(winners) == 1 and winners[0]['amount'] == 2
        assert winners[0]['inventory']['apple'] == 5
        assert await root.fetchval('SELECT keeper_points FROM users WHERE id=1') == 2
        results = await asyncio.gather(*(call(animal_eat, planted[1], 42) for _ in range(5)))
        successful = sum(r is not None for r in results)
        assert 1 <= successful <= 3
        for _ in range(3-successful):
            assert await call(animal_eat, planted[1], 42) is not None
        assert await call(animal_eat, planted[1], 42) is None
        assert await root.fetchval('SELECT state FROM garden_plots WHERE id=$1', planted[1]) == 'empty'
        # Outer rollback rolls back plot, inventory and planter points together.
        async with pool.acquire() as conn:
            with pytest.raises(RuntimeError):
                async with conn.transaction():
                    await harvest(conn, planted[2], 'd:c', snapshot=__import__('copy').deepcopy(snapshot), animal_id=42)
                    raise RuntimeError('abort route')
        assert await root.fetchval('SELECT state FROM garden_plots WHERE id=$1', planted[2]) == 'ready'
        assert await root.fetchval('SELECT keeper_points FROM users WHERE id=1') == 2
        await call(plant, planted[0], 'grass', 'u:1', DAY+timedelta(days=3))
    finally:
        if pool:
            await pool.close()
        await root.execute(f'DROP SCHEMA {schema} CASCADE')
        await root.close()
