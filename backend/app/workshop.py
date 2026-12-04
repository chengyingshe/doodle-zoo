"""Zero-model resource rules. Snapshot is authoritative; DB inventory is an audit mirror.

All runtime mutators are called under lock:world:snapshot. Times are Unix ms;
game minutes are converted using the existing 12x world clock.
"""
import json
import math
import random
import time
from pathlib import Path
from .world import animal_sector, find_path, nearest_walkable, start_path, advance_movement

CONFIG = json.loads(Path(__file__).with_name('workshop_config.json').read_text())
# Region packs override bundled defaults. Adding a point requires JSON only.
import os
REGION_DIR = Path(os.getenv('WORLD_REGION_DIR', str(Path(__file__).resolve().parents[2] / 'scripts/world/regions')))
if REGION_DIR.is_dir():
    CONFIG['resources'] = [point for path in sorted(REGION_DIR.glob('*.json'))
                           for point in json.loads(path.read_text()).get('resourcePoints', [])]
CAPACITY = 20
ITEMS = CONFIG['items']
RECIPES = CONFIG['recipes']


def inventory(own):
    own.setdefault('crafting', None)
    return own.setdefault('inventory', {})


def used_slots(bag):
    return sum(q > 0 for q in bag.values())


def can_add(bag, item):
    return bag.get(item, 0) > 0 or used_slots(bag) < CAPACITY


def add_item(bag, item, qty=1):
    if qty <= 0 or not can_add(bag, item):
        return False
    bag[item] = bag.get(item, 0) + qty
    return True


def efficiency(state, level=1):
    cfg = CONFIG['efficiency']
    normalized = sum(max(0, min(100, float(state.get(k, 75)))) / 100 * w
                     for k, w in cfg['weights'].items())
    status = cfg['minimum'] + (1-cfg['minimum']) * normalized
    return status * min(cfg['levelCap'], 1+cfg['levelStep']*max(0, int(level)-1))


def craft_result(bag, recipe, byproduct=False):
    """Atomic exact-input transform; failure never consumes anything."""
    spec = RECIPES[recipe]
    if any(bag.get(k, 0) < q for k, q in spec['inputs'].items()):
        return None
    result = dict(bag)
    for k, q in spec['inputs'].items():
        result[k] -= q
        if not result[k]:
            del result[k]
    if not add_item(result, recipe):
        return None
    if byproduct and not add_item(result, 'golden_acorn'):
        return None
    return result


def available_recipes(bag):
    # Reserve a slot for every possible byproduct before starting; never lose it.
    return [k for k, r in RECIPES.items()
            if craft_result(bag, k, r['tier'] == 3) is not None]


def roll_byproduct(rng=random):
    return rng.random() < CONFIG['byproductChance']


def resource_state(previous=None, now=None):
    now = time.time() if now is None else now
    old = {p['id']: p for p in previous or []}
    result = []
    for spec in CONFIG['resources']:
        p = {**spec, **old.get(spec['id'], {})}
        p.setdefault('stock', 5)
        p.setdefault('refilledAt', now)
        steps = max(0, int((now-p['refilledAt'])//60))
        if steps:
            p['stock'] = min(5, p['stock']+steps)
            p['refilledAt'] += steps*60
        p['maxStock'] = 5
        result.append(p)
    return result


def gather_destination(own, animal, resources):
    bag = inventory(own)
    if used_slots(bag) >= CAPACITY:
        return None
    origin = own.get('pos', own['tile'])
    candidates = sorted((p for p in resources if p['stock'] > 0 and can_add(bag, p['item'])),
                        key=lambda p: (p['sector'] != animal_sector(animal), math.dist(origin, p['tile'])))
    for p in candidates:
        tile = nearest_walkable(p['tile'], animal)
        if tile and (math.dist(origin, tile) < 1 or find_path(origin, [tile], animal)):
            return p, list(tile)
    return None


async def mirror(conn, aid, bag):
    await conn.execute('DELETE FROM animal_inventory WHERE animal_id=$1', aid)
    for key, qty in bag.items():
        if qty > 0:
            await conn.execute('INSERT INTO animal_inventory(animal_id,item_key,qty) VALUES($1,$2,$3)', aid, key, qty)


async def settle(harness, aid, own, clock, activity, recipe=None, amount=0):
    from .growth import award_exp
    bag = inventory(own)
    message = (f"在{own.get('habitat', '园中')}采集了{ITEMS[own['gatherItem']]['label']}"
               if activity == 'gather' else f"做出{ITEMS[recipe]['label']}啦！")
    async with harness.pool.acquire() as conn, conn.transaction():
        await mirror(conn, aid, bag)
        await conn.execute('INSERT INTO animal_memories(animal_id,importance,content) VALUES($1,3,$2)', aid, message)
        result = await award_exp(conn, aid, 'gather' if activity == 'gather' else ('craft3' if RECIPES[recipe]['tier'] == 3 else 'craft2'), clock['day'])
        if recipe:
            await conn.execute('INSERT INTO craft_log(animal_id,recipe_key,byproduct) VALUES($1,$2,$3)', aid, recipe, bool(amount))
    own.update({k: result[k] for k in ('exp', 'level', 'expToNext', 'growthTitle')})
    if result.get('levelup'):
        harness._workshop_events.append(result['levelup'])
    if recipe:
        own['craftDoneBubble'] = message
        own['craftDoneAt'] = int(time.time()*1000)
        harness._workshop_events.append({'type': 'craft_done', 'animalId': aid, 'recipe': recipe,
            'item': recipe, 'amount': 1, 'byproduct': bool(amount), 'inventory': dict(bag), 'message': message})


async def tick(harness, aid, own, animal, activity, clock, resources, now=None):
    """Return True when the resource activity owns this tick (after survival choice)."""
    now = time.time()*1000 if now is None else now
    bag = inventory(own)
    job = own.get('crafting')
    if activity not in {'gather', 'craft'}:
        # Inputs aren't removed until completion. Interrupted work resumes later;
        # pause elapsed work so hunger/rest can never finish work remotely.
        if job:
            job['endsAt'] += max(0, now-job.get('checkedAt', now))
            job['checkedAt'] = now
        return False
    state = own['state']
    if state['satiety'] < 35 or state['energy'] < 25:
        return False
    if job:
        activity = 'craft'
    elif activity == 'gather' and available_recipes(bag):
        activity = 'craft'
    if activity == 'gather':
        if state['satiety'] < 50 or state['energy'] < 40 or used_slots(bag) >= CAPACITY:
            return False
        target = next((p for p in resources if p['id'] == own.get('resourceTarget') and p['stock'] > 0), None)
        if own.get('intent') != 'gather' or target is None:
            chosen = gather_destination(own, animal, resources)
            if not chosen:
                return False
            target, tile = chosen
            own['resourceTarget'] = target['id']
            start_path(own, [tile], animal)
        own.update(intent='gather', intentLabel='采集', intentIcon='🌿')
        arrived = advance_movement(own)
        own.update(action='rest' if arrived else 'move', phase='acting' if arrived else 'moving', phaseLabel='采集中' if arrived else '去采集')
        if arrived:
            amount = min(target['stock'], random.randint(1, 2))
            if add_item(bag, target['item'], amount):
                target['stock'] -= amount
                own['gatherItem'] = target['item']
                own.setdefault('completedIntentAt', {})['gather'] = now/1000
                await settle(harness, aid, own, clock, 'gather')
            own.pop('resourceTarget', None)
        return True
    if not job:
        choices = available_recipes(bag)
        if not choices:
            return await tick(harness, aid, own, animal, 'gather', clock, resources, now)
        recipe = max(choices, key=lambda k: RECIPES[k]['tier'])
    else:
        recipe = job['recipe']
    tile = nearest_walkable(CONFIG['workshop']['tile'], animal)
    if own.get('intent') != 'craft':
        start_path(own, [tile], animal)
    own.update(intent='craft', intentLabel='加工', intentIcon='🔨')
    arrived = advance_movement(own) and math.dist(own.get('pos', own['tile']), tile) < 1
    own.update(action='rest' if arrived else 'move', phase='acting' if arrived else 'moving', phaseLabel='加工中' if arrived else '去工坊')
    if not arrived:
        if job:
            job['endsAt'] += max(0, now-job.get('checkedAt', now))
            job['checkedAt'] = now
        return True
    if not job:
        duration = RECIPES[recipe]['minutes'] * 5000 / efficiency(state, own.get('level', 1))
        own['crafting'] = job = {'recipe': recipe, 'startedAt': now, 'endsAt': now+duration, 'checkedAt': now}
    job['checkedAt'] = now
    own['actionAnim'] = 'sparkle'
    if now >= job['endsAt']:
        byproduct = RECIPES[recipe]['tier'] == 3 and roll_byproduct()
        result = craft_result(bag, recipe, byproduct)
        if result is not None:
            own['inventory'] = result
            for key, cost in RECIPES[recipe]['cost'].items():
                state[key] = max(0, state[key]-cost)
            own.setdefault('completedIntentAt', {})['craft'] = now/1000
            await settle(harness, aid, own, clock, 'craft', recipe, int(byproduct))
        own['crafting'] = None
    return True
