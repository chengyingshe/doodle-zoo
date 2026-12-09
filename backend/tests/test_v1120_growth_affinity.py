"""Lightweight rule tests; opt-in isolated PostgreSQL checks use ZOO_TEST_DATABASE_URL.

No production/default DATABASE_URL is ever read. DB tests create/drop only a
random schema in the explicitly provided disposable test database.
"""
import asyncio
from datetime import date, timedelta
import os
from pathlib import Path
import uuid

import pytest
from app.domain.growth import RULES, growth_fields, award_exp, prune_exp_events
from app.domain.affinity import (affinity_fields, affinity_gain, next_streak, visitor_key,
                          award_affinity, merge_device_affinity, read_affinity)

from conftest import BACKEND

DAY = date(2037, 1, 10)


@pytest.mark.parametrize('exp,level,remaining', [(0,1,50),(49,1,1),(50,2,150),
    (199,2,1),(200,3,250),(3000,8,200),(18049,19,1),(18050,20,0),(99999,20,0)])
def test_curve(exp, level, remaining):
    result = growth_fields(exp)
    assert (result['level'], result['expToNext']) == (level, remaining)


def test_growth_sources_and_shared_care_cap():
    assert RULES == {'forage': (3,15), 'social': (2,10), 'fed': (4,12),
        'pet': (1,5), 'soothe': (1,5), 'event': (5,10), 'signature': (1,3), 'schedule': (6,6)}


@pytest.mark.parametrize('points,label', [(0,'初次见面'),(9,'初次见面'),(10,'有点熟了'),
    (29,'有点熟了'),(30,'好朋友'),(69,'好朋友'),(70,'亲密伙伴'),(149,'亲密伙伴'),(150,'灵魂伴侣')])
def test_affinity_tiers(points, label):
    assert affinity_fields({'points': points})['label'] == label


def test_streak_and_idle_display():
    assert next_streak(None, 0, DAY) == 1
    assert next_streak(DAY, 3, DAY) == 3
    assert next_streak(DAY-timedelta(days=1), 2, DAY) == 3
    assert next_streak(DAY-timedelta(days=2), 9, DAY) == 1
    assert affinity_fields({'streak_days':9, 'last_interact_game_date':DAY-timedelta(days=2)}, DAY)['streak'] == 0


@pytest.mark.parametrize('action,normal,bonus', [('feed_main',3,4),('feed_supplement',1,1),
    ('pet',1,1),('soothe',2,3),('rate',1,1)])
def test_points_multiplier_then_cap(action, normal, bonus):
    assert affinity_gain(action,2,0) == normal
    assert affinity_gain(action,3,0) == bonus
    assert affinity_gain(action,3,5) == 1
    assert affinity_gain(action,3,6) == 0


def test_identity():
    assert visitor_key({'id':12}, 'ignored') == 'u:12'
    assert visitor_key(None, 'abc') == 'd:abc'
    with pytest.raises(ValueError): visitor_key()


def test_guest_identity_never_resolves_to_account():
    from app.domain.affinity import _identity
    class Connection:
        async def execute(self, sql, key):
            assert 'pg_advisory_xact_lock' in sql
            assert key == 'd:logged-out'
        async def fetchval(self, *args):
            pytest.fail('device identity must never look up an account alias')
    assert asyncio.run(_identity(Connection(), 'd:logged-out')) == 'd:logged-out'


def test_postgres_transactions_concurrency_and_merge():
    dsn = os.environ.get('ZOO_TEST_DATABASE_URL')
    if not dsn:
        pytest.skip('explicit disposable ZOO_TEST_DATABASE_URL not configured')
    async def run():
        import asyncpg
        schema = 'test_growth_' + uuid.uuid4().hex
        admin = await asyncpg.connect(dsn)
        pool = None
        try:
            await admin.execute(f'CREATE SCHEMA {schema}')
            await admin.execute(f'SET search_path TO {schema}')
            await admin.execute('''CREATE TABLE animals(id bigint PRIMARY KEY, created_at timestamptz NOT NULL DEFAULT now());
                CREATE TABLE relationships(a_id bigint,b_id bigint);
                -- Mirror production 006_generative_behaviors.sql.  The fixture has no
                -- world_events table, so event_id intentionally omits its FK here.
                CREATE TABLE animal_memories(
                    id bigserial PRIMARY KEY,
                    animal_id bigint NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
                    event_id bigint,
                    happened_at timestamptz NOT NULL DEFAULT now(),
                    importance integer NOT NULL DEFAULT 1 CHECK (importance BETWEEN 1 AND 10),
                    content text NOT NULL,
                    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
                    UNIQUE(animal_id,event_id)
                );
                INSERT INTO animals VALUES(1,now()-interval '1 day'),(2,now());''')
            for migration in ('015_growth.sql','016_affinity.sql'):
                await admin.execute((BACKEND/'alembic/versions/baseline_sql'/migration).read_text())
            assert await admin.fetchval('SELECT count(*) FROM exp_events WHERE source=\'backfill\'') == 2
            await admin.execute((BACKEND/'alembic/versions/baseline_sql'/'015_growth.sql').read_text())
            assert await admin.fetchval('SELECT count(*) FROM exp_events WHERE source=\'backfill\'') == 2
            await admin.execute('UPDATE animals SET exp=49,level=1 WHERE id=1')
            pool = await asyncpg.create_pool(dsn,min_size=1,max_size=6,server_settings={'search_path':schema})
            async def grow(source):
                async with pool.acquire() as conn:
                    return await award_exp(conn,1,source,DAY)
            results = await asyncio.gather(*(grow('pet' if i%2 else 'soothe') for i in range(30)))
            assert sum(r['awarded'] for r in results) == 5
            assert sum(r['levelup'] is not None for r in results) == 1
            assert await admin.fetchval('SELECT count(*) FROM animal_memories WHERE importance=4') == 1
            for source,(_,cap) in RULES.items():
                if source in ('pet','soothe'): continue
                results = await asyncio.gather(*(grow(source) for _ in range(20)))
                assert sum(r['awarded'] for r in results) == cap
            async def interact(key,action='feed_main',day=DAY):
                async with pool.acquire() as conn:
                    return await award_affinity(conn,key,1,action,day)
            results = await asyncio.gather(*(interact('d:guest') for _ in range(20)))
            assert sum(r['awarded'] for r in results) == 6
            await interact('u:7','pet')
            # Independent visitor streak reaches day three; multiplier floors 4.5.
            await interact('u:8','pet',DAY-timedelta(days=2))
            await interact('u:8','pet',DAY-timedelta(days=1))
            third = await interact('u:8','feed_main',DAY)
            assert (third['awarded'], third['streak']) == (4,3)
            assert (await interact('u:8','pet',DAY-timedelta(days=1)))['awarded'] == 0
            assert (await interact('u:8','pet',DAY+timedelta(days=2)))['streak'] == 1
            async with pool.acquire() as conn, conn.transaction():
                await merge_device_affinity(conn,7,'guest')
            async with pool.acquire() as conn:
                assert (await read_affinity(conn,'d:guest',1,DAY))['points'] == 0
                assert (await read_affinity(conn,'u:7',1,DAY))['points'] == 6
                assert await conn.fetchval("SELECT count(*) FROM visitor_affinity WHERE visitor_key='d:guest'") == 0
            # Logout/device-only requests must neither read nor mutate the account.
            assert (await interact('d:guest','pet'))['points'] == 1
            async with pool.acquire() as conn:
                assert (await read_affinity(conn,'u:7',1,DAY))['points'] == 6
                # Whole outer rollback must include counters, memory, and points.
                with pytest.raises(RuntimeError):
                    async with conn.transaction():
                        await award_affinity(conn,'u:7',1,'pet',DAY+timedelta(days=1))
                        await award_exp(conn,1,'fed',DAY+timedelta(days=1))
                        raise RuntimeError('rollback')
                assert (await read_affinity(conn,'u:7',1,DAY))['points'] == 6
                assert not await conn.fetchval('SELECT count(*) FROM exp_daily WHERE game_date=$1', DAY+timedelta(days=1))
                await prune_exp_events(conn)
        finally:
            if pool: await pool.close()
            await admin.execute(f'DROP SCHEMA {schema} CASCADE')
            await admin.close()
    asyncio.run(run())
