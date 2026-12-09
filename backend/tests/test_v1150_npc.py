"""NPC gates: use the disposable integration Postgres DSN, never production."""
import asyncio
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from conftest import BACKEND

try:
    import agentscope.agent
except ImportError:
    import sys, types
    pkg=types.ModuleType('agentscope');pkg.__path__=[];sys.modules['agentscope']=pkg
    for mod,sym in (('agent','Agent'),('credential','OpenAICredential'),('formatter','OpenAIMultiAgentFormatter'),('model','OpenAIChatModel'),('state','AgentState')):
        m=types.ModuleType('agentscope.'+mod);setattr(m,sym,type(sym,(),{}));sys.modules['agentscope.'+mod]=m
from app.api import npc as npc_routes
from app.api import interactions as interaction_routes
from app.domain import npc
from app.domain.npc import director
from app.domain import interactions

CLOCK = {'day':'2040-01-01','hhmm':'08:10'}


@asynccontextmanager
async def database():
    import asyncpg
    dsn = os.getenv('WORKSHOP_TEST_DSN')
    if not dsn:
        pytest.skip('requires isolated Postgres')
    conn = await asyncpg.connect(dsn)
    schema = 'npc1150_' + uuid4().hex
    try:
        await conn.execute(f'CREATE SCHEMA {schema}; SET search_path TO {schema},pg_catalog')
        await conn.set_type_codec('jsonb', encoder=json.dumps, decoder=json.loads, schema='pg_catalog')
        await conn.execute('''CREATE TABLE animals(id bigint primary key,name text,species text,species_label text,
             habitat text,birth_status text DEFAULT 'born');
          CREATE TABLE sources(id text primary key,stock int,updated_at bigint);
          CREATE TABLE trees(id text primary key,apples int,updated_at bigint)''')
        for name in ('021_interaction_events.sql', '022_npc.sql'):
            await conn.execute((BACKEND / 'alembic/versions/baseline_sql').joinpath(name).read_text())
        @asynccontextmanager
        async def acquire():
            yield conn
        yield conn, SimpleNamespace(acquire=acquire,execute=conn.execute,fetch=conn.fetch,fetchrow=conn.fetchrow)
    finally:
        await conn.execute(f'DROP SCHEMA IF EXISTS {schema} CASCADE')
        await conn.close()


def test_patrol_stock_diet_cooldown_limits_and_feed(monkeypatch):
    async def run():
        async with database() as (db,pool):
            await db.execute("INSERT INTO animals VALUES (42,'小团','panda','熊猫','竹林','born'), (43,'小圆','cat','猫','林地','born')")
            await db.execute("INSERT INTO sources VALUES('bamboo-grove',1,0),('apple-tree',5,0)")
            monkeypatch.setattr(npc, '_ensure_and_refresh_sources', AsyncMock())
            sim = SimpleNamespace(pool=pool)
            animals = {42:dict(name='小团',species='panda',habitat='竹林'),43:dict(name='小圆',species='cat',habitat='林地')}
            snapshot = {str(i):{'state':dict(satiety=satiety,energy=20,mood=40,vigilance=10)} for i,satiety in ((42,9),(43,2))}
            [row] = await npc.patrol(sim,CLOCK,snapshot,animals)
            assert row['actor_type']=='npc' and row['target_id']==42 and row['params']['food_id']=='bamboo'
            assert snapshot['42']['state'] == dict(satiety=39,energy=20,mood=48,vigilance=5)
            assert await db.fetchval("SELECT stock FROM sources WHERE id='bamboo-grove'")==0
            assert await db.fetchval("SELECT stock FROM sources WHERE id='apple-tree'")==5
            assert await npc.patrol(SimpleNamespace(pool=pool),CLOCK,snapshot,animals)==[]
            assert await npc.patrol(sim,{**CLOCK,'hhmm':'15:10'},snapshot,animals)==[]
            rows = []
            for hhmm in ('10:10','17:10','17:11'):
                rows.extend(await npc.patrol(sim,{**CLOCK,'hhmm':hhmm},snapshot,animals))
            assert {r['target_id'] for r in rows}=={42,43} and len(rows)==2
            assert snapshot['42']['state']['mood']==56 and snapshot['43']['state']['mood']==48
            last=rows[-1]['target_id']; snapshot={str(last):snapshot[str(last)]}
            assert await npc.patrol(sim,{'day':'2040-01-02','hhmm':'10:10'},snapshot,animals)==[]
            page = await interaction_routes.page(pool,10,2**63-1)
            assert len(page['events'])==3 and any('竹子' in e['text'] for e in page['events'])
            animal = await interaction_routes.page(pool,10,2**63-1,42)
            assert len(animal['events'])==2
            await interactions.persist(db,CLOCK,[npc.note('director_briefing','director',text='大家早上好。',fallback=True)],strict=True)
            import app.world.animal_harness as module
            monkeypatch.setattr(module,'game_date',lambda:date.fromisoformat(CLOCK['day']))
            request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(pool=pool)))
            pinned=await interaction_routes.world(request,1,2**63-1)
            assert pinned['briefing']['actor']['name']=='园长'
    asyncio.run(run())


def test_budgets_fallback_and_audit(monkeypatch):
    monkeypatch.setattr(director, 'settings', lambda: ('relay','secret','model'))
    async def relay(*args):
        yield '早上好。园里是晴天。', {'prompt_tokens':10,'completion_tokens':9}
    monkeypatch.setattr(director, 'relay', relay)
    async def run():
        async with database() as (db,pool):
            async def ask(kind,key=None,*,cycle=None):
                prompts = [{'role':'user', 'content':'private synthetic dialogue marker'}]
                return [item async for item in director.answer(pool,kind,prompts,'模板',key,cycle=cycle)]
            day = date(2040, 1, 1)
            for n in range(12):
                assert await ask('briefing', cycle=day+timedelta(days=n)) == [('早上好。园里是晴天。',False,None)]
                if n == 0:
                    assert await ask('briefing', cycle=day) == [('模板',True,'budget')]
                    await db.execute("UPDATE npc_ai_quota SET real_day=real_day-1 WHERE scope LIKE 'cycle:%'")
                    assert await ask('briefing', cycle=day) == [('模板',True,'budget')]
            assert await ask('briefing', cycle=day+timedelta(days=12)) == [('模板',True,'budget')]
            async def broken(*args):
                yield None, {'prompt_tokens':4}
                raise ValueError('secret upstream detail')
            monkeypatch.setattr(director,'relay',broken)
            assert await ask('comment') == [('模板',True,'failure')]
            async def slow(*args):
                await asyncio.sleep(1)
                yield '迟到',None
            monkeypatch.setattr(director,'relay',slow)
            monkeypatch.setattr(director,'TIMEOUT',.01)
            assert await ask('comment') == [('模板',True,'timeout')]
            async def non_2xx(*args):
                import httpx
                request = httpx.Request('POST','https://llm.invalid')
                httpx.Response(503, request=request).raise_for_status()
                yield  # async generator
            monkeypatch.setattr(director,'relay',non_2xx)
            assert await ask('comment') == [('模板',True,'failure')]
            for _ in range(3): assert await director.reserve(pool,'comment')
            assert not await director.reserve(pool,'comment')
            for _ in range(40): assert await director.reserve(pool,'chat','same')
            assert not await director.reserve(pool,'chat','same')
            assert await db.fetchval("SELECT used FROM npc_ai_quota WHERE scope='chat'")==40
            for i in range(260): assert await director.reserve(pool,'chat',str(i))
            assert not await director.reserve(pool,'chat','fresh')
            assert await db.fetchval("SELECT count(*) FROM npc_ai_audit WHERE reason='ok' AND completion_tokens=9 AND NOT fallback")==12
            assert await db.fetchval("SELECT count(*) FROM npc_ai_audit WHERE reason IN ('timeout','failure','budget') AND fallback")==6
            audit = await db.fetch("SELECT to_jsonb(a)::text FROM npc_ai_audit a")
            assert all('private synthetic dialogue marker' not in row[0] and 'secret upstream detail' not in row[0] for row in audit)
            assert {r['kind'] for r in await director.usage_today(pool)}=={'briefing','comment','chat'}
    asyncio.run(run())


def test_admin_overview_returns_director_usage(monkeypatch):
    from httpx import ASGITransport, AsyncClient
    from app.domain.accounts import create_token
    from app.main import app

    path = '/api/v1/admin/overview'
    monkeypatch.setenv('JWT_SECRET', 'test-only-admin-overview-signing-key')

    async def run():
        async with database() as (db, pool), db.transaction():
            await db.execute('''CREATE TABLE users(id bigint PRIMARY KEY, role text, is_active boolean,
                    created_at timestamptz DEFAULT now());
                ALTER TABLE animals ADD COLUMN guest_created boolean, ADD COLUMN owner_user_id bigint;
                INSERT INTO users(id, role, is_active) VALUES (1, 'admin', true), (2, 'user', true);
                INSERT INTO animals(id, guest_created, owner_user_id) VALUES
                    (1, true, NULL), (2, true, 2), (3, false, NULL);
                INSERT INTO npc_ai_audit(started_at, kind, attempted, prompt_tokens, completion_tokens, fallback, reason)
                VALUES (now(), 'briefing', true, 10, 5, false, 'ok'),
                       (now(), 'briefing', false, NULL, NULL, true, 'budget');''')
            monkeypatch.setattr(app.state, 'pool', pool, raising=False)
            headers = {'Authorization': f"Bearer {create_token({'id': 1, 'role': 'admin'})}"}
            async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
                response = await client.get(path, headers=headers)
                assert (await client.get(path)).status_code == 401
            assert response.status_code == 200, response.text
            payload = response.json()
            print(f'GET {path}: status={response.status_code}; body={response.text}')
            assert payload['director_usage'] == [dict(kind='briefing', calls=1, fallbacks=1,
                prompt_tokens=10, completion_tokens=5, usage_unknown=0)]
            assert {key: payload[key] for key in ('users_total', 'animals_total', 'today_new_users',
                'unclaimed_guest_animals')} == dict(users_total=2, animals_total=3,
                today_new_users=2, unclaimed_guest_animals=1)

    asyncio.run(run())


def test_summary_public_only_and_marker_route():
    async def run():
        @asynccontextmanager
        async def acquire():
            async def fetch(sql,*args):
                if 'FROM animals' in sql:
                    return [dict(id=1,name='游客@example.invalid',species_label='猫',habitat='林地',
                        created_at=datetime(2026,1,1,tzinfo=timezone.utc),visitor_key='private-key',email='private@example.invalid')]
                return []
            yield SimpleNamespace(fetch=fetch)
        summary = await director.summary(SimpleNamespace(acquire=acquire),{'1':{'state':{'mood':51, 'email':'secret'},'deviceId':'secret'}},date(2026,1,1),'06:00',{})
        dump=json.dumps(summary)
        assert all(key not in dump for key in ('private','secret','@','visitor_key','deviceId'))
        assert summary['animals'][0]['mood']==51
    asyncio.run(run())
    assert [m['role'] for m in npc.markers('07:00')]==['director','keeper','vet']
    for hhmm in ('07:00', '12:00', '17:00', '22:00'):
        tiles = [tuple(m['tile']) for m in npc.markers(hhmm)]
        assert len(tiles) == len(set(tiles)) == 3
        for i in range(3):
            for j in range(i + 1, 3):
                assert max(abs(tiles[i][0] - tiles[j][0]), abs(tiles[i][1] - tiles[j][1])) >= 8
    assert all(a['tile']!=b['tile'] for a,b in zip(npc.markers('08:00'),npc.markers('17:00')))


def test_chat_rate_limit_uses_socket_identity(monkeypatch):
    from fastapi import FastAPI
    from httpx import AsyncClient, ASGITransport
    async def run():
        app=FastAPI();app.include_router(npc_routes.router)
        app.state.redis=SimpleNamespace(eval=AsyncMock(return_value=0))
        async with AsyncClient(transport=ASGITransport(app=app,client=('192.0.2.5',1234)),base_url='http://test') as client:
            for spoof in ('192.0.2.6','192.0.2.7'):
                result=await client.post('/api/world/npcs/director/chat',headers={'X-Forwarded-For':spoof},json={'messages':[{'role':'user','content':'你好'}]})
                assert result.status_code==429 and '太频繁' in result.text and '[DONE]' in result.text
            keys = [c.args[2] for c in app.state.redis.eval.await_args_list]
            assert keys[0]==keys[1] and '192.0.2.5' not in keys[0]
            assert (await client.post('/api/world/npcs/director/chat',json={'messages':[{'role':'system','content':'no'}]})).status_code==422
    asyncio.run(run())
