"""Differential workshop persistence gates on disposable Postgres schemas."""
import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path
import json
import uuid
from types import SimpleNamespace

import pytest
from app.domain import workshop as w
from app.domain import planting
from test_v1130_brief2_database import DAY, database, own, pytestmark


async def legacy_mirror(conn, aid, own):
    """Frozen f8cea05 reference; deliberately retain per-item round trips."""
    w.inventory(own)
    version = await conn.fetchval('''INSERT INTO animal_inventory_version(animal_id,version,crafting,pity,mood_day)
      VALUES($1,$2,$3::jsonb,$4,$5) ON CONFLICT(animal_id) DO UPDATE SET
      version=GREATEST(animal_inventory_version.version,$2-1)+1,
      crafting=EXCLUDED.crafting,pity=EXCLUDED.pity,mood_day=EXCLUDED.mood_day RETURNING version''',
      aid, own['inventory']['version']+1, json.dumps(own.get('crafting')), own.get('craftPity', 0), own.get('workshopMoodDay'))
    await conn.execute('DELETE FROM animal_inventory WHERE animal_id=$1', aid)
    for location in ('bag', 'collection'):
        for key, qty in own['inventory'][location].items():
            if qty > 0:
                await conn.execute('''INSERT INTO animal_inventory(animal_id,item_key,qty,location,version)
                  VALUES($1,$2,$3,$4,$5)''', aid, key, qty, location, version)
    own['inventory']['version'] = version


async def observe(db):
    # Audit order is the order of serial IDs. Wall-clock-generated timestamps
    # are asserted within each run (same transaction timestamp, see below).
    items = await db.fetch('SELECT animal_id,item_key,qty,location,version FROM animal_inventory ORDER BY ctid')
    versions = await db.fetch('SELECT * FROM animal_inventory_version ORDER BY animal_id')
    logs = await db.fetch('SELECT craft_id,animal_id,recipe_key,started_at,status,byproduct FROM craft_log ORDER BY id')
    return [list(map(dict, rows)) for rows in (items, versions, logs)]


class InjectedCrash(Exception):
    pass


@pytest.mark.parametrize('point', ['before_commit', 'after_commit', 'before_publish', 'after_publish'])
def test_batch_crash_equivalence(point, monkeypatch):
    batch = w.mirror

    async def run(mirror):
        monkeypatch.setattr(w, 'mirror', mirror)
        monkeypatch.setattr(w, 'roll_byproduct', lambda rng=None: False)
        async with database() as (db, pool):
            snapshot = {'1': own({'berry': 4, 'wood': 2})}
            animal = snapshot['1']
            animal['craftPity'] = 15
            animal['inventory']['collection'] = {'moonstone': 2}
            animal['crafting'] = dict(craft_id='fixed-job', recipe='star_candy', progress=1,
                                      state='crafting', station=0, startedAt=1000,
                                      reserved={'jam': 1, 'honey_jar': 1})
            async with pool.acquire() as conn, conn.transaction():
                await w.mirror(conn, 1, animal)
            # Model the atomic snapshot transport with a serialized boundary:
            # no in-memory references survive either publication or restart.
            published = json.dumps(snapshot)
            lock = asyncio.Lock()

            @asynccontextmanager
            async def transaction(conn):
                async with conn.transaction():
                    yield
                    assert await conn.fetchval('SELECT bool_and(updated_at=transaction_timestamp()) FROM animal_inventory')
                    if point == 'before_commit':
                        raise InjectedCrash
                if point == 'after_commit':
                    raise InjectedCrash

            @asynccontextmanager
            async def acquire():
                async with pool.acquire() as conn:
                    class Boundary:
                        def __getattr__(self, name):
                            return getattr(conn, name)

                        def transaction(self):
                            return conn.transaction() if conn.is_in_transaction() else transaction(conn)
                    yield Boundary()

            async def publish(changed):
                nonlocal published
                if point == 'before_publish':
                    raise InjectedCrash
                published = json.dumps(changed)
                if point == 'after_publish':
                    raise InjectedCrash

            async with lock:
                with pytest.raises(InjectedCrash):
                    crashing = SimpleNamespace(pool=SimpleNamespace(acquire=acquire), _workshop_events=[])
                    await w._complete(crashing, 1, animal, {'day': DAY.isoformat()}, 2000)
                    await publish(snapshot)
                at_crash = await observe(db)
                before = json.loads(published)
                assert at_crash[1][0]['version'] == (1 if point == 'before_commit' else 2)
                assert len(at_crash[2]) == (0 if point == 'before_commit' else 1)
                assert before['1']['inventory']['version'] == (2 if point == 'after_publish' else 1)
                recovered = json.loads(published)
                async with pool.acquire() as conn, conn.transaction():
                    await w.reconcile(conn, recovered)
                restarted = SimpleNamespace(pool=pool, _workshop_events=[])
                await w.recover(restarted, recovered, {'day': DAY.isoformat()}, 2000)
                after = await observe(db)
                assert recovered['1']['inventory'] == {
                    'bag': {'berry': 4, 'wood': 2}, 'collection': {'moonstone': 2, 'star_candy': 1, 'golden_acorn': 1},
                    'version': 2,
                }
                assert recovered['1']['crafting'] is None and recovered['1']['craftPity'] == 0
                assert [row['craft_id'] for row in after[2]] == ['fixed-job']
                assert all(row['version'] == 2 for row in after[0])
                return at_crash, before, after, json.loads(json.dumps(recovered)), restarted._workshop_events

    async def compare():
        legacy, candidate = await run(legacy_mirror), await run(batch)
        assert legacy == candidate
        if directory := os.getenv("BATCH_PROOF_EVIDENCE"):
            (Path(directory) / f"{point}.json").write_text(
                json.dumps({"point": point, "legacy": legacy, "candidate": candidate, "equal": True}, default=str, indent=2))
    asyncio.run(compare())


def test_batch_mixed_same_tick_equivalence(monkeypatch):
    batch = w.mirror

    async def run(mirror):
        monkeypatch.setattr(w, 'mirror', mirror)
        monkeypatch.setattr(w.random, 'randint', lambda *args: 1)
        monkeypatch.setattr(w.uuid, 'uuid4', uuid.uuid4)
        async with database() as (db, pool):
            # UUID for the job only, not for the database helper's schema name.
            monkeypatch.setattr(w, 'uuid', SimpleNamespace(uuid4=lambda: uuid.UUID(int=1)))
            plot = await db.fetchval("SELECT id FROM garden_plots WHERE region='meadow' ORDER BY id LIMIT 1")
            await planting.plant(db, plot, 'apple', 'u:7', DAY)
            await db.execute("UPDATE garden_plots SET state='ready', remaining=3 WHERE id=$1", plot)
            tile = list(w.CONFIG['workshop']['tile'])
            gatherer, crafter = own(), own({'berry': 3, 'jam': 1})
            gatherer.update(sector='forest', tile=tile, pos=tile, path=[], resourceTarget='berry-test', targetRecipe='jam')
            crafter.update(tile=tile, pos=tile, path=[], intent='craft', targetRecipe='jam')
            source = [dict(id='berry-test', item='berry', sector='forest', tile=tile, stock=5, reserved=1, reservations=['1'])]
            day = {'day': DAY.isoformat()}
            for animal in (gatherer, crafter):
                animal['workshopMoodDay'] = day['day']
            published = json.dumps({'1': gatherer, '2': crafter})
            lock = asyncio.Lock()
            order = []

            async def act(name):
                nonlocal published
                async with lock:
                    order.append(name)
                    snap = json.loads(published)
                    before = {aid: animal['inventory']['version'] for aid, animal in snap.items()}
                    h = SimpleNamespace(pool=pool, interval=10, _workshop_events=[], _workshop_snapshot=snap)
                    if name == 'gather':
                        assert await w.tick(h, 1, snap['1'], {'sector': 'forest'}, 'gather', day, source, now=1000)
                        aid = '1'
                    elif name == 'craft':
                        assert await w.tick(h, 2, snap['2'], {'sector': 'grassland'}, 'craft', day, source, now=1000)
                        aid = '2'
                    elif name == 'harvest':
                        async with pool.acquire() as conn:
                            result = await planting.harvest(conn, plot, 'd:batch', snapshot=snap)
                        assert result['recipient_animal_id'] == 2 and result['qty'] == 3
                        aid = '2'
                    else:
                        assert await w.consume(h, 2, snap['2'], 2)
                        aid = '2'
                    assert {k: a['inventory']['version'] for k, a in snap.items()} == {
                        k: v + (k == aid) for k, v in before.items()}
                    published = json.dumps(snap)

            # Ensure all four tasks contend on the same lock before releasing it.
            async with lock:
                tasks = [asyncio.create_task(act(n)) for n in ('gather', 'craft', 'harvest', 'consume')]
                await asyncio.sleep(0)
                assert not any(task.done() for task in tasks)
            await asyncio.gather(*tasks)
            assert order == ['gather', 'craft', 'harvest', 'consume']
            snap = json.loads(published)
            assert snap['1']['inventory']['bag'] == {'berry': 1}
            assert snap['2']['inventory']['bag'] == {planting.CROPS['apple']['item_key']: 3}
            assert snap['2']['crafting']['reserved'] == {'berry': 3}
            assert await db.fetchval('SELECT count(*) FROM animal_memories') == 2
            assert await db.fetchval('SELECT sum(gathered) FROM gather_stats_daily') == 1
            return snap, await observe(db), source

    async def compare():
        assert await run(legacy_mirror) == await run(batch)
    asyncio.run(compare())
