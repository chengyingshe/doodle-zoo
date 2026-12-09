"""Brief2 core contracts; real production code with an in-memory SQL boundary.

This double models persistence, unique craft IDs and transaction rollback, not a
PostgreSQL/Redis concurrency test. No workshop/growth mutator is mocked.
"""
import ast
import asyncio
import copy
from contextlib import asynccontextmanager
from pathlib import Path
import random
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from app.domain import workshop as w
from app.domain import growth

from conftest import BACKEND

DAY = {'day': '2040-01-01'}


class Store:
    def __init__(self):
        self.versions = {}
        self.items = {}
        self.logs = {}
        self.exp = 0
        self.buckets = {}
        self.memories = []
        self.stats = []

    @asynccontextmanager
    async def transaction(self):
        before = copy.deepcopy(self.__dict__)
        try:
            yield self
        except BaseException:
            self.__dict__.clear()
            self.__dict__.update(before)
            raise

    @asynccontextmanager
    async def acquire(self):
        yield self

    async def fetchval(self, sql, *args):
        if 'INSERT INTO animal_inventory_version' in sql:
            aid, version, job, pity, mood = args
            version = max(self.versions.get(aid, {}).get('version', 0), version - 1) + 1
            self.versions[aid] = dict(animal_id=aid, version=version, crafting=job, pity=pity, mood_day=mood)
            return version
        if 'INSERT INTO craft_log' in sql:
            cid, aid, recipe, started = args
            if cid in self.logs:
                return None
            self.logs[cid] = dict(animal_id=aid, recipe=recipe, status='done', byproduct=False)
            return cid
        if 'SELECT amount FROM exp_daily' in sql:
            return self.buckets.get(tuple(args), 0)
        if 'SUM(amount)' in sql:
            return sum(v for (aid, day, _), v in self.buckets.items() if (aid, day) == args)
        raise AssertionError(sql)

    async def fetchrow(self, sql, *args):
        assert 'SELECT exp,level FROM animals' in sql
        return {'exp': self.exp, 'level': growth.growth_fields(self.exp)['level']}

    async def fetch(self, sql, *args):
        if 'FROM animal_inventory_version' in sql:
            rows = copy.deepcopy(list(self.versions.values()))
            if args and isinstance(args[0], (list, tuple, set)):
                rows = [r for r in rows if r['animal_id'] in args[0]]
            return rows
        if 'FROM animal_inventory' in sql:
            def keep(aid):
                if not args:
                    return True
                return aid in args[0] if isinstance(args[0], (list, tuple, set)) else aid == args[0]
            return [dict(animal_id=aid, item_key=k, qty=q, location=loc)
                    for (aid, k, loc), q in self.items.items() if keep(aid)]
        raise AssertionError(sql)

    async def execute(self, sql, *args):
        if 'DELETE FROM animal_inventory' in sql:
            self.items = {key: value for key, value in self.items.items() if key[0] != args[0]}
        elif 'INSERT INTO animal_inventory(' in sql:
            aid, keys, quantities, locations, version = args
            assert self.versions[aid]['version'] == version
            assert 'WITH ORDINALITY' in sql and 'ORDER BY ord' in sql
            for key, qty, location in zip(keys, quantities, locations, strict=True):
                self.items[aid, key, location] = qty
        elif 'INSERT INTO craft_log' in sql:
            cid, aid, recipe, started = args
            self.logs.setdefault(cid, dict(animal_id=aid, recipe=recipe, status='cancelled', byproduct=False))
        elif 'UPDATE craft_log' in sql:
            self.logs[args[0]]['byproduct'] = args[1]
        elif 'INSERT INTO exp_daily' in sql:
            self.buckets[args[:3]] = self.buckets.get(args[:3], 0) + args[3]
        elif 'UPDATE animals SET exp' in sql:
            self.exp = args[1]
        elif 'INSERT INTO animal_memories' in sql:
            self.memories.append(args)
        elif 'INSERT INTO gather_stats_daily' in sql:
            self.stats.append(args)
        elif 'INSERT INTO exp_events' not in sql:
            raise AssertionError(sql)


def own(bag=None, **extra):
    return dict(state=dict(satiety=80, energy=80, mood=80),
                inventory=dict(bag=dict(bag or {}), collection={}, version=0),
                crafting=None, tile=list(w.CONFIG['workshop']['tile']),
                pos=list(w.CONFIG['workshop']['tile']), path=[], intent='craft',
                workshopMoodDay=DAY['day'], **extra)


def harness(db=None):
    return SimpleNamespace(pool=db or Store(), _workshop_events=[])


def arrived(monkeypatch):
    # Only navigation is stubbed: state machine, consumption, SQL writes and XP run.
    monkeypatch.setattr(w, 'nearest_walkable', lambda tile, animal: tile)
    monkeypatch.setattr(w, 'advance_movement', lambda state: True)
    monkeypatch.setattr(w, 'start_path', lambda *args: None)


def job(recipe='jam', cid='job', progress=1, **extra):
    return dict(craft_id=cid, recipe=recipe, reserved=dict(w.RECIPES[recipe]['inputs']),
                progress=progress, state='crafting', station=0, startedAt=0,
                checkedAt=0, **extra)


async def exercise_pause_resume(monkeypatch):
    arrived(monkeypatch)
    h, o = harness(), own({'berry': 3})
    assert await w.tick(h, 1, o, {}, 'craft', DAY, [], now=0)
    first = copy.deepcopy(o['crafting'])
    assert o['inventory']['bag'] == {}
    assert first['reserved'] == {'berry': 3}
    await w.tick(h, 1, o, {}, 'craft', DAY, [], now=5000)
    progress = o['crafting']['progress']
    assert progress == pytest.approx(.8 / 30)
    o['state']['satiety'] = 29
    assert not await w.tick(h, 1, o, {}, 'forage', DAY, [], now=10000)
    assert o['crafting']['state'] == 'paused'
    assert o['crafting']['station'] is None
    assert o['crafting']['progress'] == progress
    o['state'].update(satiety=80, energy=80)
    await w.tick(h, 1, o, {}, 'craft', DAY, [], now=100000)
    assert o['crafting']['progress'] == progress  # paused time is not work
    assert o['crafting']['craft_id'] == first['craft_id']
    assert o['crafting']['reserved'] == {'berry': 3}
    await w.tick(h, 1, o, {}, 'craft', DAY, [], now=300000)
    assert o['crafting'] is None
    assert o['inventory']['bag'] == {'jam': 1}
    assert (o['state']['satiety'], o['state']['energy']) == (78, 77)
    assert len(h.pool.logs) == len(h._workshop_events) == 1
    assert isinstance(o['completedIntentAt'], dict)


@pytest.mark.parametrize('recipe,satiety,energy', [('jam',40,30), ('star_candy',45,35)])
def test_admission_boundaries(recipe, satiety, energy):
    assert w.admitted(dict(satiety=satiety, energy=energy), recipe)
    assert not w.admitted(dict(satiety=satiety-1, energy=energy), recipe)
    assert not w.admitted(dict(satiety=satiety, energy=energy-1), recipe)


def test_station_order_and_two_waiters():
    snap = {str(a): {'workshopArrival': t} for a, t in [(9,2),(7,1),(4,1),(3,1),(2,3),(1,4)]}
    expected = ({'3':0, '4':1, '7':2}, ['9','2'])
    assert w.station_assignment(snap) == expected
    assert w.station_assignment(dict(reversed(list(snap.items())))) == expected


@pytest.mark.parametrize('recovery', ['progress', 'endsAt'])
def test_restart_completion_idempotent_and_cancel(recovery):
    async def run():
        h, o = harness(), own()
        o['crafting'] = job(progress=1 if recovery == 'progress' else .4, endsAt=1000)
        stale = copy.deepcopy(o)
        async with h.pool.transaction():
            await w.mirror(h.pool, 1, o)
        await w.reconcile(h.pool, {'1': stale})
        assert await w.tick(h, 1, stale, {}, 'craft', DAY, [], now=2000)
        assert stale['inventory']['bag'] == {'jam':1}
        # Replay the pre-publication recovery snapshot with identical craft_id.
        # endsAt is deliberately honored only during restart recovery.
        o['crafting']['recovering'] = True
        await w.tick(h, 1, o, {}, 'craft', DAY, [], now=2000)
        assert o['inventory']['bag'] == {'jam':1}
        assert o['crafting'] is None
        assert len(h.pool.logs) == len(h._workshop_events) == 1
        assert h.pool.exp == 2
        o['crafting'] = job(cid='cancel-me', progress=.3)
        before = copy.deepcopy(o['inventory']['bag'])
        await w.cancel(h.pool, 1, o)
        assert o['inventory']['bag'] == before
        assert o['crafting'] is None
        assert h.pool.logs['cancel-me']['status'] == 'cancelled'
    asyncio.run(run())


def test_db_commit_before_snapshot_crash_and_equal_version_warning(caplog):
    async def run():
        db, snapshot = Store(), own({'berry':3})
        committed = copy.deepcopy(snapshot)
        committed['inventory']['bag'] = {'jam':1}
        committed['craftPity'] = 14
        async with db.transaction():
            await w.mirror(db, 1, committed)
        # Do not publish committed; restart from stale Redis state.
        await w.reconcile(db, {'1':snapshot})
        assert snapshot['inventory'] == committed['inventory']
        assert snapshot['inventory']['version'] == 1
        assert snapshot['craftPity'] == 14
        snapshot['inventory']['bag'] = {'berry':12}
        await w.reconcile(db, {'1':snapshot})
        assert snapshot['inventory']['bag'] == {'jam':1}
        assert 'DB wins' in caplog.text
    asyncio.run(run())


@pytest.mark.parametrize('tier,key,value', [(2,'jam',24),(2,'dried_fruit',18),(2,'honey_jar',26),
                                           (1,'berry',6),(1,'nut',6),(1,'honey',8),(1,'carrot',10)])
def test_consume_real_inventory_and_memory(tier, key, value):
    async def run():
        h, o = harness(), own({key:2, 'wood':1})
        o['state']['satiety'] = 20
        assert await w.consume(h, 1, o, tier)
        assert o['state']['satiety'] == 20+value
        assert o['inventory']['bag'] == {key:1, 'wood':1}
        assert o['inventory']['version'] == 1
        assert len(h.pool.memories) == 1
    asyncio.run(run())


def test_forage_failure_uses_primary_or_original_five():
    # Extract the real method, as existing dependency-light harness tests do.
    tree = ast.parse((BACKEND / 'app' / 'world' / 'animal_harness.py').read_text())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'AnimalHarness')
    from app.world.domain_pack import ACTIVITY_NUMBERS, NEED_BOUNDS, NEED_DEFAULTS
    method = next(n for n in cls.body if isinstance(n, ast.AsyncFunctionDef) and n.name == '_settle_activity')
    namespace = dict(__package__='app.world', Any=object, SOURCE_MAP={}, DIETS={}, DIET_FOODS={}, FOOD_LABEL={},
                     clamp=lambda v, lo, hi: max(lo,min(hi,v)))
    exec(compile(ast.fix_missing_locations(ast.Module(body=[method], type_ignores=[])), '<actual-forage>', 'exec'), namespace)
    async def run():
        for bag, expected in [({'berry':1},26), ({'wood':1},25), ({},25)]:
            h, o = harness(), own(bag)
            h.write_event = AsyncMock()
            o['state']['satiety'] = 20
            namespace.update(ACTIVITY_NUMBERS=ACTIVITY_NUMBERS, NEED_BOUNDS=NEED_BOUNDS, NEED_DEFAULTS=NEED_DEFAULTS)
            await namespace['_settle_activity'](h, 1, o, 'forage', {})
            assert o['state']['satiety'] == expected
            assert 'berry' not in o['inventory']['bag']
    asyncio.run(run())


@pytest.mark.parametrize('bag,bonus', [({'wood_toy':12},4), ({'wood_toy':2,'garland':2,'stone_carving':2},6)])
def test_decoration_once_per_game_day_across_restart(bag, bonus):
    async def run():
        h, o = harness(), own(bag)
        o.pop('workshopMoodDay')
        o['state']['mood'] = 40
        await w.tick(h,1,o,{},'rest',DAY,[],now=0)
        assert o['state']['mood'] == 40+bonus
        restarted = copy.deepcopy(o)
        await w.reconcile(h.pool, {'1':restarted})
        await w.tick(h,1,restarted,{},'rest',DAY,[],now=5000)
        assert restarted['state']['mood'] == 40+bonus
        await w.tick(h,1,restarted,{},'rest',{'day':'2040-01-02'},[],now=10000)
        assert restarted['state']['mood'] == 40+2*bonus
    asyncio.run(run())


def test_deterministic_recipe_and_expanded_deficits(monkeypatch):
    assert w.primary_deficit({'honey':1,'berry':2}, 'star_candy') == {'honey':1,'berry':1}
    assert w.primary_deficit({'honey_jar':1,'berry':2}, 'star_candy') == {'berry':1}
    assert w.target_recipe({'jam':1,'honey_jar':1}, 1) == 'star_candy'
    tied_complete = {'wood_toy':1,'garland':1,'jam':1,'honey_jar':1}
    assert w.target_recipe(tied_complete, 1) in {'star_candy', 'star_puppet'}
    assert w.target_recipe(tied_complete, 1) == w.target_recipe(tied_complete, 1)
    assert w.target_recipe({}) == 'moonstone'
    # Current catalogue's t3 deficits are all <=6 even with an empty bag;
    # exercise fallback with a controlled catalogue that really exceeds six.
    recipes = copy.deepcopy(w.RECIPES)
    for spec in recipes.values():
        if spec['tier'] == 3:
            spec['inputs'] = {'berry':7}
    monkeypatch.setattr(w, 'RECIPES', recipes)
    fallback = w.target_recipe({}, 1)
    assert recipes[fallback]['tier'] == 2
    assert fallback == w.target_recipe({}, 1)
    assert w.target_recipe({key:3 for key,spec in recipes.items() if spec['tier']==2}, 1) is None


def test_stable_animal_sharding_uses_t3_near_tie_band():
    empty_targets = [w.target_recipe({}, aid) for aid in range(1, 41)]
    counts = {target: empty_targets.count(target) for target in set(empty_targets)}
    assert set(counts) == {'star_candy', 'rainbow_bouquet', 'moonstone', 'star_puppet'}
    assert max(counts.values()) <= 20
    assert empty_targets == [w.target_recipe({}, aid) for aid in range(1, 41)]

    # A gap of exactly one is sharded; a gap of at least two converges.
    one_apart = {'honey_jar': 1}
    assert len({w.target_recipe(one_apart, aid) for aid in range(1, 41)}) > 1
    two_apart = {'jam': 1, 'honey_jar': 1}
    assert {w.target_recipe(two_apart, aid) for aid in range(1, 41)} == {'star_candy'}


def test_secondary_fallback_shards_only_true_ties(monkeypatch):
    recipes = copy.deepcopy(w.RECIPES)
    for spec in recipes.values():
        if spec['tier'] == 3:
            spec['inputs'] = {'berry': 7}
    monkeypatch.setattr(w, 'RECIPES', recipes)
    tied = {w.target_recipe({}, aid) for aid in range(1, 41)}
    assert len(tied) > 1
    assert {w.target_recipe({'nut': 1}, aid) for aid in range(1, 41)} == {'dried_fruit'}


def test_persistent_target_reselects_only_on_completion_or_invalidity(monkeypatch):
    own_state = own()
    own_state['targetRecipe'] = 'star_candy'
    # A micro-change that makes another target attractive does not redirect.
    bag = {'wood_toy': 1, 'garland': 1}
    assert w.persistent_target(own_state, bag, 1) == 'star_candy'
    # Completion clears the target; the next selection follows R1.
    own_state['targetRecipe'] = None
    assert w.persistent_target(own_state, bag, 1) == w.target_recipe(bag, 1)

    recipes = copy.deepcopy(w.RECIPES)
    recipes['star_candy']['inputs'] = {'berry': 7}
    monkeypatch.setattr(w, 'RECIPES', recipes)
    own_state['targetRecipe'] = 'star_candy'
    assert w.persistent_target(own_state, {}, 1) != 'star_candy'
    own_state['targetRecipe'] = 'jam'
    assert w.persistent_target(own_state, {'jam': 2}, 1) == 'jam'
    assert w.persistent_target(own_state, {'jam': 3}, 1) != 'jam'


def test_final_secondary_completion_queues_tier3_without_double_progress(monkeypatch):
    async def run():
        arrived(monkeypatch)
        h, o = harness(), own({'honey_jar': 1}, targetRecipe='star_candy')
        o['crafting'] = job(progress=.9)
        h._workshop_snapshot = {'1': o, '2': {'workshopArrival': 1}}
        assert await w.tick(h, 1, o, {}, 'craft', DAY, [], now=30000)
        assert o['crafting'] is None and o['workshopArrival'] == 30000
        assert w.station_assignment(h._workshop_snapshot)[0]['2'] == 0
        assert o['inventory']['bag'] == {'jam': 1, 'honey_jar': 1}
    asyncio.run(run())


def test_completed_tier3_clears_chain_before_next_selection():
    async def run():
        h, o = harness(), own({'wood_toy': 1, 'garland': 1}, targetRecipe='star_candy')
        o['crafting'] = job(recipe='star_candy')
        assert await w.tick(h, 1, o, {}, 'craft', DAY, [], now=5000)
        assert o['inventory']['collection']['star_candy'] == 1
        assert o['targetRecipe'] is None
        assert w.persistent_target(o, w.inventory(o), 1) == 'star_puppet'
    asyncio.run(run())


def test_distance_weight_available_stock_and_ties(monkeypatch):
    arrived(monkeypatch)
    monkeypatch.setattr(w, 'find_path', lambda *args: [[1,1]])
    o = own({'stone_carving':1})
    o['pos'] = [0,0]
    points = [dict(id='local', item='shell', sector='forest',tile=[5,0],stock=1,reservations=[]),
              dict(id='far', item='shell', sector='pond',tile=[3,0],stock=2,reservations=[])]
    assert w.gather_destination(o, {'sector':'forest'}, points)[0]['id'] == 'local'
    points[0]['reservations'] = ['2']
    assert w.gather_destination(o, {'sector':'forest'}, points)[0]['id'] == 'far'


def test_bag_partial_add_single_limit_collection_excluded():
    o = own({'berry':11,'wood':12,'stone':6})
    o['inventory']['collection'] = {'star_candy':1000,'golden_acorn':200}
    assert w.add_item(w.inventory(o), 'berry', 2) == 1
    assert w.used_slots(w.inventory(o)) == 30
    assert w.add_item(w.inventory(o), 'honey', 1) == 0
    assert w.add_item({'berry':12}, 'berry', 2) == 0


def test_full_bag_gather_switches_to_craft(monkeypatch):
    arrived(monkeypatch)
    async def run():
        h, o = harness(), own({'berry':12,'honey':12,'nut':6})
        assert await w.tick(h,1,o,{},'gather',DAY,[],now=0)
        assert o['intent'] == 'craft'
        assert o['crafting'] is not None
        assert w.used_slots(w.inventory(o)) < 30
    asyncio.run(run())


@pytest.mark.parametrize('state,level,expected', [((0,0,0),1,.6), ((100,100,100),1,1),
    ((100,50,50),1,.7), ((50,100,50),1,.7), ((50,50,100),1,.6),
    ((100,100,100),2,1.03), ((100,100,100),11,1.3), ((100,100,100),99,1.3)])
def test_efficiency_exact_weights_clamp_and_level(state, level, expected):
    assert w.efficiency(dict(zip(('satiety','energy','mood'),state)),level) == pytest.approx(expected)


def test_byproduct_rng_100k_base_rate_and_pity_interval():
    base, pity_rng = random.Random(11302), random.Random(11302)
    base_hits, misses, last, gaps = 0, 0, -1, []
    for i in range(100000):
        base_hits += w.roll_byproduct(base)
        hit, misses = w.pity_roll(misses, pity_rng)
        if hit:
            gaps.append(i-last)
            last = i
    assert .027 <= base_hits/100000 <= .033
    assert max(gaps) <= 16
    assert misses <= 15


def test_byproduct_actual_completions_match_rng_and_persist_pity(monkeypatch):
    # Same random stream, independent expected 3%+16th guarantee oracle.
    # Effective pity-adjusted hit rate is NOT expected to equal raw 3%.
    rng = random.Random(11303)
    oracle = random.Random(11303)
    monkeypatch.setattr(w.random, 'random', rng.random)
    async def run():
        h, o = harness(), own()
        expected_hits = misses = 0
        for i in range(2048):
            o['state'].update(satiety=80,energy=80,mood=80)
            o['crafting'] = job('star_candy', f'gold-{i}')
            draw = oracle.random() < .03
            hit = draw or misses >= 15
            misses = 0 if hit else misses+1
            expected_hits += hit
            assert await w.tick(h,1,o,{},'craft',DAY,[],now=i*5000)
            assert h._workshop_events[-1]['byproduct'] == hit
            assert o['craftPity'] == misses
            assert h.pool.logs[f'gold-{i}']['byproduct'] == hit
            if misses == 15 or i % 97 == 0:
                restarted = own()
                await w.reconcile(h.pool, {'1':restarted})
                assert restarted['craftPity'] == misses
                o = restarted
        assert o['inventory']['collection'] == {'star_candy':2048,'golden_acorn':expected_hits}
        assert w.used_slots(o['inventory']['bag']) == 0
        assert len(h.pool.logs) == 2048
    asyncio.run(run())


def test_production_xp_shared_40_percent_subcap_total_cap_and_next_day():
    async def run():
        db = Store()
        gains = [(await growth.award_exp(db,1,s,DAY['day']))['awarded'] for s in ['gather','craft2','craft3']]
        assert gains == [1,2,4]
        for _ in range(10):
            await growth.award_exp(db,1,'craft3',DAY['day'])
        assert db.exp == 24  # floor(61 * .4)
        assert (await growth.award_exp(db,1,'gather',DAY['day']))['awarded'] == 0
        for source in ('forage','social','fed','pet','event','signature','schedule'):
            for _ in range(20):
                await growth.award_exp(db,1,source,DAY['day'])
        assert db.exp == 61
        assert (await growth.award_exp(db,1,'craft3','2040-01-02'))['awarded'] == 4
    asyncio.run(run())


def test_secondary_food_preempts_source_routing():
    # Execute the actual pre-forage branch in a one-animal async loop. Sentinel
    # after it represents reaching the subsequent source-routing path.
    tree = ast.parse((BACKEND / 'app' / 'world' / 'animal_harness.py').read_text())
    branch = next(n for n in ast.walk(tree) if isinstance(n, ast.If)
                  and isinstance(n.body[0], ast.If)
                  and ast.unparse(n.body[0].test) == "await workshop.consume(self, aid, own, 2)")
    from app.world.domain_pack import RAIN_FORAGE_RULE
    wrapper = ast.parse('async def preflight(self, own):\n for _ in [0]:\n  pass\n').body[0]
    wrapper.body[0].body = [branch, ast.parse('self.routed = True').body[0]]
    namespace = dict(workshop=w, activity='forage', aid=1, animal={}, clock=DAY,
                     RAIN_FORAGE_RULE=RAIN_FORAGE_RULE,
                     resources=[], time=SimpleNamespace(time=lambda: 10))
    exec(compile(ast.fix_missing_locations(ast.Module(body=[wrapper], type_ignores=[])), '<actual-food-priority>', 'exec'), namespace)
    async def run():
        for bag, hungry, routed in [({'jam':1},34,False), ({'berry':1},34,True), ({'jam':1},35,True)]:
            h, o = harness(), own(bag)
            h.routed = False
            o['state']['satiety'] = hungry
            o['forageTarget'] = 'old-source'
            o['path'] = [[1,1]]
            namespace['state'] = o['state']
            await namespace['preflight'](h,o)
            assert h.routed is routed
            if not routed:
                assert o['state']['satiety'] == 58
                assert o['forageTarget'] is None and o['path'] == []
                assert o['inventory']['bag'] == {}
    asyncio.run(run())


@pytest.mark.parametrize('recipe,satiety,energy', [('jam',39,30),('jam',40,29),
                                                 ('star_candy',44,35),('star_candy',45,34)])
def test_runtime_rejects_under_admission_without_reserving(monkeypatch, recipe, satiety, energy):
    arrived(monkeypatch)
    async def run():
        h, o = harness(), own(w.RECIPES[recipe]['inputs'])
        o['state'].update(satiety=satiety,energy=energy)
        before = copy.deepcopy(o['inventory']['bag'])
        assert not await w.tick(h,1,o,{},'craft',DAY,[],now=0)
        assert o['crafting'] is None
        assert o['inventory']['bag'] == before
        assert not h.pool.logs
    asyncio.run(run())


def test_tick_efficiency_recomputed_and_actions_continue_after_xp_cap(monkeypatch):
    arrived(monkeypatch)
    async def run():
        h, o = harness(), own({'berry':3})
        for _ in range(6):
            await growth.award_exp(h.pool,1,'craft3',DAY['day'])
        await w.tick(h,1,o,{},'craft',DAY,[],now=0)
        await w.tick(h,1,o,{},'craft',DAY,[],now=5000)
        assert o['crafting']['progress'] == pytest.approx(.8/30)
        o['state'].update(satiety=100,energy=100,mood=100)
        o['level'] = 11
        await w.tick(h,1,o,{},'craft',DAY,[],now=10000)
        assert o['crafting']['progress'] == pytest.approx((.8+1.3)/30)
        await w.tick(h,1,o,{},'craft',DAY,[],now=200000)
        assert o['inventory']['bag'] == {'jam':1}
        assert h.pool.exp == 24
        assert h.pool.stats[-1][-2:] == (1,0)
    asyncio.run(run())


def test_actual_gather_partial_capacity_and_reservation_release(monkeypatch):
    arrived(monkeypatch)
    monkeypatch.setattr(w.random, 'randint', lambda lo, hi: 2)
    async def run():
        h = harness()
        o = own({'stone_carving':1,'shell':1,'apple':12,'carrot':12,'grass':3})
        o['resourceTarget'] = 'test-shell'
        point = dict(id='test-shell', item='shell', sector='pond',tile=o['tile'],
                     stock=5, reserved=1, reservations=['1'])
        assert await w.tick(h,1,o,{},'gather',DAY,[point],now=0)
        assert o['inventory']['bag']['shell'] == 2
        assert w.used_slots(o['inventory']['bag']) == 30
        assert point['stock'] == 4
        assert point['reserved'] == 0 and point['reservations'] == []
        assert 'resourceTarget' not in o
        assert h.pool.exp == 1
        assert len(h.pool.memories) == 1
    asyncio.run(run())


@pytest.mark.parametrize('activity', ['social','walk','forage','rest','sleep','drink'])
def test_schedule_boundary_keeps_job_but_survival_releases_station(monkeypatch, activity):
    arrived(monkeypatch)
    async def run():
        h, o = harness(), own()
        o['crafting'] = job(progress=.2)
        result = await w.tick(h,1,o,{},activity,DAY,[],now=5000)
        assert o['crafting']['craft_id'] == 'job'
        assert o['crafting']['reserved'] == {'berry':3}
        if activity in {'social','walk'}:
            assert result
            assert o['crafting']['state'] == 'crafting'
            assert o['crafting']['progress'] > .2
        else:
            assert not result
            assert o['crafting']['state'] == 'paused'
            assert o['crafting']['station'] is None
            assert o['crafting']['progress'] == .2
        assert not h.pool.logs
    asyncio.run(run())
