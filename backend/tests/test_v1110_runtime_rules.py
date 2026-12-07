"""Regression checks for weather goals and species event arena contracts."""
import pytest
from datetime import date,timedelta
from app.world.geometry import world_map,tiles_of_address,animal_sector,spawn_state
from app.domain.behavior_overlay import overlay_plan,shelter_tiles
from app.domain.weather import weather_for_date
from test_uxfix_world_clock import fallback_plan,HarnessRules
from conftest import BACKEND

@pytest.mark.parametrize('address',['meadow:social','orchard:activity','mushroom-forest:social','town:social','snow:activity'])

def test_event_arenas_are_real(address):
    assert tiles_of_address(address)

@pytest.mark.parametrize('habitat',['草原','林地','雨林','水池','雪地','竹林'])
def test_fog_wander_stays_home(habitat):
    animal={'habitat':habitat};own={**spawn_state(animal),'habitat':habitat,'weather':'fog'}
    for _ in range(10):
        goals,_=HarnessRules().destination_tiles('walk',own,{'1':own},1,animal)
        assert goals
        assert all(world_map()['layers']['sector'][y][x]==animal_sector(animal) for x,y in goals)

def test_rain_overlay_preserves_slots_and_uses_shelter():
    day=date(2040,3,1)
    while weather_for_date(day)!='rain':day+=timedelta(days=1)
    plan=fallback_plan(animal={'habitat':'草原'},day=str(day),aid=1)
    assert len(plan)==12
    assert not any(p['activity'] in {'visit','scenic'} for p in plan)
    assert sum(p['activity']=='shelter' for p in plan)>=2

def test_winter_sunbathe_goals_exist():
    for habitat in ['雪地','林地']:
        plan=overlay_plan([{'activity':'sunbathe'}],{'habitat':habitat},'sunny','winter')
        assert tiles_of_address(plan[0]['address'])

def test_http_snapshot_delegates_world_payload():
    import ast
    from pathlib import Path
    tree=ast.parse((BACKEND/'app/api/world.py').read_text())
    route=next(n for n in tree.body if isinstance(n,ast.AsyncFunctionDef) and n.name=='world_snapshot')
    assert any(isinstance(n,ast.Attribute) and n.attr=='snapshot_payload' for n in ast.walk(route))


def test_snapshot_normalizes_redis_empty_path_objects():
    import ast, asyncio
    from pathlib import Path
    from datetime import datetime, timezone
    from app.world.geometry import advance_movement
    tree = ast.parse((BACKEND/'app/world/animal_harness.py').read_text())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'AnimalHarness')
    method = next(n for n in cls.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'snapshot_payload')
    async def read_world(*args): return {'weather': 'sunny'}
    ns = dict(datetime=datetime, timezone=timezone, advance_movement=advance_movement,
              game_time=lambda: {'hhmm': '02:00'}, read_world=read_world, Any=object,
              __name__='app.world.animal_harness', __package__='app.world', json=__import__('json'))
    exec(compile(ast.Module(body=[method], type_ignores=[]), '<snapshot>', 'exec'), ns)
    class Redis:
        async def get(self, key): return None
    class Fixture:
        pool = None
        redis = Redis()
        async def get_snapshot(self):
            return {'1': {'tile': [1, 1], 'path': {}}, '2': {'tile': [2, 2], 'path': []}}
    payload = asyncio.run(ns['snapshot_payload'](Fixture()))
    assert all(own['path'] == [] for own in payload['animals'].values())


def test_signature_memory_is_not_a_daily_plan_version():
    from app.domain.species_behavior import eligible_actions
    a={'species':'parrot','species_label':'鹦鹉'}
    assert all(x.context!='sunny' for x in eligible_actions(a,{'any','rain','fed'},{}))
