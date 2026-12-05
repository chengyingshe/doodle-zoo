"""Interaction observation gates, including real PostgreSQL retention."""
import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app import interactions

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


def bare_harness(**attrs):
    from app.harness import AnimalHarness
    h = AnimalHarness.__new__(AnimalHarness)
    vars(h).update(attrs)
    return h


def test_visit_and_groom_after_real_path_arrival(monkeypatch):
    from app import workshop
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
def test_migration_replay_retention_and_id_hash():
    import asyncpg

    async def run():
        conn = await asyncpg.connect(os.environ['WORKSHOP_TEST_DSN'])
        schema = 'v1140_observation_' + uuid4().hex
        try:
            await conn.set_type_codec('jsonb', encoder=json.dumps, decoder=json.loads, schema='pg_catalog')
            await conn.execute(f'CREATE SCHEMA {schema}; SET search_path TO {schema},pg_catalog')
            ddl = Path(__file__).with_name('migrations').joinpath('021_interaction_events.sql').read_text()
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
    from app import garden_routes, legacy, planting
    from test_v1130_brief2_database import database, own

    async def run():
        async with database() as (db, _):
            await db.set_type_codec('jsonb', encoder=json.dumps, decoder=json.loads, schema='pg_catalog')
            await db.execute("ALTER TABLE animal_memories ADD COLUMN metadata jsonb; ALTER TABLE users ADD COLUMN tasks jsonb; ALTER TABLE animals ADD COLUMN birth_status text DEFAULT 'born', ADD COLUMN habitat text, ADD COLUMN species text, ADD COLUMN species_label text")
            await db.execute(Path(__file__).with_name('migrations').joinpath('021_interaction_events.sql').read_text())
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
            await h.complete_activity(1, snapshot['1'], 'forage', {}, batch)
            await interactions.persist(pool, CLOCK, batch)
            assert await db.fetchval('SELECT remaining FROM garden_plots WHERE id=$1', plot) == 1
            assert await db.fetchval('SELECT count(*) FROM animal_memories') == 1
            assert await db.fetchval("SELECT params->>'plot_id' FROM interaction_events WHERE event_type='steal_crop'") == str(plot)
            monkeypatch.setattr(legacy, '_user_state', AsyncMock())
            monkeypatch.setattr('app.harness.game_date', lambda: day)
            monkeypatch.setattr('app.harness.game_time', lambda: CLOCK)
            request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(harness=h, pool=pool, redis=redis)))
            result = await garden_routes.harvest(request, plot, {}, {'id': 7})
            assert result['recipient_animal_id'] == 1 and result['amount'] == 1
            [row] = await db.fetch("SELECT * FROM interaction_events WHERE event_type='harvest_gift'")
            assert row['actor_id'] == 1 and row['params']['amount'] == 1
            assert 'nickname' not in row['params'] and 'visitorKey' not in row['params']

    asyncio.run(run())
