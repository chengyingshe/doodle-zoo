"""Interaction observation gates, including real PostgreSQL retention."""
import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.domain import interactions

from conftest import BACKEND

CLOCK = {'day': '2040-01-01', 'hhmm': '10:00'}


@pytest.mark.parametrize('key,options', interactions.TEMPLATES.items())
def test_templates_are_complete_and_stable(key, options):
    assert len(set(options)) >= 3
    for i in range(len(options)):
        row = {'template_key': f'{key}:{i}', 'params': {'food': '胡萝卜', 'item': '玩具',
               'amount': 2, 'golden_acorn': True}}
        first = interactions.render(row, '云朵', '飞飞')
        assert first == interactions.render(row, '云朵', '飞飞')
        assert '云朵' in first and '{' not in first
        assert not any(word in first for word in ('受伤', '死亡', '驱逐'))
        if key == 'craft_done':
            assert '金橡果' in first


@pytest.mark.parametrize('byproduct', [False, True])
def test_craft_done_observation_matches_workshop_result(byproduct):
    event = {'type': 'craft_done', 'animalId': 110, 'recipe': 'jam',
             'tier': 2, 'byproduct': byproduct}
    assert interactions.craft_observation(event, {'habitat': '草原'}) == {
        'event_type': 'craft_done', 'actor_id': 110, 'target_id': None,
        'habitat': '草原', 'affinity_delta': None,
        'params': {'item': '果酱', 'recipe': 'jam', 'tier': 2,
                   'golden_acorn': byproduct},
    }


def bare_harness(**attrs):
    from app.world.animal_harness import AnimalHarness
    h = AnimalHarness.__new__(AnimalHarness)
    vars(h).update(attrs)
    return h


def test_visit_and_groom_after_real_path_arrival(monkeypatch):
    from app.domain import workshop
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def acquire():
        yield SimpleNamespace(transaction=acquire)

    def own(activity):
        return {'tile': [10, 10], 'path': [[11, 10]], 'pathStartedAt': 1, 'intent': activity,
                'habitat': '草原'}

    async def run():
        snapshot = {'1': own('visit'), '2': own('groom'), '3': own('friend')}
        snapshot['3']['targetId'] = 1
        pool = SimpleNamespace(acquire=acquire, fetch=AsyncMock(return_value=[dict(id=i) for i in (1, 2, 3)]))
        h = bare_harness(pool=pool, redis=SimpleNamespace(lock=lambda *a, **k: asyncio.Lock()),
                         get_snapshot=AsyncMock(return_value=snapshot), save_snapshot=AsyncMock())
        h._movement = h._movement_adapter()
        h._reconcile = h._reconcile_versioned_mirror
        monkeypatch.setattr(workshop, 'reconcile', AsyncMock())
        persist = AsyncMock()
        monkeypatch.setattr(interactions, 'flush', persist)
        assert await h.advance_paths() == 0  # original return contract
        rows = persist.await_args.args[3]
        assert [(r['event_type'], r['actor_id'], r['target_id']) for r in rows] == [
            ('visit', 1, None), ('groom', 2, None), ('visit', 3, 1)]
        await h.advance_paths()
        assert persist.await_count == 1

    asyncio.run(run())


@pytest.mark.parametrize('kind,affinity,trust,expected', [('玩伴', .99, .99, 'play'), ('较劲', -.995, .001, 'confront')])
def test_observation_preserves_relationship_settlement(kind, affinity, trust, expected):
    async def compare():
        async def settle(enabled):
            sql = []

            async def fetchrow(query, *args):
                sql.append((query, args))
                if query.startswith('SELECT'):
                    return {'kind': kind, 'affinity': affinity, 'trust': trust}
                return {'affinity': min(1, max(-1, affinity + args[2])),
                        'trust': min(1, max(0, trust + args[3]))}

            h = bare_harness(pool=SimpleNamespace(fetchrow=fetchrow), write_event=AsyncMock())
            batch = [] if enabled else None
            await h.process_encounters({'1': {'tile': [10, 10], 'habitat': '草原'}, '2': {'tile': [11, 10]}}, batch)
            return sql, h.write_event.await_args, batch

        control, control_event, _ = await settle(False)
        candidate, event, rows = await settle(True)
        assert candidate == control and event == control_event
        [row] = rows
        assert row['event_type'] == expected and row['target_id'] == 2
        assert row['affinity_delta'] == pytest.approx((1 if expected == 'play' else -1) - affinity)

    asyncio.run(compare())


@pytest.mark.skipif(not os.getenv('WORKSHOP_TEST_DSN'), reason='requires isolated Postgres')
def test_migration_replay_retention_and_id_hash(workshop_dsn):
    import asyncpg

    async def run():
        conn = await asyncpg.connect(workshop_dsn)
        schema = 'v1140_observation_' + uuid4().hex
        try:
            await conn.set_type_codec('jsonb', encoder=json.dumps, decoder=json.loads, schema='pg_catalog')
            await conn.execute(f'CREATE SCHEMA {schema}; SET search_path TO {schema},pg_catalog')
            ddl = (BACKEND / 'alembic/versions/baseline_sql').joinpath('021_interaction_events.sql').read_text()
            await conn.execute(ddl)
            await conn.execute(ddl)
            row = interactions.observation('groom', 1, {'habitat': '林地'})
            await interactions.persist(conn, CLOCK, [row] * 1980)
            await interactions.persist(conn, CLOCK, [row] * 40)
            assert await conn.fetchval('SELECT min(id) FROM interaction_events') == 21
            assert await conn.fetchval('SELECT max(id) FROM interaction_events') == 2020
            assert await conn.fetchval('SELECT count(*) FROM interaction_events') == 2000
            assert await conn.fetchval("SELECT count(DISTINCT template_key) FROM interaction_events") == 3
            assert await conn.fetchval("SELECT count(*) FROM interaction_events WHERE template_key != event_type || ':' || ((hashint8(id)::bigint & 2147483647) % 3)") == 0
        finally:
            await conn.execute(f'DROP SCHEMA {schema} CASCADE')
            await conn.close()

    asyncio.run(run())


@pytest.mark.skipif(not os.getenv('WORKSHOP_TEST_DSN'), reason='requires isolated Postgres')
def test_real_crop_theft_then_harvest_gift(monkeypatch):
    from contextlib import asynccontextmanager
    from app.api import garden as garden_routes
    from app.domain import legacy
    from app.domain import planting
    from test_v1130_brief2_database import database, own

    async def run():
        async with database() as (db, _):
            await db.set_type_codec('jsonb', encoder=json.dumps, decoder=json.loads, schema='pg_catalog')
            await db.execute("ALTER TABLE animal_memories ADD COLUMN IF NOT EXISTS metadata jsonb; ALTER TABLE users ADD COLUMN IF NOT EXISTS tasks jsonb, ADD COLUMN IF NOT EXISTS pick_count integer DEFAULT 0; ALTER TABLE animals ADD COLUMN IF NOT EXISTS birth_status text DEFAULT 'born', ADD COLUMN IF NOT EXISTS habitat text, ADD COLUMN IF NOT EXISTS species text, ADD COLUMN IF NOT EXISTS species_label text")
            await db.execute((BACKEND / 'alembic/versions/baseline_sql').joinpath('021_interaction_events.sql').read_text())
            from datetime import date, timedelta
            day = date.fromisoformat(CLOCK['day'])
            plot = await db.fetchval("SELECT min(id) FROM garden_plots WHERE region='meadow'")
            await planting.plant(db, plot, 'carrot', 'u:7', day - timedelta(days=3))
            await planting.advance_growth(db, day)

            @asynccontextmanager
            async def acquire():
                yield db

            pool = SimpleNamespace(acquire=acquire, fetch=db.fetch)
            snapshot = {'1': {**own(), 'habitat': '草原', 'forageTarget': f'garden:{plot}'}}
            redis = SimpleNamespace(lock=lambda *a, **k: asyncio.Lock(), exists=AsyncMock(return_value=False), publish=AsyncMock())
            h = bare_harness(pool=pool, redis=redis, write_event=AsyncMock(),
                             save_snapshot=AsyncMock(), get_snapshot=AsyncMock(return_value=snapshot))
            batch = []
            await h.complete_activity((1, snapshot['1'], {}), 'forage', batch)
            await interactions.persist(pool, CLOCK, batch)
            assert await db.fetchval('SELECT remaining FROM garden_plots WHERE id=$1', plot) == 1
            assert await db.fetchval('SELECT count(*) FROM animal_memories') == 1
            assert await db.fetchval("SELECT params->>'plot_id' FROM interaction_events WHERE event_type='steal_crop'") == str(plot)
            monkeypatch.setattr(legacy, '_user_state', AsyncMock())
            monkeypatch.setattr('app.world.animal_harness.game_date', lambda: day)
            monkeypatch.setattr('app.world.animal_harness.game_time', lambda: CLOCK)
            request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(harness=h, pool=pool, redis=redis)))
            result = await garden_routes.harvest(request, plot, {}, {'id': 7})
            assert result['recipient_animal_id'] == 1 and result['amount'] == 1
            [row] = await db.fetch("SELECT * FROM interaction_events WHERE event_type='harvest_gift'")
            assert row['actor_id'] == 1 and row['params']['amount'] == 1
            assert 'nickname' not in row['params'] and 'visitorKey' not in row['params']

    asyncio.run(run())


@pytest.mark.skipif(not os.getenv('WORKSHOP_TEST_DSN'), reason='requires isolated Postgres')
@pytest.mark.parametrize('recipe,tier,location,reserved,byproduct', [
    ('jam', 2, 'bag', {'berry': 3}, False),
    ('star_candy', 3, 'collection', {'honey_jar': 1, 'jam': 1}, True),
], ids=['tier2-bag', 'tier3-golden-acorn'])
def test_craft_done_observes_real_completion(recipe, tier, location, reserved, byproduct, monkeypatch):
    from app.domain import workshop
    from test_v1130_brief2_database import database, own

    # Exercise the real pity logic deterministically: a tier-3 craft at 15 misses hits.
    monkeypatch.setattr(workshop, 'roll_byproduct', lambda rng=None: False)

    async def complete(batch):
        async with database() as (db, pool):
            animal = own({'wood': 2})
            animal.update(habitat='草原', craftPity=15, crafting={
                'craft_id': 'observation-test-job', 'recipe': recipe, 'progress': 1,
                'state': 'crafting', 'station': 0, 'startedAt': 1000, 'reserved': reserved,
            })
            async with pool.acquire() as conn, conn.transaction():
                await workshop.mirror(conn, 1, animal)
            h = SimpleNamespace(pool=pool, _workshop_events=[])
            assert await workshop._complete(h, 1, animal, CLOCK, 2000, observations=batch)
            assert animal['crafting'] is None
            assert animal['inventory'][location][recipe] == 1
            assert animal['inventory']['collection'].get('golden_acorn', 0) == int(byproduct)
            items = await db.fetch('''SELECT location,item_key,qty FROM animal_inventory
                                      WHERE animal_id=1 ORDER BY location,item_key''')
            log = await db.fetch('SELECT recipe_key,status,byproduct FROM craft_log WHERE animal_id=1')
            assert (location, recipe, 1) in list(map(tuple, items))
            assert list(map(tuple, log)) == [(recipe, 'done', byproduct)]
            return animal, h._workshop_events, items, log

    async def compare():
        batch = []
        observed = await complete(batch)
        assert observed == await complete(None)
        [event] = [e for e in observed[1] if e['type'] == 'craft_done']
        assert (event['animalId'], event['recipe'], event['item'], event['byproduct']) == (1, recipe, recipe, byproduct)
        [row] = batch
        assert row['event_type'] == event['type'] and row['actor_id'] == event['animalId']
        assert row['params'] == {
            'recipe': event['recipe'], 'tier': tier,
            'item': workshop.ITEMS[event['item']]['label'], 'golden_acorn': event['byproduct'],
        }

    asyncio.run(compare())


@pytest.mark.skipif(not os.getenv('WORKSHOP_TEST_DSN'), reason='requires isolated Postgres')
def test_help_gather_flushes_only_on_success(monkeypatch):
    from contextlib import asynccontextmanager
    from datetime import date
    from fastapi import HTTPException
    from app.api import workshop as workshop_routes
    from app.world import animal_harness as harness
    from app.domain import workshop
    from test_v1130_brief2_database import database, own

    async def run():
        async with database() as (db, _):
            await db.set_type_codec('jsonb', encoder=json.dumps, decoder=json.loads, schema='pg_catalog')
            await db.execute('''ALTER TABLE animals ADD COLUMN birth_status text DEFAULT 'born',
                ADD COLUMN habitat text, ADD COLUMN species text, ADD COLUMN species_label text''')
            migrations = BACKEND / 'alembic/versions/baseline_sql'
            for name in ('016_affinity.sql', '021_interaction_events.sql'):
                await db.execute((migrations / name).read_text())

            @asynccontextmanager
            async def acquire():
                yield db

            pool = SimpleNamespace(acquire=acquire, fetch=db.fetch)
            lock = asyncio.Lock()
            redis = SimpleNamespace(lock=lambda *a, **k: lock, get=AsyncMock(return_value=None),
                                    publish=AsyncMock())
            snapshot = {'1': {**own(), 'habitat': '林地'}}
            h = SimpleNamespace(get_snapshot=AsyncMock(return_value=snapshot), save_snapshot=AsyncMock())
            request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(harness=h, pool=pool, redis=redis)))
            monkeypatch.setattr(workshop_routes, 'business_date', lambda: date(2026, 12, 6))
            monkeypatch.setattr(harness, 'game_date', lambda: date.fromisoformat(CLOCK['day']))
            monkeypatch.setattr(harness, 'game_time', lambda: CLOCK)

            body = {'deviceId': 'observation-test-device'}
            result = await workshop_routes.help_gather(request, 1, body, None)
            assert (result['item'], result['amount'], result['bag']) == ('berry', 1, {'berry': 1})
            query = 'SELECT id,event_type,actor_id,params FROM interaction_events ORDER BY id'
            [row] = await db.fetch(query)
            assert (row['event_type'], row['actor_id'], row['params']) == (
                'help_gather', 1, {'item': workshop.ITEMS['berry']['label'], 'item_key': 'berry'})
            redis.publish.assert_awaited_once()
            channel, payload = redis.publish.await_args.args
            assert channel == 'world:events'
            published = json.loads(payload)
            assert published['type'] == 'interaction_batch'
            [event] = published['events']
            assert (event['id'], event['event_type'], event['params']) == (row['id'], 'help_gather', row['params'])

            with pytest.raises(HTTPException) as duplicate:
                await workshop_routes.help_gather(request, 1, body, None)
            assert duplicate.value.status_code == 409
            assert duplicate.value.detail['code'] == 'helped_today'
            assert await db.fetch(query) == [row]
            redis.publish.assert_awaited_once()

    asyncio.run(run())


def test_public_routes_and_named_sse(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app import main
    from app.api import interactions as interaction_routes, world as world_routes
    from datetime import date, datetime, timezone

    def row(i):
        return {**interactions.observation('play', 1, {'habitat': '草原'}, target=2),
            'id': i, 'actor_type':'animal', 'actor_name':'云朵', 'target_name':'飞飞',
            'actor_species':'custom', 'target_species':'custom', 'actor_species_label':'羊驼',
            'target_species_label':'鸵鸟', 'actor_habitat':'草原','target_habitat':'草原',
            'created_at':datetime.now(timezone.utc), 'game_day':date(2040,1,1),
            'game_hhmm':'10:00','template_key':'play:0'}

    async def fetch(query, before, count, *args):
        return [row(i) for i in (4,3,2,1) if i<before][:count]

    app=FastAPI(); app.include_router(interaction_routes.router)
    app.state.pool=SimpleNamespace(fetch=fetch,fetchval=AsyncMock(return_value=None))
    client=TestClient(app)
    first=client.get('/api/world/interactions?limit=2').json()
    assert [r['id'] for r in first['events']]==[4,3] and first['next_before_id']==3
    second=client.get('/api/world/interactions?limit=2&before_id=3').json()
    assert [r['id'] for r in second['events']]==[2,1] and second['next_before_id'] is None
    assert first['events'][0]['target']['name']=='飞飞'
    assert client.get('/api/animals/99/friends').status_code==404
    assert client.get('/api/world/interactions?limit=101').status_code==422

    async def read_stream():
        pub=SimpleNamespace(subscribe=AsyncMock(),unsubscribe=AsyncMock(),aclose=AsyncMock(),get_message=AsyncMock(
            side_effect=[{'data':json.dumps({'type':'interaction_batch','events':[first['events'][0]]})},
                         {'data':'{"action":"drink"}'}]))
        monkeypatch.setattr(main.app.state,'redis',SimpleNamespace(pubsub=lambda: pub),raising=False)
        req=SimpleNamespace(app=main.app, is_disconnected=AsyncMock(side_effect=[False,False,True]))
        response=await world_routes.stream(req)
        frames=[frame async for frame in response.body_iterator]
        assert frames[0].startswith('event: interaction\nid: 4\ndata: ')
        assert frames[1]=='data: {"action":"drink"}\n\n'
        pub.aclose.assert_awaited_once()

    asyncio.run(read_stream())
