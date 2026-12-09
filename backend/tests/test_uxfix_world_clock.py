"""Dependency-light tests for world v3 and pure harness scheduling rules."""
import ast
import asyncio
from contextlib import asynccontextmanager
import hashlib
import json
import math
from pathlib import Path
import random
import sys
import time
from datetime import date, datetime, timezone, timedelta
from typing import Any

from conftest import BACKEND

sys.path.insert(0, str(Path(__file__).parent))
from world_harness.rng import RngService
from world_harness.cognition.planner import validate_plan
from app.world.domain_pack import ACTIVITY_LABELS, INTENT_ICONS, NEED_OVERRIDES, ENCOUNTER_NUMBERS
from world_harness.decision import DecisionPolicy, NeedOverride
from world_harness.social import nearby, pairs
ZOO_POLICY = DecisionPolicy(NeedOverride(*rule) for rule in NEED_OVERRIDES)
from app.world.harness_clock import GAME_EPOCH, game_date, game_time
from app.domain.behavior_overlay import overlay_plan, shelter_tiles
from app.domain.weather import weather_for_date, season_for_date
from app.world.runtime import read_world
from app.world.geometry import (world_map, animal_sector, HABITAT_SECTOR, safe_destination,
                       is_walkable, tiles_of_address, find_path, spawn_state, advance_movement)

ROOT = BACKEND.parent
# Load the actual pure functions/methods without requiring the LLM SDK, DB or keys.
source = ast.parse((ROOT / 'backend/app/world/animal_harness.py').read_text())
names = {'PLAN_RNG', 'ACTIVITY_LABELS', 'INTENT_ICONS', 'SCENIC_VISIT_ARENAS'}
functions = {'fallback_plan'}
methods = {'current_activity', 'choose_activity', 'destination_tiles', 'snapshot_payload', 'generate_plan', '_usable_plan', 'remember_event', 'process_encounters', 'on_encounter'}
nodes = []
for node in source.body:
    if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in names for t in node.targets):
        nodes.append(node)
    elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Attribute) and isinstance(node.value.func.value, ast.Name) and node.value.func.value.id in names:
        nodes.append(node)
    elif isinstance(node, ast.ImportFrom) and node.module == 'domain_pack':
        nodes.append(node)  # Preserve the real configuration globals of extracted methods.
    elif isinstance(node, ast.FunctionDef) and node.name in functions:
        nodes.append(node)
    elif isinstance(node, ast.ClassDef) and node.name == 'AnimalHarness':
        nodes.append(ast.ClassDef(name='HarnessRules', bases=[], keywords=[], body=[m for m in node.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name in methods], decorator_list=[]))
__package__ = 'app.world'  # Extracted methods retain their real relative-import context.
exec(compile(ast.fix_missing_locations(ast.Module(body=nodes, type_ignores=[])), '<harness-rules>', 'exec'))


def test_clock_rate_rollover_and_phases():
    assert game_time(GAME_EPOCH) == {'day': '2026-01-01', 'hhmm': '00:00', 'phase': '夜晚'}
    assert game_time(GAME_EPOCH + 65)['hhmm'] == '00:13'
    assert game_time(GAME_EPOCH + 7200)['day'] == '2026-01-02'
    assert [game_time(GAME_EPOCH + h*300)['phase'] for h in (6,9,12,14,18,22)] == ['清晨','上午','中午','下午','傍晚','夜晚']


def test_rule_plan_complete_deterministic_and_concrete():
    kwargs = dict(animal={'habitat':'草原','diet':'食草'}, friends=[{'id':2,'name':'圆圆'}], day='2026-01-02', aid=3)
    plan = fallback_plan({'playfulness': {'value': 8}}, **kwargs)
    assert plan == fallback_plan({'playfulness': {'value': 8}}, **kwargs)
    assert 10 <= len(plan) <= 14
    minutes = lambda hm: int(hm[:2])*60+int(hm[3:])
    covered = [m for item in plan for m in range(minutes(item['start']),minutes(item['end'])+1)]
    assert covered == list(range(1440))
    assert next(p for p in plan if p['activity']=='friend')['label'] == '找圆圆玩'
    assert next(p for p in plan if p['activity']=='scenic')['address'] in world_map()['addressTiles']
    assert next(p for p in plan if p['activity']=='visit')['address'].split(':')[0] != 'grassland'
    assert HarnessRules.choose_activity({'satiety':20,'energy':80,'mood':80}, 'sleep', {}) == 'forage'
    assert HarnessRules.choose_activity({'satiety':80,'energy':20,'mood':80}, 'scenic', {}) == 'rest'


def test_perimeter_gates_collision_and_versions():
    world = world_map()
    assert world['version'] == 3
    for y in range(world['height']):
        for x in range(world['width']):
            if x in (0,world['width']-1) or y in (0,world['height']-1):
                assert world['layers']['collision'][y][x] == 1
                assert world['objects'][world['layers']['object'][y][x]]['type'] == 'fence'
    for sector in HABITAT_SECTOR.values():
        for x,y in world['gates'][sector]:
            assert world['layers']['collision'][y][x] == 0
            assert world['objects'][world['layers']['object'][y][x]]['type'] == 'gate'
    old = ROOT/'frontend/public/world-v2'
    for file in old.glob('chunk-*.json'):
        chunk = json.loads(file.read_text())
        for dy,row in enumerate(chunk['layers']['collision']):
            if chunk['y']+dy != 159:  # moved the old southern perimeter outward
                assert row == world['layers']['collision'][chunk['y']+dy][chunk['x']:chunk['x']+chunk['width']]


def test_destinations_safe_and_reachable():
    harness = HarnessRules()
    for sector, habitat in [(v,k) for k,v in HABITAT_SECTOR.items()]:
        animal = {'habitat': habitat}
        own = spawn_state(animal)
        for activity, item in [('scenic', {'address':'waterfall-valley:activity'}), ('visit', {'address':'grassland:activity'}), ('friend', {'friendId':2}), ('walk', {})]:
            if item.get('address') not in world_map()['addressTiles'] and activity == 'scenic':
                item['address'] = SCENIC_VISIT_ARENAS[0]
            own['scheduleItem'] = item
            goals, target = harness.destination_tiles(activity, own, {'1':own, '2':{'tile':[3,3]}}, 1, animal)
            assert goals and all(safe_destination(t) and is_walkable(*t,animal) for t in goals)
            assert find_path(own['tile'], goals, animal) or own['tile'] in goals
            if activity == 'friend': assert target == 2 and all(math.dist(t,[3,3]) <= 2 for t in goals)
    assert not find_path([3,3], [[1,3]], {'habitat':'草原'})


def test_manifest_hashes_and_atlas_v3():
    folder = ROOT/'frontend/public/world-v3-expansion'
    manifest = json.loads((folder/'manifest.json').read_text())
    assert manifest['atlas'] == '/atlases-v3-expansion/atlas-index.json'
    for chunk in manifest['chunks']:
        raw = (folder/Path(chunk['url']).name).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == chunk['sha256']
        assert len(raw) == chunk['bytes']
    atlas = json.loads((ROOT/'frontend/public/atlases-v3-expansion/atlas-index.json').read_text())
    assert atlas['version'] == 3 and 'gate' in atlas['tiles']['objects']


def test_snapshot_adapter_does_not_pollute_animals():
    harness = HarnessRules()
    expected_world = {'gameDate':'2037-01-21', 'weather':'sunny',
                      'weatherSeed':1110, 'season':'winter', 'activeEvent':None}
    class Pool:
        async def fetchrow(self, sql):
            assert sql == 'SELECT * FROM world_state WHERE id=1'
            return {'game_date':date(2037,1,21), 'weather':'sunny',
                    'weather_seed':1110, 'season':'winter'}
    class Redis:
        def __init__(self): self.values = {}
        async def get(self, key): return self.values.get(key)
        async def set(self, key, value): self.values[key] = value
    harness.pool, harness.redis = Pool(), Redis()
    async def get_snapshot(): return {'1': {'tile':[3,3], 'path':[]}}
    harness.get_snapshot = get_snapshot
    result = asyncio.run(harness.snapshot_payload())
    assert set(result) == {'animals','serverTime','gameTime','world'}
    assert set(result['animals']) == {'1'}
    assert {k: result['world'][k] for k in expected_world} == expected_world
    assert result['world']['resources'] and result['world']['workshop']
    assert result['animals']['1']['inventory'] == {'bag': {}, 'collection': {}, 'version': 0}
    assert result['animals']['1']['crafting'] is None
    assert json.loads(harness.redis.values['world:state']) == expected_world
    assert {k: asyncio.run(harness.snapshot_payload())['world'][k] for k in expected_world} == expected_world


def test_plan_generation_no_llm_and_game_date():
    class Pool:
        async def fetchrow(self, sql, *args):
            if 'daily_plans' in sql: return None
            return {'habitat':'草原','traits_now':{},'diet':'食草'}
        async def fetch(self, *args): return [{'id':2,'name':'圆圆'}]
        async def execute(self, sql, *args): self.saved = args
    harness = HarnessRules(); harness.pool = Pool()
    result = asyncio.run(harness.generate_plan(1, clock={'day':'2026-02-01'}))
    assert result['source'] == 'rules' and len(result['plan']) == 12
    assert harness.pool.saved[1] == date(2026,2,1)
    node = next(n for n in source.body if isinstance(n, ast.ClassDef) and n.name == 'AnimalHarness')
    reflection = next(m for m in node.body if isinstance(m, ast.AsyncFunctionDef) and m.name == 'reflect')
    assert 'local_now().date()' in ast.unparse(reflection)
    assert 'llm_json' not in ast.unparse(next(m for m in node.body if isinstance(m, ast.AsyncFunctionDef) and m.name == 'generate_plan'))


def test_encounter_memories_require_nearby_evidence():
    class Pool:
        def __init__(self): self.inserts = []
        @asynccontextmanager
        async def acquire(self):
            yield self
        @asynccontextmanager
        async def transaction(self):
            yield
        async def fetch(self, *args): return [{'id':1,'name':'甲'}, {'id':2,'name':'乙'}]
        async def execute(self, sql, *args):
            if 'INSERT INTO animal_memories' in sql: self.inserts.append(args)
    global FOOD_LABEL, local_now
    FOOD_LABEL = {'meat':'肉'}
    local_now = lambda: datetime.now(timezone.utc)
    harness = HarnessRules(); harness.pool = Pool()
    async def get_snapshot(): return {'1':{'tile':[3,3]},'2':{'tile':[20,20]}}
    harness.get_snapshot = get_snapshot
    event = {'id':1,'actor_id':1,'target_id':2,'action':'encounter_play','delta':{'distance':3.01}}
    asyncio.run(harness.remember_event(event)); assert not harness.pool.inserts
    event['delta']['distance'] = 3
    asyncio.run(harness.remember_event(event)); assert len(harness.pool.inserts) == 2
    harness.pool.inserts.clear(); event['action'] = 'play'
    asyncio.run(harness.remember_event(event)); assert not harness.pool.inserts
    for action, expected in [('visitor_feed','肉'),('visitor_soothe','轻声安抚'),('visitor_pet','温柔地抚摸'),('visitor_call','呼唤')]:
        event.update(action=action, delta={'foodId':'meat'})
        asyncio.run(harness.remember_event(event))
        assert expected in harness.pool.inserts[-1][4]
        assert '一位游客' in harness.pool.inserts[-1][4]
        assert 'meat' not in harness.pool.inserts[-1][4]


def test_sleeping_animals_never_enter_encounters():
    class Pool:
        async def fetchrow(self, *args):
            raise AssertionError('sleeping pair must not query relationships')
    harness = HarnessRules()
    harness.pool = Pool()
    for field in ('action', 'intent'):
        for sleeper in ('1', '2'):
            snapshot = {'1': {'tile':[3,3]}, '2': {'tile':[3,3]}}
            snapshot[sleeper][field] = 'sleep'
            asyncio.run(harness.process_encounters(snapshot))
            assert all('interaction' not in animal for animal in snapshot.values())


def test_old_rule_plans_regenerate_but_current_version_is_reused():
    class Pool:
        def __init__(self, version):
            self.version = version
            self.saved = None
        async def fetchrow(self, sql, *args):
            if 'daily_plans' in sql:
                return {'source':'rules', 'plan':[{'old':True}]*12,
                        'usage':{'rulesVersion':self.version}}
            return {'habitat':'草原', 'traits_now':{}, 'diet':'食草'}
        async def fetch(self, *args): return []
        async def execute(self, sql, *args):
            assert '"rulesVersion":"1.11.0"' in sql
            assert 'usage=EXCLUDED.usage' in sql
            self.saved = args
    for version in (None, '1.10.0', '1.11.0'):
        harness = HarnessRules()
        harness.pool = Pool(version)
        result = asyncio.run(harness.generate_plan(1, clock={'day':'2026-02-01'}))
        assert len(result['plan']) == 12
        if version == '1.11.0':
            assert harness.pool.saved is None
            assert result['plan'][0] == {'old':True}
        else:
            assert harness.pool.saved is not None
            assert all('activity' in item for item in result['plan'])
