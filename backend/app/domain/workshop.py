"""Deterministic production. Call mutators under lock:world:snapshot.

mirror participates in the caller's transaction; publish snapshots only after
commit. Runtime writes use copies so failed transactions never leak inventory.
Time arguments retain the old API: resource seconds, tick milliseconds (12x).
"""
import copy
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import random
import time
import uuid
from app.world.geometry import animal_sector, find_path, nearest_walkable, start_path, advance_movement

CONFIG = json.loads((Path(__file__).resolve().parents[1] / 'workshop_config.json').read_text())
REGION_DIR = Path(os.getenv('WORLD_REGION_DIR', str(Path(__file__).resolve().parents[3] / 'scripts/world/regions')))
if REGION_DIR.is_dir():
    points = [p for path in sorted(REGION_DIR.glob('*.json'))
              for p in json.loads(path.read_text()).get('resourcePoints', [])]
    if points:
        CONFIG['resources'] = points
CAPACITY = 30
ITEM_CAPACITY = 12
ITEMS = CONFIG['items']
RECIPES = CONFIG['recipes']
logger = logging.getLogger(__name__)


def _diagnose(harness, aid, event, **details):
    """Optional zero-cost hook used by the isolated acceptance harness."""
    sink = getattr(harness, '_workshop_diagnostic', None)
    if sink:
        sink(aid, event, details)


def inventory(own):
    raw = own.get('inventory', {})
    if 'bag' not in raw:
        collection = {k: v for k, v in raw.items() if k in ITEMS and ITEMS[k]['tier'] >= 3}
        raw = {'bag': {k: v for k, v in raw.items() if k not in collection},
               'collection': collection, 'version': 0}
        own['inventory'] = raw
    raw.setdefault('collection', {})
    raw.setdefault('version', 0)
    own.setdefault('crafting', None)
    return raw['bag']


def used_slots(bag):
    return sum(max(0, q) for q in bag.values())


def can_add(bag, item, qty=1):
    return qty >= 0 and used_slots(bag)+qty <= CAPACITY and bag.get(item, 0)+qty <= ITEM_CAPACITY


def add_item(bag, item, qty=1):
    amount = max(0, min(int(qty), CAPACITY-used_slots(bag), ITEM_CAPACITY-bag.get(item, 0)))
    if amount:
        bag[item] = bag.get(item, 0)+amount
    return amount


def efficiency(state, level=1):
    cfg = CONFIG['efficiency']
    weighted = sum(float(state.get(k, 75))/100*w for k, w in cfg['weights'].items())
    return max(cfg['minimum'], min(cfg['maximum'], weighted)) * min(cfg['levelCap'], 1+cfg['levelStep']*max(0, int(level)-1))


def _take(bag, inputs):
    for key, qty in inputs.items():
        bag[key] -= qty
        if not bag[key]:
            del bag[key]


def craft_result(bag, recipe, byproduct=False):
    """Compatibility pure transform; tier-three output belongs in collection."""
    spec = RECIPES[recipe]
    if any(bag.get(k, 0) < q for k, q in spec['inputs'].items()):
        return None
    result = dict(bag)
    _take(result, spec['inputs'])
    if spec['tier'] == 2 and not add_item(result, recipe):
        return None
    return result


def available_recipes(bag):
    return sorted(k for k in RECIPES if craft_result(bag, k) is not None)


def primary_deficit(bag, recipe):
    """Expand missing secondary inputs, sharing available primary stock."""
    needed = {}
    for key, qty in RECIPES[recipe]['inputs'].items():
        missing = max(0, qty-bag.get(key, 0)) if key in RECIPES else qty
        if key in RECIPES:
            for raw, count in RECIPES[key]['inputs'].items():
                needed[raw] = needed.get(raw, 0)+missing*count
        else:
            needed[key] = needed.get(key, 0)+missing
    return {k: q-bag.get(k, 0) for k, q in needed.items() if q > bag.get(k, 0)}


def _stable_shard(animal_id, size):
    """Process-independent shard for otherwise equal recipe candidates."""
    digest = hashlib.sha256(str(animal_id).encode()).digest()
    return int.from_bytes(digest[:8], 'big') % size


def _minimum_deficit(candidates, animal_id, near_tie=False):
    if not candidates:
        return None
    candidates.sort(key=lambda candidate: (candidate[0], candidate[1]))
    minimum = candidates[0][0]
    limit = minimum + 1 if near_tie else minimum
    tied = [key for deficit, key in candidates if deficit <= limit]
    return tied[_stable_shard(animal_id, len(tied))] if len(tied) > 1 else tied[0]


def target_recipe(bag, animal_id=0):
    # Eligibility remains the expanded primary-item quantity (<=6). Within
    # that set, the R1 near-tie band is one item above the minimum; this keeps
    # quantity-first selection while avoiding a structural single-target bias.
    eligible = []
    for key, spec in RECIPES.items():
        if spec['tier'] != 3:
            continue
        deficit = primary_deficit(bag, key)
        if sum(deficit.values()) <= 6:
            eligible.append((sum(deficit.values()), key))
    if eligible:
        return _minimum_deficit(eligible, animal_id, near_tie=True)
    # Secondary fallback remains a true equal-deficit tie, not a near-tie.
    candidates = [(sum(primary_deficit(bag, k).values()), k) for k, r in RECIPES.items()
                  if r['tier'] == 2 and bag.get(k, 0) < 3]
    return _minimum_deficit(candidates, animal_id)


def persistent_target(own, bag, animal_id):
    """Keep a target through intermediate inventory changes (R3)."""
    current = own.get('targetRecipe')
    if current in RECIPES:
        spec = RECIPES[current]
        if spec['tier'] == 3 and sum(primary_deficit(bag, current).values()) <= 6:
            return current
        if spec['tier'] == 2 and bag.get(current, 0) < 3:
            return current
    return target_recipe(bag, animal_id)


def next_recipe(bag, target):
    if not target:
        return None
    available = available_recipes(bag)
    if target in available:
        return target
    return next((k for k in sorted(RECIPES[target]['inputs'])
                 if k in available and bag.get(k, 0) < RECIPES[target]['inputs'][k]), None)


def roll_byproduct(rng=random):
    return rng.random() < CONFIG['byproductChance']


def pity_roll(misses, rng=random):
    hit = roll_byproduct(rng)  # Always draw, including guaranteed outcomes.
    hit = hit or misses >= 15
    return hit, 0 if hit else misses+1


def resource_state(previous=None, now=None):
    now = time.time() if now is None else now
    previous = list(previous.values()) if isinstance(previous, dict) else previous or []
    old = {p['id']: p for p in previous}
    result = []
    for spec in CONFIG['resources']:
        p = {**spec, **old.get(spec['id'], {})}
        p.setdefault('stock', 5)
        p.setdefault('refilledAt', now)
        steps = max(0, int((now-p['refilledAt'])//180))  # 36 game minutes at 12x
        if steps:
            p['stock'] = min(5, p['stock']+steps)
            p['refilledAt'] += steps*180
        p.setdefault('reservations', [])
        p.update(maxStock=5, reserved=len(p['reservations']), habitat=p.get('sector'))
        result.append(p)
    return result


def release_reservation(own, aid, resources):
    for p in resources:
        p['reservations'] = [x for x in p.get('reservations', []) if str(x) != str(aid)]
        p['reserved'] = len(p['reservations'])
    own.pop('resourceTarget', None)


def gather_destination(own, animal, resources, animal_id=0):
    bag = inventory(own)
    target = persistent_target(own, bag, animal_id)
    own['targetRecipe'] = target
    missing = primary_deficit(bag, target) if target else {}
    origin = own.get('pos') or own['tile']
    candidates = sorted((p for p in resources if p['item'] in missing and
                         p['stock']-len(p.get('reservations', [])) > 0 and can_add(bag, p['item'])),
                        key=lambda p: (math.dist(origin, p['tile'])*(1 if p['sector'] == animal_sector(animal) else 2), p['id']))
    for p in candidates:
        tile = nearest_walkable(p['tile'], animal)
        if tile and (math.dist(origin, tile) < 1 or find_path(origin, [tile], animal)):
            return p, list(tile)
    return None


async def mirror(conn, aid, own):
    """Full-own API. Caller owns world lock and transaction, including publication."""
    inventory(own)
    version = await conn.fetchval('''INSERT INTO animal_inventory_version(animal_id,version,crafting,pity,mood_day)
      VALUES($1,$2,$3::jsonb,$4,$5) ON CONFLICT(animal_id) DO UPDATE SET
      version=GREATEST(animal_inventory_version.version,$2-1)+1,
      crafting=EXCLUDED.crafting,pity=EXCLUDED.pity,mood_day=EXCLUDED.mood_day RETURNING version''',
      aid, own['inventory']['version']+1, json.dumps(own.get('crafting')), own.get('craftPity', 0), own.get('workshopMoodDay'))
    await conn.execute('DELETE FROM animal_inventory WHERE animal_id=$1', aid)
    rows = [(key, qty, location) for location in ('bag', 'collection')
            for key, qty in own['inventory'][location].items() if qty > 0]
    if rows:
        keys, quantities, locations = zip(*rows)
        await conn.execute('''INSERT INTO animal_inventory(animal_id,item_key,qty,location,version)
          SELECT $1, item_key, qty, location, $5
          FROM unnest($2::text[], $3::integer[], $4::text[]) WITH ORDINALITY AS items(item_key,qty,location,ord)
          ORDER BY ord''', aid, keys, quantities, locations, version)
    own['inventory']['version'] = version


def _animals(snapshot):
    return snapshot.get('animals', snapshot)


async def reconcile(conn, snapshot):
    """Run under world lock and caller transaction; return repaired snapshot."""
    animals = _animals(snapshot)
    aids = [int(a) for a in animals if str(a).isdigit()]
    rows = await conn.fetch(
        'SELECT * FROM animal_inventory_version WHERE animal_id=ANY($1::bigint[])', aids) if aids else []
    stored = {}
    if aids:
        for item in await conn.fetch(
                'SELECT animal_id,item_key,qty,location FROM animal_inventory WHERE animal_id=ANY($1::bigint[])', aids):
            stored.setdefault(item['animal_id'], []).append(item)
    for row in rows:
        aid = str(row['animal_id'])
        own = animals.get(aid, animals.get(row['animal_id']))
        if own is None:
            continue
        inventory(own)
        db = {'bag': {}, 'collection': {}, 'version': row['version']}
        for item in stored.get(row['animal_id'], []):
            db[item['location']][item['item_key']] = item['qty']
        if row['version'] >= own['inventory']['version']:
            if row['version'] == own['inventory']['version'] and db != own['inventory']:
                logger.warning('Inventory content mismatch at equal version animal=%s; DB wins', aid)
            own['inventory'] = db
            job = row['crafting']
            own['crafting'] = json.loads(job) if isinstance(job, str) else job
            own['craftPity'] = row['pity']
            own['workshopMoodDay'] = row['mood_day']
            if own['crafting']:
                own['crafting']['recovering'] = True
        else:
            await mirror(conn, row['animal_id'], own)
    known = {str(r['animal_id']) for r in rows}
    for aid, own in animals.items():
        if str(aid).isdigit() and str(aid) not in known:
            await mirror(conn, int(aid), own)
    return snapshot


def _copy_for_mutation(own):
    """Detach workshop-written fields, avoiding repeated copies of movement paths."""
    changed = own.copy()
    for key in ('inventory', 'state', 'crafting', 'completedIntentAt'):
        if key in own:
            changed[key] = copy.deepcopy(own[key])
    return changed


async def _save(harness, aid, own, changed):
    async with harness.pool.acquire() as conn, conn.transaction():
        await mirror(conn, aid, changed)
    own.clear()
    own.update(changed)


async def consume(harness, aid, own, tier):
    """tier=2 for pre-forage food, tier=1 for failed-forage fallback only."""
    bag = inventory(own)
    keys = sorted(k for k, q in bag.items() if q > 0 and ITEMS.get(k, {}).get('tier') == tier
                  and ITEMS[k].get('edible'))
    if not keys:
        return False
    changed = _copy_for_mutation(own)
    key = keys[0]
    _take(inventory(changed), {key: 1})
    changed['state']['satiety'] = min(100, changed['state']['satiety']+ITEMS[key]['satiety'])
    async with harness.pool.acquire() as conn, conn.transaction():
        await mirror(conn, aid, changed)
        await conn.execute('INSERT INTO animal_memories(animal_id,importance,content) VALUES($1,3,$2)', aid,
                           f"吃了背包里的{ITEMS[key]['label']}")
    own.clear()
    own.update(changed)
    return True


def admitted(state, recipe):
    hunger, energy = (45, 35) if RECIPES[recipe]['tier'] == 3 else (40, 30)
    return state['satiety'] >= hunger and state['energy'] >= energy


def station_assignment(snapshot):
    """Stable admission for all already-arrived contenders, independent of dict order."""
    animals = _animals(snapshot)
    occupied = {o['crafting']['station']: str(a) for a, o in animals.items()
                if isinstance(o, dict) and o.get('crafting') and o['crafting'].get('state') == 'crafting'
                and o['crafting'].get('station') is not None}
    waiting = sorted((o['workshopArrival'], int(a)) for a, o in animals.items()
                     if isinstance(o, dict) and o.get('workshopArrival') is not None
                     and str(a) not in occupied.values())
    assignments = {a: s for s, a in occupied.items()}
    free = [s for s in range(3) if s not in occupied]
    for (_, aid), station in zip(waiting, free):
        assignments[str(aid)] = station
    queue = [str(a) for _, a in waiting[len(free):len(free)+2]]
    return assignments, queue


async def cancel(conn, aid, own):
    """Release-only hook. Reserved inputs intentionally are not returned."""
    job = own.get('crafting')
    if job:
        await conn.execute('''INSERT INTO craft_log(craft_id,animal_id,recipe_key,started_at,status)
          VALUES($1,$2,$3,to_timestamp($4::double precision/1000),'cancelled') ON CONFLICT(craft_id) DO NOTHING''',
                           job['craft_id'], aid, job['recipe'], job['startedAt'])
        own['crafting'] = None
        own.pop('workshopArrival', None)
        await mirror(conn, aid, own)


async def _reward(conn, aid, changed, clock, source, item, quantity=1):
    from app.domain.growth import award_exp, as_day
    result = await award_exp(conn, aid, source, clock['day'])
    changed.update({k: result[k] for k in ('exp', 'level', 'expToNext', 'growthTitle')})
    await conn.execute('''INSERT INTO gather_stats_daily(game_date,animal_id,item_key,gathered,crafted_t2,crafted_t3)
      VALUES($1,$2,$3,$4,$5,$6) ON CONFLICT(game_date,animal_id,item_key) DO UPDATE SET
      gathered=gather_stats_daily.gathered+EXCLUDED.gathered,
      crafted_t2=gather_stats_daily.crafted_t2+EXCLUDED.crafted_t2,
      crafted_t3=gather_stats_daily.crafted_t3+EXCLUDED.crafted_t3''',
      as_day(clock['day']), aid, item, quantity if source == 'gather' else 0,
      int(source == 'craft2'), int(source == 'craft3'))
    return result.get('levelup')


async def _complete(harness, aid, own, clock, now, *, observations=None):
    changed = _copy_for_mutation(own)
    job = changed['crafting']
    recipe = job['recipe']
    spec = RECIPES[recipe]
    if spec['tier'] == 2 and not can_add(inventory(changed), recipe):
        return False  # Keep reserved inputs/progress until output fits.
    event = None
    async with harness.pool.acquire() as conn, conn.transaction():
        inserted = await conn.fetchval('''INSERT INTO craft_log(craft_id,animal_id,recipe_key,started_at,status,byproduct)
          VALUES($1,$2,$3,to_timestamp($4::double precision/1000),'done',false)
          ON CONFLICT(craft_id) DO NOTHING RETURNING craft_id''', job['craft_id'], aid, recipe, job['startedAt'])
        if not inserted:
            await reconcile(conn, {str(aid): changed})
        else:
            hit = False
            if spec['tier'] == 3:
                wall = changed['inventory']['collection']
                wall[recipe] = wall.get(recipe, 0)+1
                hit, changed['craftPity'] = pity_roll(changed.get('craftPity', 0))
                if hit:
                    wall['golden_acorn'] = wall.get('golden_acorn', 0)+1
                changed['state']['mood'] = min(100, changed['state']['mood']+5)
            else:
                add_item(inventory(changed), recipe)
            for key, cost in spec['cost'].items():
                changed['state'][key] = max(0, changed['state'][key]-cost)
            await conn.execute('UPDATE craft_log SET byproduct=$2 WHERE craft_id=$1', job['craft_id'], hit)
            changed['crafting'] = None
            changed.pop('workshopArrival', None)
            if spec['tier'] == 3 or (changed.get('targetRecipe') == recipe and inventory(changed).get(recipe, 0) >= 3):
                changed['targetRecipe'] = None
            changed.setdefault('completedIntentAt', {})['craft'] = now/1000
            message = f"做出{ITEMS[recipe]['label']}啦！"
            changed.update(craftDoneBubble=message, craftDoneAt=int(now))
            await conn.execute('INSERT INTO animal_memories(animal_id,importance,content) VALUES($1,3,$2)', aid, message)
            levelup = await _reward(conn, aid, changed, clock, 'craft3' if spec['tier'] == 3 else 'craft2', recipe)
            await mirror(conn, aid, changed)
            _diagnose(harness, aid, 'craft_complete', recipe=recipe,
                      target=own.get('targetRecipe'))
            event = {'type': 'craft_done', 'animalId': aid, 'recipe': recipe, 'item': recipe,
                     'amount': 1, 'byproduct': hit, 'inventory': changed['inventory'], 'message': message}
    own.clear()
    own.update(changed)
    if event:
        harness._workshop_events.append(event)
        if observations is not None:
            from .interactions import craft_observation
            observations.append(craft_observation(event, own))
        if levelup:
            harness._workshop_events.append(levelup)
    return True


def _queue_ready_tier3(harness, aid, own, now):
    target = own.get('targetRecipe')
    if target not in RECIPES or RECIPES[target]['tier'] != 3 or not admitted(own['state'], target):
        return
    if craft_result(inventory(own), target) is None:
        return
    own['workshopArrival'] = now
    snapshot = getattr(harness, '_workshop_snapshot', None) or {str(aid): own}
    assignments, queue = station_assignment(snapshot)
    if str(aid) not in assignments and str(aid) not in queue:
        own.pop('workshopArrival', None)


async def recover(harness, snapshot, clock, now=None, *, observations=None):
    """Complete committed in-flight jobs once during locked startup recovery."""
    now = time.time()*1000 if now is None else now
    for aid, own in _animals(snapshot).items():
        job = own.get('crafting')
        if job and (job.get('progress', 0) >= 1 or job.get('endsAt', float('inf')) <= now):
            await _complete(harness, int(aid), own, clock, now, observations=observations)


async def tick(harness, aid, own, animal, activity, clock, resources, now=None, *, observations=None):
    now = time.time()*1000 if now is None else now
    inventory(own)
    state = own['state']
    # Daily decoration bonus is persisted with inventory, preventing restart replay.
    if own.get('workshopMoodDay') != clock['day']:
        changed = _copy_for_mutation(own)
        bonus = min(6, sum(ITEMS.get(k, {}).get('mood', 0) for k, q in inventory(changed).items() if q > 0))
        changed['state']['mood'] = min(100, changed['state']['mood']+bonus)
        changed['workshopMoodDay'] = clock['day']
        await _save(harness, aid, own, changed)
        state = own['state']
    job = own.get('crafting')
    if job and job.get('state') == 'paused':
        own['phaseLabel'] = '暂停加工 · 去吃饭休息啦'
    if job and (job.get('progress', 0) >= 1 or
                (job.get('recovering') and job.get('endsAt', float('inf')) <= now)):
        return await _complete(harness, aid, own, clock, now, observations=observations)
    if job and (state['satiety'] < 30 or state['energy'] < 20):
        changed = _copy_for_mutation(own)
        changed['crafting'].update(state='paused', station=None, checkedAt=now)
        changed.pop('workshopArrival', None)
        await _save(harness, aid, own, changed)
        job = own['crafting']
    if not job and own.get('intent') != 'craft':
        own.pop('workshopArrival', None)
    queued = own.get('workshopArrival') is not None and not job
    if ((queued and state['satiety'] >= 35 and state['energy'] >= 25) or
            (job and activity not in {'forage', 'rest', 'sleep', 'drink'} and
             state['satiety'] >= 35 and state['energy'] >= 25)):
        # An admitted queue position survives schedule boundaries. In-flight jobs
        # retain the existing survival/scheduled-meal behavior; queue-full animals
        # never retain an arrival.
        activity = 'craft'
    if activity not in {'gather', 'craft'} or state['satiety'] < 35 or state['energy'] < 25:
        if activity in {'gather', 'craft'}:
            _diagnose(harness, aid, activity + '_blocked', reason='survival',
                      satiety=state['satiety'], energy=state['energy'])
        release_reservation(own, aid, resources)
        if job:
            changed = _copy_for_mutation(own)
            changed['crafting'].update(checkedAt=now, station=None, state='paused')
            changed.pop('workshopArrival', None)
            await _save(harness, aid, own, changed)
        else:
            own.pop('workshopArrival', None)
        return False
    bag = inventory(own)
    target = persistent_target(own, bag, aid)
    own['targetRecipe'] = target
    _diagnose(harness, aid, activity + '_intent', target=target, bag=dict(bag))
    recipe = job['recipe'] if job else next_recipe(bag, target)
    missing = primary_deficit(bag, target) if target else {}
    bag_blocked = used_slots(bag) >= CAPACITY or any(bag.get(item, 0) >= ITEM_CAPACITY for item in missing)
    if recipe and (admitted(state, recipe) or (job and job['state'] == 'crafting')) and (
            job or activity == 'craft' or not missing or bag_blocked):
        activity = 'craft'
    elif job:
        return False
    else:
        activity = 'gather'
    if activity == 'gather':
        own.pop('workshopArrival', None)
        if state['satiety'] < 50 or state['energy'] < 40:
            _diagnose(harness, aid, 'gather_blocked', reason='admission',
                      satiety=state['satiety'], energy=state['energy'])
            release_reservation(own, aid, resources)
            return False
        p = next((p for p in resources if p['id'] == own.get('resourceTarget')
                  and str(aid) in p.get('reservations', [])), None)
        missing = primary_deficit(bag, target) if target else {}
        if p and (p['item'] not in missing or not can_add(bag, p['item'])):
            release_reservation(own, aid, resources)
            p = None
        if p is None:
            chosen = gather_destination(own, animal, resources, aid)
            if not chosen:
                _diagnose(harness, aid, 'gather_blocked', reason='no_resource',
                          target=target, missing=missing)
                release_reservation(own, aid, resources)
                return False
            p, tile = chosen
            release_reservation(own, aid, resources)
            p.setdefault('reservations', []).append(str(aid))
            p['reserved'] = len(p['reservations'])
            own['resourceTarget'] = p['id']
            start_path(own, [tile], animal)
        own.update(intent='gather', intentLabel='采集', intentIcon='🌿')
        arrived = advance_movement(own)
        own.update(action='rest' if arrived else 'move', phase='acting' if arrived else 'moving', phaseLabel='采集中' if arrived else '去采集')
        if arrived:
            changed = _copy_for_mutation(own)
            amount = add_item(inventory(changed), p['item'], min(random.randint(1, 2), p['stock']-p['reserved']+1))
            if amount:
                _diagnose(harness, aid, 'gather_success', item=p['item'], amount=amount,
                          target=target)
                changed.setdefault('completedIntentAt', {})['gather'] = now/1000
                async with harness.pool.acquire() as conn, conn.transaction():
                    await conn.execute('INSERT INTO animal_memories(animal_id,importance,content) VALUES($1,3,$2)', aid, f"采集了{ITEMS[p['item']]['label']}×{amount}")
                    event = await _reward(conn, aid, changed, clock, 'gather', p['item'], amount)
                    await mirror(conn, aid, changed)
                own.clear()
                own.update(changed)
                p['stock'] -= amount
                if event:
                    harness._workshop_events.append(event)
            release_reservation(own, aid, resources)
        return True
    release_reservation(own, aid, resources)
    tile = nearest_walkable(CONFIG['workshop']['tile'], animal)
    if not tile:
        return False
    if own.get('intent') != 'craft':
        start_path(own, [tile], animal)
    own.update(intent='craft', intentLabel='加工', intentIcon='🔨')
    arrived = advance_movement(own) and math.dist(own.get('pos') or own['tile'], tile) < 1
    own.update(action='rest' if arrived else 'move', phase='acting' if arrived else 'moving', phaseLabel='加工中' if arrived else '去工坊')
    if not arrived:
        return True
    own.setdefault('workshopArrival', now)
    snapshot = getattr(harness, '_workshop_snapshot', None) or {str(aid): own}
    assignments, queue = station_assignment(snapshot)
    station = assignments.get(str(aid))
    if station is None:
        own['phaseLabel'] = '等待工位'
        if str(aid) not in queue:
            _diagnose(harness, aid, 'craft_blocked', reason='queue_full', recipe=recipe)
            own.pop('workshopArrival', None)
            return False
        _diagnose(harness, aid, 'craft_blocked', reason='queued', recipe=recipe)
        return True
    changed = _copy_for_mutation(own)
    job = changed.get('crafting')
    if not job:
        if recipe not in available_recipes(inventory(changed)):
            _diagnose(harness, aid, 'craft_blocked', reason='inputs', recipe=recipe,
                      bag=dict(inventory(changed)))
            return False
        _take(inventory(changed), RECIPES[recipe]['inputs'])
        changed['crafting'] = job = {'craft_id': str(uuid.uuid4()), 'recipe': recipe,
            'reserved': dict(RECIPES[recipe]['inputs']), 'progress': 0, 'state': 'crafting',
            'station': station, 'startedAt': now, 'checkedAt': now}
        _diagnose(harness, aid, 'craft_admitted', recipe=recipe, station=station,
                  target=changed.get('targetRecipe'))
        # Opening a job happens during this tick, so that tick contributes its
        # game-minute quantum just like every subsequent crafting tick.
        elapsed = float(getattr(harness, 'interval', 0)) / 5
    else:
        elapsed = max(0, now-job.get('checkedAt', now))/5000 if job['state'] == 'crafting' else 0
    job.update(state='crafting', station=station, checkedAt=now, recovering=False)
    job['progress'] += elapsed*efficiency(state, own.get('level', 1))/RECIPES[recipe]['minutes']
    changed['actionAnim'] = 'sparkle'
    await _save(harness, aid, own, changed)
    if job['progress'] >= 1 and await _complete(harness, aid, own, clock, now, observations=observations):
        if RECIPES[recipe]['tier'] == 2 and not own.get('crafting'):
            # The animal is already at the workshop. Claim only an available
            # FIFO position; do not count the same tick toward two jobs.
            _queue_ready_tier3(harness, aid, own, now)
    return True
