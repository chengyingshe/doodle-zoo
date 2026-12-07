"""API/service regressions; SQL runs only in a disposable schema."""
import asyncio
from copy import deepcopy
from datetime import date, timedelta
import os
from pathlib import Path
from types import SimpleNamespace
import uuid

import pytest
from fastapi import HTTPException
from app.api import workshop as routes
from app.api import garden as garden_routes
from app.domain import workshop
from app.domain import planting


from conftest import BACKEND

def test_public_payload_is_read_only():
    own = {'state': {'satiety': 50}}
    assert routes.payload(1, own)['inventory'] == {}
    assert own == {'state': {'satiety': 50}}


@pytest.mark.skipif(not os.getenv('WORKSHOP_TEST_DSN'), reason='requires isolated WORKSHOP_TEST_DSN')
def test_routes_and_harvest_database(monkeypatch):
    asyncio.run(database_gate(monkeypatch))


async def database_gate(monkeypatch):
    import asyncpg
    import sys
    # Routes only need the clock; avoid optional agent-runtime dependencies.
    day = date(2040, 1, 1)
    real_day = date(2026, 12, 4)
    monkeypatch.setattr(routes, 'business_date', lambda: real_day)
    from unittest.mock import AsyncMock
    monkeypatch.setattr(routes.interactions, 'flush', AsyncMock())
    monkeypatch.setitem(sys.modules, 'app.world.animal_harness', SimpleNamespace(game_date=lambda: day, game_time=lambda: {"day": day.isoformat(), "hhmm": "10:00"}))
    root = await asyncpg.connect(os.environ['WORKSHOP_TEST_DSN'])
    schema = 'workshop_routes_' + uuid.uuid4().hex
    pool = None
    await root.execute(f'CREATE SCHEMA {schema}')
    try:
        await root.execute(f'SET search_path TO {schema}')
        await root.execute('''CREATE TABLE animals(id bigint PRIMARY KEY, name text DEFAULT '测试动物');
            INSERT INTO animals(id) VALUES(1),(2);
            CREATE TABLE devices(device_id text PRIMARY KEY, inventory jsonb NOT NULL DEFAULT '{}',
                keeper_points integer NOT NULL DEFAULT 0, pick_count integer NOT NULL DEFAULT 0, tasks jsonb DEFAULT '{}');
            CREATE TABLE users(id bigint PRIMARY KEY, nickname text DEFAULT '', inventory jsonb NOT NULL DEFAULT '{}',
                keeper_points integer NOT NULL DEFAULT 0, pick_count integer NOT NULL DEFAULT 0, tasks jsonb DEFAULT '{}');
            INSERT INTO users(id) VALUES(7);''')
        for name in ('016_affinity.sql', '017_planting.sql', '018_workshop.sql', '019_workshop_revision.sql'):
            await root.execute((BACKEND / 'alembic/versions/baseline_sql' / name).read_text())
        pool = await asyncpg.create_pool(os.environ['WORKSHOP_TEST_DSN'], min_size=1, max_size=5,
                                         server_settings={'search_path': schema})
        from unittest.mock import AsyncMock
        # Legacy task-day refresh is orthogonal; exercise the actual garden route,
        # crop SQL, task SQL, snapshot lock/save, and mirror below.
        monkeypatch.setitem(sys.modules, 'app.domain.legacy', SimpleNamespace(
            _device=AsyncMock(), _user_state=AsyncMock()))
        await root.execute("INSERT INTO devices(device_id) VALUES('harvester')")
        lock = asyncio.Lock()
        class Redis:
            async def get(self, key): return None
            async def exists(self, key):
                return False
            def lock(self, name, **kwargs):
                assert name == 'lock:world:snapshot'
                return lock
        class Harness:
            snapshot = {'1': {'sector': 'forest', 'inventory': {'bag': {'berry': 8}, 'collection': {}, 'version': 1}, 'completedIntentAt': {}},
                        '2': {'sector': 'pond', 'inventory': {}}}
            fail = False
            async def get_snapshot(self):
                return deepcopy(self.snapshot)
            async def save_snapshot(self, snapshot):
                assert lock.locked()
                if self.fail:
                    raise RuntimeError('redis unavailable')
                self.snapshot = deepcopy(snapshot)
        h = Harness()
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=pool, redis=Redis(), harness=h)))
        await root.execute("INSERT INTO animal_inventory(animal_id,item_key,qty) VALUES(1,'berry',999)")
        public = await routes.get_inventory(request, 1, user=None)
        assert public['inventory'] == {'berry': 8} and public['helpedToday'] is False
        results = await asyncio.gather(*(routes.help_gather(request, 1, {'deviceId': 'a'}, None)
                                         for _ in range(4)), return_exceptions=True)
        winners = [r for r in results if isinstance(r, dict)]
        assert len(winners) == 1
        assert all(isinstance(r, HTTPException) and r.status_code == 409 for r in results if not isinstance(r, dict))
        assert winners[0]['affinity']['awarded'] == 1
        assert sum(h.snapshot['1']['inventory']['bag'].values()) == 9
        assert isinstance(h.snapshot['1']['completedIntentAt'], dict)
        assert (await routes.get_inventory(request, 1, 'a', None))['helpGather']['remaining'] == 0
        assert (await routes.get_inventory(request, 1, 'b', None))['helpedToday'] is False
        await routes.help_gather(request, 1, {'deviceId': 'a'}, {'id': 7})
        assert (await routes.get_inventory(request, 1, 'other-device', {'id': 7}))['helpedToday']
        day += timedelta(days=1)
        assert (await routes.get_inventory(request, 1, 'a', None))['helpedToday']
        real_day += timedelta(days=1)
        assert not (await routes.get_inventory(request, 1, 'a', None))['helpedToday']
        await root.execute('INSERT INTO affinity_daily VALUES($1,1,$2,6)', 'd:a', day)
        assert (await routes.help_gather(request, 1, {'deviceId': 'a'}, None))['affinity']['awarded'] == 0
        before = deepcopy(h.snapshot)
        h.fail = True
        with pytest.raises(RuntimeError):
            await routes.help_gather(request, 2, {'deviceId': 'retry'}, None)
        assert h.snapshot == before
        assert await root.fetchval("SELECT count(*) FROM help_gather_log WHERE visitor_key='d:retry'") == 1
        assert await root.fetchval("SELECT count(*) FROM visitor_affinity WHERE visitor_key='d:retry'") == 1
        assert await root.fetchval('SELECT count(*) FROM animal_inventory WHERE animal_id=2') == 1
        h.fail = False
        async with pool.acquire() as conn, conn.transaction():
            await workshop.reconcile(conn, h.snapshot)
        assert h.snapshot['2']['inventory']['bag'] == {'shell': 1}
        with pytest.raises(HTTPException) as exc:
            await routes.help_gather(request, 2, {'deviceId': 'retry'}, None)
        assert exc.value.status_code == 409
        h.snapshot['2']['inventory']['bag'] = {'wood': 12, 'stone': 12, 'shell': 6}
        async with pool.acquire() as conn, conn.transaction():
            await workshop.mirror(conn, 2, h.snapshot['2'])
        with pytest.raises(HTTPException) as exc:
            await routes.help_gather(request, 2, {'deviceId': 'full'}, None)
        assert exc.value.status_code == 409
        assert await root.fetchval("SELECT count(*) FROM help_gather_log WHERE visitor_key='d:full'") == 0
        assert await root.fetchval("SELECT count(*) FROM visitor_affinity WHERE visitor_key='d:full'") == 0
        with pytest.raises(HTTPException) as exc:
            await routes.get_inventory(request, 99, user=None)
        assert exc.value.status_code == 404
        with pytest.raises(HTTPException) as exc:
            await routes.help_gather(request, 1, {}, None)
        assert exc.value.status_code == 400
        # All five crops enter animal snapshot inventory, not visitor food.
        h.snapshot['2']['sector'] = 'grassland'
        h.snapshot['2']['inventory']['bag'] = {}
        async with pool.acquire() as conn, conn.transaction():
            await workshop.mirror(conn, 2, h.snapshot['2'])
        ids = [r['id'] for r in await root.fetch("SELECT id FROM garden_plots WHERE region='meadow' ORDER BY id")]
        for index, crop in enumerate(planting.CROPS):
            async with pool.acquire() as conn:
                planted_day = day + timedelta(days=index * 3)
                await planting.plant(conn, ids[index], crop, 'u:7', planted_day)
                await planting.advance_growth(conn, planted_day + timedelta(days=2))
                eaten = await planting.animal_eat(conn, ids[index], 1)
                assert eaten['amount'] == 1
                assert h.snapshot['1'] == before['1']
                result = await garden_routes.harvest(request, ids[index], {'deviceId': 'harvester'}, None)
                assert result['animalId'] == 2
                item = planting.CROPS[crop]['item_key']
                assert h.snapshot['2']['inventory']['bag'][item] == result['amount']
                assert await root.fetchval('SELECT qty FROM animal_inventory WHERE animal_id=2 AND item_key=$1', item) == result['amount']
                assert result['item'] == result['item_key'] == item
                assert result['food'] == crop
                assert result['recipient_animal_id'] == 2
                assert workshop.ITEMS[item]['tier'] == 1
                assert result['inventory'][item] == result['amount'] == planting.CROPS[crop]['yield'] - 1
                with pytest.raises(HTTPException):
                    await garden_routes.harvest(request, ids[index], {'deviceId': 'harvester'}, None)
        assert await root.fetchval("SELECT inventory::text FROM devices WHERE device_id='harvester'") == '{}'
        assert await root.fetchval('SELECT keeper_points FROM users WHERE id=7') == 10
        async with pool.acquire() as conn:
            await planting.plant(conn, ids[5], 'berry', 'u:7', day + timedelta(days=30))
            await planting.advance_growth(conn, day + timedelta(days=32))
        original_bag = deepcopy(h.snapshot['2']['inventory']['bag'])
        h.snapshot['2']['inventory']['bag'] = {'wood': 12, 'stone': 12, 'shell': 6}
        async with pool.acquire() as conn, conn.transaction():
            await workshop.mirror(conn, 2, h.snapshot['2'])
        with pytest.raises(HTTPException) as exc:
            await garden_routes.harvest(request, ids[5], {'deviceId': 'harvester', 'animalId': 1}, None)
        assert exc.value.status_code == 409
        assert await root.fetchval('SELECT state FROM garden_plots WHERE id=$1', ids[5]) == 'ready'
        h.snapshot['2']['inventory']['bag'] = original_bag
        async with pool.acquire() as conn, conn.transaction():
            await workshop.mirror(conn, 2, h.snapshot['2'])
        h.fail = True
        snapshot_before = deepcopy(h.snapshot)
        with pytest.raises(RuntimeError):
            await garden_routes.harvest(request, ids[5], {'deviceId': 'harvester', 'animalId': 1}, None)
        assert h.snapshot == snapshot_before
        assert await root.fetchval('SELECT state FROM garden_plots WHERE id=$1', ids[5]) == 'empty'
        assert await root.fetchval('SELECT keeper_points FROM users WHERE id=7') == 12
        h.fail = False
        async with pool.acquire() as conn, conn.transaction():
            await workshop.reconcile(conn, h.snapshot)
        assert h.snapshot['2']['inventory']['bag']['crop_berry'] == original_bag['crop_berry'] + 3
        results = await asyncio.gather(*(garden_routes.harvest(request, ids[5],
            {'deviceId': 'harvester', 'animalId': 1}, None) for _ in range(3)), return_exceptions=True)
        assert all(isinstance(r, HTTPException) and r.status_code == 409 for r in results)
    finally:
        if pool:
            await pool.close()
        await root.execute(f'DROP SCHEMA {schema} CASCADE')
        await root.close()


def test_eat_primary_resources(monkeypatch):
    from unittest.mock import AsyncMock
    from contextlib import asynccontextmanager
    @asynccontextmanager
    async def context():
        yield conn
    conn = SimpleNamespace(transaction=context)
    pool = SimpleNamespace(acquire=context)
    lock = asyncio.Lock()
    class Harness:
        snapshot = {'1': {'state': {'satiety': 90}, 'inventory': {'berry': 2, 'nut': 1, 'honey': 1, 'golden_acorn': 1}}}
        async def get_snapshot(self): return deepcopy(self.snapshot)
        async def save_snapshot(self, value):
            assert lock.locked()
            self.snapshot = deepcopy(value)
    h = Harness()
    r = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(harness=h, pool=pool,
        redis=SimpleNamespace(lock=lambda *a, **kw: lock))))
    monkeypatch.setattr(workshop, 'mirror', AsyncMock())
    monkeypatch.setattr(workshop, 'reconcile', AsyncMock())
    async def run():
        result = await routes.eat_resource(r, 1, {'deviceId':'eat-test','item':'berry'}, None)
        assert result['satiety'] == 96 and result['inventory']['berry'] == 1
        result = await routes.eat_resource(r, 1, {'deviceId':'eat-test','item':'honey'}, None)
        assert result['satiety'] == 100 and 'honey' not in result['inventory']
        before = deepcopy(h.snapshot)
        for item in ('golden_acorn','jam','wood','berry'):
            with pytest.raises(HTTPException):
                await routes.eat_resource(r, 1, {'deviceId':'eat-test','item':item}, None)
        assert h.snapshot == before
        h.snapshot['1']['state']['satiety'] = 10
        result = await routes.eat_resource(r, 1, {'deviceId':'eat-test','item':'nut'}, None)
        assert result['satiety'] == 16 and 'nut' not in result['inventory']
    asyncio.run(run())
