"""Transactional garden overlay; never mutates world-v3 assets.

All mutators accept an asyncpg connection and open a transaction (a savepoint
when called inside a route transaction). Emit returned SSE/memory only AFTER
that outer transaction commits. Dates MUST come from snapshot.gameTime, not
wall time. Caller authenticates visitor_key; never trust a body user id.
"""
from __future__ import annotations

import json
import math
from datetime import date, timedelta
from typing import Callable

from app.domain.weather import weather_for_date
from app.world.geometry import is_walkable, world_map

CROPS = {
    'apple': {'satiety': 12, 'item_key': 'apple', 'label': '苹果树苗', 'days': 2, 'yield': 3},
    'carrot': {'satiety': 10, 'item_key': 'carrot', 'label': '胡萝卜', 'days': 1, 'yield': 2},
    'seed': {'satiety': 8, 'item_key': 'seed', 'label': '种子花', 'days': 1, 'yield': 2},
    'berry': {'satiety': 8, 'item_key': 'crop_berry', 'label': '浆果丛', 'days': 2, 'yield': 3},
    'grass': {'satiety': 8, 'item_key': 'grass', 'label': '牧草', 'days': 1, 'yield': 3},
}
FORAGE_WEIGHT = 0.3
# Explicit author bindings to existing v3 decorations/objects. V3 has no
# orchard veg-patch objects: use its first six fruit-tree footprints instead.
MEADOW_TILES = ((40, 92), (14, 57), (22, 95), (59, 67), (52, 95), (39, 100))


class PlantingError(ValueError):
    def __init__(self, detail: str, status_code: int = 409):
        super().__init__(detail)
        self.detail, self.status_code = detail, status_code


def visitor_key(user=None, device_id: str | None = None) -> str:
    if user is not None:
        return f"u:{int(user['id'])}"
    if not device_id or not device_id.strip():
        raise PlantingError('游客需要 deviceId', 400)
    return f'd:{device_id}'


def _identity(key: str):
    if key.startswith('u:') and key[2:].isdigit():
        return 'users', 'id', int(key[2:])
    if key.startswith('d:') and key[2:].strip():
        return 'devices', 'device_id', key[2:]
    raise PlantingError('无效访客身份', 400)


def plot_binding(region: str, index: int, animal=None) -> dict:
    if region not in ('meadow', 'orchard') or index not in range(6):
        raise PlantingError('无效地块', 404)
    if region == 'meadow':
        tiles = [list(MEADOW_TILES[index])]
        object_id = f'meadow-flower-bush-{index}'
    else:
        object_id = f'orchard-fruit-tree-{index}'
        tiles = world_map()['objects'][object_id]['tiles']
    occupied = {tuple(t) for t in tiles}
    adjacent = sorted({(x+dx, y+dy) for x, y in occupied
                       for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1))
                       if (x+dx, y+dy) not in occupied and is_walkable(x+dx, y+dy, animal)})
    return {'worldVersion': 3, 'objectId': object_id, 'tiles': tiles,
            'tile': tiles[0], 'interactTiles': [list(t) for t in adjacent]}


def serialize_plot(row) -> dict:
    result = dict(row)
    for key in ('planted_game_date', 'ready_game_date', 'last_growth_game_date'):
        if result.get(key):
            result[key] = result[key].isoformat()
    result.update(plot_binding(row['region'], row['plot_index']))
    result['sourceId'] = f"garden:{row['id']}"
    result['growthDays'] = CROPS[row['crop']]['days'] if row['crop'] else 0
    return result


async def list_plots(conn) -> list[dict]:
    return [serialize_plot(r) for r in await conn.fetch('SELECT * FROM garden_plots ORDER BY id')]


async def _locked_plot(conn, plot_id: int):
    row = await conn.fetchrow('SELECT * FROM garden_plots WHERE id=$1 FOR UPDATE', plot_id)
    if not row:
        raise PlantingError('地块不存在', 404)
    return row


async def _ensure_identity(conn, key: str):
    table, column, value = _identity(key)
    if table == 'devices':
        await conn.execute('INSERT INTO devices(device_id) VALUES($1) ON CONFLICT DO NOTHING', value)
    elif not await conn.fetchval('SELECT 1 FROM users WHERE id=$1', value):
        raise PlantingError('用户不存在', 401)
    return table, column, value


async def plant(conn, plot_id: int, crop: str, key: str, game_date: date) -> dict:
    if crop not in CROPS:
        raise PlantingError('无效作物', 400)
    async with conn.transaction():
        row = await _locked_plot(conn, plot_id)
        if row['state'] != 'empty':
            raise PlantingError('地块已种植')
        await _ensure_identity(conn, key)
        # Atomic upsert serializes quota across DIFFERENT plots and workers.
        count = await conn.fetchval('''INSERT INTO garden_daily_plantings(visitor_key,game_date,count)
            VALUES($1,$2,1) ON CONFLICT(visitor_key,game_date) DO UPDATE
            SET count=garden_daily_plantings.count+1 WHERE garden_daily_plantings.count<3
            RETURNING count''', key, game_date)
        if count is None:
            raise PlantingError('每天只能免费种植三块地')
        updated = await conn.fetchrow('''UPDATE garden_plots SET crop=$2,planted_by=$3,
            planted_game_date=$4,ready_game_date=$5,last_growth_game_date=$4,
            progress=0,remaining=$6,state='growing',version=version+1 WHERE id=$1 RETURNING *''',
            plot_id, crop, key, game_date, game_date+timedelta(days=CROPS[crop]['days']), CROPS[crop]['yield'])
    return {'plot': serialize_plot(updated), 'plantedToday': count, 'taskAction': 'plant'}


def growth_progress(progress: float, last_day: date, through_day: date,
                    required: int, weather: Callable[[date], str] = weather_for_date):
    """Credit each completed game day once, using THAT day's weather.

    Plant on D; at D+1 credit weather(D). Catch-up replays missed days and
    stops at maturity. Return (progress, last credited boundary, ready date).
    """
    boundary, ready = last_day, None
    while boundary < through_day and progress < required:
        progress += 1.5 if weather(boundary) == 'rain' else 1.0
        boundary += timedelta(days=1)
        if progress >= required:
            ready = boundary
    return min(progress, float(required)), boundary, ready


async def advance_growth(conn, game_date: date,
                         weather: Callable[[date], str] = weather_for_date) -> list[dict]:
    matured = []
    async with conn.transaction():
        rows = await conn.fetch("SELECT * FROM garden_plots WHERE state='growing' ORDER BY id FOR UPDATE")
        for row in rows:
            progress, boundary, ready = growth_progress(row['progress'], row['last_growth_game_date'],
                                                        game_date, CROPS[row['crop']]['days'], weather)
            if boundary == row['last_growth_game_date']:
                continue
            updated = await conn.fetchrow('''UPDATE garden_plots SET progress=$2,last_growth_game_date=$3,
                state=$4,ready_game_date=$5,version=version+1 WHERE id=$1 RETURNING *''', row['id'], progress, boundary,
                'ready' if ready else 'growing', ready or boundary+timedelta(days=1))
            if ready:
                matured.append(serialize_plot(updated))
    return matured


async def _clear(conn, plot_id, version):
    return await conn.fetchrow('''UPDATE garden_plots SET crop=NULL,planted_by=NULL,
        planted_game_date=NULL,ready_game_date=NULL,last_growth_game_date=NULL,
        progress=0,remaining=0,state='empty',version=version+1
        WHERE id=$1 AND version=$2 AND state='ready' RETURNING *''', plot_id, version)


def harvest_recipient(snapshot, row, item, amount):
    from . import workshop
    from app.world.geometry import animal_sector
    sector = 'grassland' if row['region'] == 'meadow' else 'forest'
    tile = plot_binding(row['region'], row['plot_index'])['tile']
    candidates = []
    for aid, own in snapshot.items():
        if not str(aid).isdigit() or not isinstance(own, dict) or animal_sector(own) != sector:
            continue
        bag = workshop.inventory(own)
        if workshop.can_add(bag, item, amount):
            distance = math.dist(own.get('pos') or own.get('tile') or [0, 0], tile)
            candidates.append((distance, int(aid), own))
    if not candidates:
        raise PlantingError('没有可接收全部收获的同栖息地动物或背包已满')
    _, aid, own = min(candidates, key=lambda candidate: candidate[:2])
    return aid, own


async def harvest(conn, plot_id: int, key: str, nickname: str = '游客', *,
                  snapshot: dict, animal_id: int | None = None) -> dict:
    """Body target is deliberately ignored; ownership is chosen by habitat/capacity/distance.

    Caller holds the world lock, commits the DB transaction, then publishes snapshot.
    Both harvest and animal_eat compare the version observed before mutation.
    """
    from . import workshop
    async with conn.transaction():
        row = await conn.fetchrow('SELECT * FROM garden_plots WHERE id=$1', plot_id)
        if not row:
            raise PlantingError('地块不存在', 404)
        if row['state'] != 'ready' or row['remaining'] < 1:
            raise PlantingError('作物尚未成熟或已被收获')
        crop, amount = row['crop'], row['remaining']
        item = CROPS[crop]['item_key']
        aid, own = harvest_recipient(snapshot, row, item, amount)
        empty = await _clear(conn, plot_id, row['version'])
        if empty is None:
            raise PlantingError('作物已被收获或偷吃，请重试')
        bag = workshop.inventory(own)
        if workshop.add_item(bag, item, amount) != amount:
            raise PlantingError('背包装不下全部收获')
        table, column, value = await _ensure_identity(conn, key)
        for visitor in sorted({key, row['planted_by']}):
            t, c, v = _identity(visitor)
            await conn.fetchrow(f'SELECT {c} FROM {t} WHERE {c}=$1 FOR UPDATE', v)
        await conn.execute(f'UPDATE {table} SET pick_count=pick_count+1 WHERE {column}=$1', value)
        await workshop.mirror(conn, aid, own)
        t, c, v = _identity(row['planted_by'])
        await conn.execute(f'UPDATE {t} SET keeper_points=keeper_points+2 WHERE {c}=$1', v)
        recipient_name = own.get('name')
        if not recipient_name:
            recipient_name = await conn.fetchval('SELECT name FROM animals WHERE id=$1', aid) or f'动物 #{aid}'
    event = {'type': 'crop_harvested', 'visitorKey': row['planted_by'], 'plotId': plot_id,
             'crop': crop, 'amount': amount, 'harvestedBy': key, 'nickname': nickname,
             'message': f"你种的{CROPS[crop]['label']}被{nickname}收获啦"}
    return {'plot': serialize_plot(empty), 'inventory': dict(bag), 'animalId': aid,
            'recipient_animal_id': aid, 'recipient_animal_name': recipient_name,
            'recipient_name': recipient_name, 'item_key': item, 'qty': amount,
            'message': f"收获的{CROPS[crop]['label']}×{amount} 送给了{recipient_name}",
            'food': crop, 'item': item, 'amount': amount, 'keeperPointsAwarded': 2,
            'planterKey': row['planted_by'], 'event': event, 'taskAction': 'harvest'}


async def forage_sources(conn, animal=None) -> list[dict]:
    """Temporary candidates; caller combines with ordinary sources weight=1.

    Do not insert into legacy sources (its regrowth would duplicate produce).
    Filter by diet/reachable paths at selection time, using existing logic.
    """
    rows = await conn.fetch("SELECT * FROM garden_plots WHERE state='ready' AND remaining>0 ORDER BY id")
    return [{'id': f"garden:{r['id']}", 'sourceId': f"garden:{r['id']}", 'plotId': r['id'],
             'food': r['crop'], 'label': CROPS[r['crop']]['label'], 'stock': r['remaining'],
             'weight': FORAGE_WEIGHT, 'region': r['region'],
             **plot_binding(r['region'], r['plot_index'], animal)} for r in rows]


async def animal_eat(conn, plot_id: int, animal_id: int) -> dict | None:
    """Consume one portion atomically. Caller persists returned importance=3 memory.

    No keeper points: those are awarded only on visitor harvest. No satiety
    changes here: caller uses existing forage settlement with returned food.
    """
    async with conn.transaction():
        row = await conn.fetchrow('SELECT * FROM garden_plots WHERE id=$1', plot_id)
        if not row or row['state'] != 'ready' or row['remaining'] < 1:
            return None
        t, c, v = _identity(row['planted_by'])
        nickname = await conn.fetchval('SELECT nickname FROM users WHERE id=$1', v) if t == 'users' else None
        if row['remaining'] == 1:
            updated = await _clear(conn, plot_id, row['version'])
        else:
            updated = await conn.fetchrow('''UPDATE garden_plots SET remaining=remaining-1,version=version+1
                WHERE id=$1 AND version=$2 AND state='ready' AND remaining>0 RETURNING *''', plot_id, row['version'])
        if updated is None:
            return None
    return {'food': row['crop'], 'amount': 1, 'animalId': animal_id, 'planterKey': row['planted_by'],
            'plot': serialize_plot(updated), 'memory': {
                'text': f"偷吃了{nickname or '游客'}种的{CROPS[row['crop']]['label']}", 'importance': 3}}
