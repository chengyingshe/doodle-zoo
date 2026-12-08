"""Dependency-light workshop rules and actual runtime completion tests."""
import asyncio
import random
import pytest
from app.domain import workshop as w
from app.world.geometry import spawn_state, is_walkable
from test_uxfix_world_clock import HarnessRules, fallback_plan


def test_exact_inputs_and_atomic_failure():
    bag = {'honey_jar': 1, 'berry': 3}
    assert w.craft_result(bag, 'star_candy') is None
    assert bag == {'honey_jar': 1, 'berry': 3}
    assert w.craft_result({'honey_jar': 1, 'jam': 1}, 'star_candy') == {}
    for recipe, spec in w.RECIPES.items():
        assert w.craft_result(spec['inputs'], recipe) == ({recipe: 1} if spec['tier'] == 2 else {})
        for key in spec['inputs']:
            missing = dict(spec['inputs']); missing[key] -= 1
            assert w.craft_result(missing, recipe) is None


def test_capacity_stacking_and_crafting_frees_slots():
    bag = {'berry': 12, 'nut': 12, 'wood': 5}
    assert w.add_item(bag, 'honey', 2) == 1
    assert w.used_slots(bag) == 30
    assert not w.add_item(bag, 'berry')
    result = w.craft_result(bag, 'jam')
    assert result['jam'] == 1
    assert w.used_slots(result) == 28


def test_efficiency_boundaries_and_costs():
    assert w.efficiency(dict(satiety=0, energy=0, mood=0), 1) == .6
    assert w.efficiency(dict(satiety=100, energy=100, mood=100), 20) == 1.3
    assert .6 <= w.efficiency(dict(satiety=-10, energy=300, mood=10), -2) <= 1
    assert w.RECIPES['moonstone']['cost'] == {'satiety': 4, 'energy': 7}


def test_byproduct_large_sample():
    rng = random.Random(1130)
    rate = sum(w.roll_byproduct(rng) for _ in range(100000))/100000
    assert .027 <= rate <= .033


def test_resource_refill_and_region_contract():
    points = w.resource_state(now=100)
    points[0]['stock'] = 0
    assert w.resource_state(points, now=279)[0]['stock'] == 0
    assert w.resource_state(points, now=280)[0]['stock'] == 1
    assert w.resource_state(points, now=1000)[0]['stock'] == 5
    assert {p['item'] for p in points} == {'berry','nut','honey','petal','wood','stone','shell','bamboo'}
    assert all(is_walkable(*p['tile'], {'sector': p['sector']}) for p in points)


@pytest.mark.parametrize('intent', ['gather', 'craft'])
def test_survival_priority(intent):
    assert HarnessRules.choose_activity(dict(satiety=34, energy=100, mood=100), intent, {}) == 'forage'
    assert HarnessRules.choose_activity(dict(satiety=100, energy=24, mood=100), intent, {}) == 'rest'
    assert HarnessRules.choose_activity(dict(satiety=100, energy=100, mood=34), intent, {}) == 'drink'


def test_schedule_twelve_and_nocturnal():
    for nocturnal in (True, False):
        # The existing overlay derives nocturnality from species, not this flag.
        plan = fallback_plan(animal={'habitat':'林地', 'species': 'owl' if nocturnal else 'rabbit',
                                     'nocturnal':nocturnal}, day='2040-01-02')
        assert len(plan) == 12
        assert {'gather','craft'} <= {p['activity'] for p in plan}
        assert sum(p['activity'] == 'gather' for p in plan) >= 2
        if nocturnal:
            assert all(not ('06:00' <= p['start'] < '18:00') for p in plan if p['activity'] in {'gather','craft'})


def test_diligence_deterministically_changes_production_windows():
    kwargs = dict(animal={'habitat':'林地', 'species':'rabbit'}, day='2040-01-02', aid=7)
    low = fallback_plan({'conscientiousness': 2, 'curiosity': 2}, **kwargs)
    high = fallback_plan({'conscientiousness': 9, 'curiosity': 9}, **kwargs)
    low_windows = [(p['start'], p['activity']) for p in low if p['activity'] in {'gather','craft'}]
    high_windows = [(p['start'], p['activity']) for p in high if p['activity'] in {'gather','craft'}]
    assert len(low_windows) == 3
    assert len(high_windows) == 4
    assert low_windows == [(p['start'], p['activity']) for p in fallback_plan(
        {'conscientiousness': 2, 'curiosity': 2}, **kwargs) if p['activity'] in {'gather','craft'}]


def test_actual_craft_completion_and_pause(monkeypatch):
    from test_v1130_brief2_core import exercise_pause_resume
    asyncio.run(exercise_pause_resume(monkeypatch))


def test_help_affinity_uses_existing_cap():
    from app.domain.affinity import affinity_gain
    assert affinity_gain('help_gather', 1, 0) == 1
    assert affinity_gain('help_gather', 3, 5) == 1
    assert affinity_gain('help_gather', 10, 6) == 0


def test_crop_resource_catalog_preserves_harvest_varieties():
    from app.domain.planting import CROPS
    assert set(CROPS) <= set(w.ITEMS)
    assert all(w.ITEMS[k]['tier'] == 1 for k in CROPS)
