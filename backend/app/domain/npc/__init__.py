"""Scheduled NPCs; only patrol windows touch stocks or scan the in-memory roster."""
from datetime import date

from app.domain.core import apply_environment_state
from ..interactions import NPC_NAMES, persist
from ..legacy import FOOD_LABEL, SOURCE_MAP, _ensure_and_refresh_sources, main_foods, take_source_food
from app.world.geometry import tiles_of_address

# One serving/check per window, including after a restart. No catch-up patrols.
ROUNDS = {'keeper': ('08:00', '15:00'), 'vet': ('10:00', '17:00')}
ROLE_IDS = {'director': 1, 'keeper': 2, 'vet': 3}
ROUTES = {
    'director': ('town:social', 'town:social', 'meadow:social', 'orchard:activity'),
    'keeper': ('town:social', 'grassland:activity', 'bamboo:activity', 'forest:activity'),
    'vet': ('town:social', 'pond:activity', 'snow:activity', 'rainforest:activity'),
}
ICONS = {'director': '🧑‍🌾', 'keeper': '🧺', 'vet': '🤍'}


def markers(hhmm):
    hour = int(hhmm[:2])
    section = 0 if hour < 6 or hour >= 21 else 1 if hour < 11 else 2 if hour < 16 else 3
    def spread_tile(address, role_id):
        tiles = tiles_of_address(address) or tiles_of_address('town:social')
        chosen = [tiles[0]]
        while len(chosen) < 3:
            chosen.append(max(tiles, key=lambda t: min(max(abs(t[0] - c[0]), abs(t[1] - c[1])) for c in chosen)))
        return chosen[role_id - 1]
    return [dict(id=ROLE_IDS[role], role=role, name=NPC_NAMES[ROLE_IDS[role]], icon=ICONS[role],
                 tile=spread_tile(route[section], ROLE_IDS[role]))
            for role, route in ROUTES.items()]


def note(kind, role, *, habitat='小镇', target=None, variant=0, **params):
    return dict(event_type=kind, actor_type='npc', actor_id=ROLE_IDS[role], target_id=target,
                habitat=habitat, variant=variant, params=params)


def eligible(snapshot, animals, role, excluded):
    options = []
    for aid, animal in animals.items():
        own = snapshot.get(str(aid), {})
        state = own.get('state')
        if aid in excluded or not state or own.get('action') == 'sleep' or own.get('_migrationTick'):
            continue
        satiety, mood, energy = (float(state.get(key, 100)) for key in ('satiety','mood','energy'))
        if role == 'keeper' and satiety < 40:
            options.append((satiety, aid, animal, own))
        elif role == 'vet' and (mood < 55 or energy < 30):
            options.append((min(mood, energy), aid, animal, own))
    return sorted(options, key=lambda x: (x[0], x[1]))


async def patrol(harness, clock, snapshot, animals):
    hhmm = clock['hhmm']
    windows = [(role, i, start) for role, times in ROUNDS.items() for i, start in enumerate(times)
               if hhmm[:2] == start[:2]]
    if not windows:
        return []
    day = date.fromisoformat(clock['day'])
    cached = getattr(harness, '_npc_round', None)
    key = (day, hhmm[:2])
    if cached == key:
        return []
    rows = []
    for role, slot, _ in windows:
        async with harness.pool.acquire() as conn, conn.transaction():
            claimed = await conn.fetchval('''INSERT INTO npc_rounds(game_day,role,slot) VALUES($1,$2,$3)
                ON CONFLICT DO NOTHING RETURNING slot''', day, role, slot)
            if claimed is None:
                continue
            # At most one visit per animal per game day; exclude the previous
            # day's final vet visit as well to guarantee a cross-day cooldown.
            prior = await conn.fetch('''SELECT animal_id FROM npc_rounds WHERE role=$2 AND animal_id IS NOT NULL
                AND (game_day=$1 OR ($2='vet' AND game_day=$1-1 AND slot=1))''', day, role)
            candidates = eligible(snapshot, animals, role, {r['animal_id'] for r in prior})
            if not candidates:
                continue
            stocks = {}
            if role == 'keeper':
                await _ensure_and_refresh_sources(conn)
                stocks = {r['id']: r['stock'] for r in await conn.fetch('SELECT id,stock FROM sources')}
            for score, aid, animal, own in candidates:
                habitat = own.get('habitat') or animal.get('habitat') or ''
                params = {'target_name': animal['name']}
                if role == 'keeper':
                    foods = main_foods(animal)
                    sid = next((sid for sid in sorted(stocks, key=lambda sid: (habitat not in SOURCE_MAP.get(sid, {}).get('habitats', []), sid))
                                if stocks[sid] > 0 and SOURCE_MAP.get(sid, {}).get('food') in foods), None)
                    if sid is None or await take_source_food(conn, sid) is None:
                        continue
                    food = SOURCE_MAP[sid]['food']
                    params.update(food=FOOD_LABEL[food], food_id=food, source_id=sid)
                    variant = 2 if own['state'].get('energy',100) < 30 else 0 if score < 20 else 1
                    kind, rule, only = 'keeper_feed', 'feed_main', None
                else:
                    state = own['state']
                    variant = 0 if state.get('mood',100) < 45 else 1 if state.get('energy',100) < 30 else 2
                    kind, rule, only = 'vet_comfort', 'soothe', {'mood'}
                updated = dict(own['state'])
                params['changes'] = apply_environment_state(updated, rule, only=only)
                await conn.execute('UPDATE npc_rounds SET animal_id=$4 WHERE game_day=$1 AND role=$2 AND slot=$3', day, role, slot, aid)
                event_rows = await persist(conn, clock, [note(kind, role, habitat=habitat, target=aid, variant=variant, **params)], details=True, strict=True)
                break
            else:
                continue
        own['state'].update(updated)
        rows.extend(event_rows)
    harness._npc_round = key
    return rows
