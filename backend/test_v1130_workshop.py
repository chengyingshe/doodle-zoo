"""Dependency-light workshop rules and actual runtime completion tests."""
import asyncio
import random
from unittest.mock import AsyncMock
import pytest
from app import workshop as w
from app.world import spawn_state, is_walkable
from test_uxfix_world_clock import HarnessRules, fallback_plan


def test_exact_inputs_and_atomic_failure():
    bag = {'honey_jar': 1, 'berry': 3}
    assert w.craft_result(bag, 'star_candy') is None
    assert bag == {'honey_jar': 1, 'berry': 3}
    assert w.craft_result({'honey_jar': 1, 'jam': 1}, 'star_candy') == {'star_candy': 1}
    for recipe, spec in w.RECIPES.items():
        assert w.craft_result(spec['inputs'], recipe) == {recipe: 1}
        for key in spec['inputs']:
            missing = dict(spec['inputs']); missing[key] -= 1
            assert w.craft_result(missing, recipe) is None


def test_capacity_stacking_and_crafting_frees_slots():
    bag = {f'item{i}': 1 for i in range(20)}
    assert not w.add_item(bag, 'berry')
    assert w.add_item(bag, 'item0', 2)
    assert w.used_slots(bag) == 20
    bag.pop('item0'); bag['berry'] = 3
    assert w.craft_result(bag, 'jam')['jam'] == 1
    assert w.used_slots(w.craft_result(bag, 'jam')) == 20


def test_efficiency_boundaries_and_costs():
    assert w.efficiency(dict(satiety=0, energy=0, mood=0), 1) == .6
    assert w.efficiency(dict(satiety=100, energy=100, mood=100), 20) == 1.3
    assert .6 <= w.efficiency(dict(satiety=-10, energy=300, mood=10), -2) <= 1
    assert w.RECIPES['moonstone']['cost'] == {'satiety': 4, 'energy': 7}


def test_byproduct_large_sample():
    rng = random.Random(1130)
    rate = sum(w.roll_byproduct(rng) for _ in range(50000))/50000
    assert .014 <= rate <= .026


def test_resource_refill_and_region_contract():
    points = w.resource_state(now=100)
    points[0]['stock'] = 0
    assert w.resource_state(points, now=159)[0]['stock'] == 0
    assert w.resource_state(points, now=160)[0]['stock'] == 1
    assert w.resource_state(points, now=1000)[0]['stock'] == 5
    assert {p['item'] for p in points} == {'berry','nut','honey','petal','wood','stone','shell','bamboo'}
    assert all(is_walkable(*p['tile'], {'sector': p['sector']}) for p in points)


@pytest.mark.parametrize('intent', ['gather', 'craft'])
def test_survival_priority(intent):
    assert HarnessRules.choose_activity(intent, dict(satiety=34, energy=100, mood=100)) == 'forage'
    assert HarnessRules.choose_activity(intent, dict(satiety=100, energy=24, mood=100)) == 'rest'
    assert HarnessRules.choose_activity(intent, dict(satiety=100, energy=100, mood=34)) == 'drink'


def test_schedule_twelve_and_nocturnal():
    for nocturnal in (True, False):
        # The existing overlay derives nocturnality from species, not this flag.
        plan = fallback_plan(animal={'habitat':'林地', 'species': 'owl' if nocturnal else 'rabbit',
                                     'nocturnal':nocturnal}, day='2040-01-02')
        assert len(plan) == 12
        assert {'gather','craft'} <= {p['activity'] for p in plan}
        if nocturnal:
            assert all(not ('06:00' <= p['start'] < '18:00') for p in plan if p['activity'] in {'gather','craft'})


def test_actual_craft_completion_and_pause(monkeypatch):
    monkeypatch.setattr(w, 'settle', AsyncMock())
    own = {**spawn_state({'habitat':'林地'}), 'state':dict(satiety=80,energy=80,mood=80),
           'inventory':{'berry':3}, 'intent':'craft', 'tile':w.CONFIG['workshop']['tile'],
           'pos':w.CONFIG['workshop']['tile'], 'path':[],
           'crafting':{'recipe':'jam','startedAt':0,'endsAt':1000,'checkedAt':0}}
    async def run():
        assert not await w.tick(None,1,own,{},'forage',{'day':'2040-01-01'},[],now=2000)
        assert own['crafting']['endsAt'] == 3000
        assert own['inventory'] == {'berry':3}
        assert await w.tick(None,1,own,{},'craft',{'day':'2040-01-01'},[],now=3001)
    asyncio.run(run())
    assert own['inventory'] == {'jam':1}
    assert own['crafting'] is None
    assert own['state']['satiety'] == 78 and own['state']['energy'] == 77
    assert isinstance(own['completedIntentAt'], dict)
    w.settle.assert_awaited_once()


def test_help_affinity_uses_existing_cap():
    from app.affinity import affinity_gain
    assert affinity_gain('help_gather', 1, 0) == 1
    assert affinity_gain('help_gather', 3, 5) == 1
    assert affinity_gain('help_gather', 10, 6) == 0


def test_crop_resource_catalog_preserves_harvest_varieties():
    from app.planting import CROPS
    assert set(CROPS) <= set(w.ITEMS)
    assert all(w.ITEMS[k]['tier'] == 1 for k in CROPS)
