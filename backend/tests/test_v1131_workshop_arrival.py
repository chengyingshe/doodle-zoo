"""Production decision/movement cadence at the workshop handoff."""
import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.world import animal_harness as hm
from app.domain import workshop as w
from test_v1130_brief2_core import Store, job, own


class MovementStore(Store):
    async def fetch(self, sql, *args):
        if 'FROM animals WHERE id=ANY' in sql:
            return [{'id': aid, 'habitat': 'forest'} for aid in args[0]]
        return await super().fetch(sql, *args)


@asynccontextmanager
async def world_lock(*args, **kwargs):
    yield


class Scenario:
    plan = [('13:00', '13:59', 'craft'), ('14:00', '14:59', 'visit')]
    quantum = 3 * 60  # WORLD_DECISION_MINUTES=3, or 36 game minutes
    move = 20

    def __init__(self, monkeypatch):
        self.now = hm.GAME_EPOCH + (13 * 60 + 36) * 5
        monkeypatch.setattr(hm.time, 'time', lambda: self.now)
        self.animal = {'habitat': 'forest'}
        self.tile = list(w.nearest_walkable(w.CONFIG['workshop']['tile'], self.animal))
        self.snapshot = {}
        self.h = hm.AnimalHarness.__new__(hm.AnimalHarness)
        vars(self.h).update(pool=MovementStore(), redis=SimpleNamespace(lock=world_lock),
                                 interval=self.quantum, complete_activity=AsyncMock(),
                                 _workshop_events=[], get_snapshot=AsyncMock(side_effect=lambda: self.snapshot),
                                 save_snapshot=AsyncMock())
        self.h._movement = self.h._movement_adapter()
        self.h._reconcile = self.h._reconcile_versioned_mirror

    def animal_at(self, aid, destination=None, **kwargs):
        o = own({'wood': 2}, **({'targetRecipe': 'wood_toy'} | kwargs))
        o.update(tile=self.tile.copy(), pos=self.tile.copy(), workshopMoodDay=hm.game_time()['day'])
        if destination is not None:
            o.update(tile=[destination[0] - 1, destination[1]], path=[destination],
                     pathStartedAt=self.now * 1000, speed=1)
        self.snapshot[str(aid)] = o
        return o

    async def tick(self, aid, expected):
        clock = hm.game_time()
        activity = next(kind for start, end, kind in self.plan if start <= clock['hhmm'] <= end)
        assert activity == expected
        self.h._workshop_snapshot = self.snapshot
        return await w.tick(self.h, aid, self.snapshot[str(aid)], self.animal, activity, clock, [],
                            now=self.now * 1000)

    async def arrival_step(self):
        self.now += self.move
        await hm.AnimalHarness.advance_paths(self.h)


def test_workshop_arrival_opens_job_on_next_visit_tick(monkeypatch):
    async def run():
        s = Scenario(monkeypatch)
        o = s.animal_at(66, s.tile, targetRecipe='wood_toy')
        assert hm.game_time()['hhmm'] == '13:36'
        assert await s.tick(66, 'craft')
        assert o['phase'] == 'moving' and o['crafting'] is None
        assert 'workshopArrival' not in o
        await s.arrival_step()
        assert hm.game_time()['hhmm'] == '13:40'
        assert o['pos'] == s.tile and o['phase'] == 'acting'
        assert o['crafting'] is None and o['inventory']['bag'] == {'wood': 2}
        s.now += s.quantum - s.move
        assert hm.game_time()['hhmm'] == '14:12'
        assert await s.tick(66, 'visit'), 'arrived at 13:40 but did not start at 14:12'
        assert o['crafting']['recipe'] == 'wood_toy'
        assert o['crafting']['station'] == 0
        assert o['crafting']['reserved'] == {'wood': 2}
        assert o['inventory']['bag'] == {}
        assert o['workshopArrival'] == (s.now - s.quantum + s.move) * 1000
        persisted = json.loads(s.h.pool.versions[66]['crafting'])
        assert persisted['craft_id'] == o['crafting']['craft_id']
    asyncio.run(run())


def test_workshop_arrival_fifo_capacity_and_idempotence(monkeypatch):
    async def run():
        s = Scenario(monkeypatch)
        for station, aid in enumerate((1, 2, 3)):
            s.animal_at(aid)['crafting'] = dict(job(progress=0), station=station)
        earlier = s.animal_at(99, s.tile)
        await s.arrival_step()
        assert s.h.save_snapshot.await_count == 1
        arrival = earlier['workshopArrival']
        version = earlier['inventory']['version']
        # Re-settle a path for the first animal; two newcomers tie (inserted in reverse ID order).
        earlier.update(path=[s.tile], pathStartedAt=s.now * 1000)
        s.animal_at(78, s.tile)
        s.animal_at(66, s.tile)
        await s.arrival_step()
        assert earlier['workshopArrival'] == arrival
        assert earlier['inventory']['version'] == version
        assert 'workshopArrival' not in s.snapshot['78']
        assert w.station_assignment(s.snapshot) == ({'1': 0, '2': 1, '3': 2}, ['99', '66'])
        assert all(s.snapshot[str(aid)]['crafting'] is None for aid in (66, 78, 99))
        s.now += s.quantum - 2 * s.move
        assert await s.tick(66, 'visit')
        assert s.snapshot['66']['phaseLabel'] == '等待工位'
        s.snapshot['1']['crafting'] = None
        assert await s.tick(99, 'visit') and earlier['crafting']['station'] == 0
        assert s.snapshot['66']['inventory']['bag'] == {'wood': 2}
    asyncio.run(run())


def test_workshop_arrival_no_ghost_after_intent_switch(monkeypatch):
    async def run():
        s = Scenario(monkeypatch)
        o = s.animal_at(66, s.tile)
        away = s.animal_at(78, [s.tile[0] - 2, s.tile[1]])
        other_intent = s.animal_at(81, s.tile)
        other_intent['intent'] = 'visit'
        await s.arrival_step()
        assert 'workshopArrival' not in away and 'workshopArrival' not in other_intent
        assert 'workshopArrival' in o
        o['intent'] = 'walk'
        s.now += s.quantum - s.move
        assert not await s.tick(66, 'visit')
        assert 'workshopArrival' not in o
        assert w.station_assignment(s.snapshot) == ({}, [])
        assert o['inventory']['bag'] == {'wood': 2} and o['crafting'] is None
    asyncio.run(run())


def test_workshop_arrival_aligned_night_tick_unchanged(monkeypatch):
    async def run():
        s = Scenario(monkeypatch)
        s.plan = [('05:00', '05:59', 'craft')]
        s.now = hm.GAME_EPOCH + 5 * 60 * 5
        o = s.animal_at(118, s.tile, targetRecipe='wood_toy')
        o['pathStartedAt'] -= 1000  # arrival first observed in the decision tick
        assert await s.tick(118, 'craft')
        assert o['workshopArrival'] == s.now * 1000
        assert o['crafting']['station'] == 0
        assert o['crafting']['reserved'] == {'wood': 2}
        assert o['inventory']['bag'] == {}
    asyncio.run(run())


def test_stale_workshop_arrival_does_not_take_station_or_queue_capacity(monkeypatch):
    async def run():
        s = Scenario(monkeypatch)
        s.now += s.quantum
        now = s.now * 1000
        for station, aid in enumerate((1, 2)):
            s.animal_at(aid)['crafting'] = dict(job(progress=0), station=station)
        stale = s.animal_at(119, workshopArrival=now - 4)
        stale['intent'] = 'visit'
        for offset, aid in enumerate((78, 81, 112)):
            s.animal_at(aid, workshopArrival=now - 3 + offset)

        assert hm.game_time()['hhmm'] == '14:12'
        assert w.station_assignment(s.snapshot) == ({'1': 0, '2': 1, '119': 2}, ['78', '81'])
        handled = await s.tick(119, 'visit')
        assert 'workshopArrival' not in stale
        assert not handled and stale['crafting'] is None
        assert stale['inventory']['bag'] == {'wood': 2}
        assert w.station_assignment(s.snapshot) == ({'1': 0, '2': 1, '78': 2}, ['81', '112'])
    asyncio.run(run())
