"""Snapshot-locked workshop APIs. Public reads never expose visitor identities."""
from copy import deepcopy
import json
from datetime import datetime
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Body, Depends, HTTPException, Request
from .auth import get_current_user_optional
from .garden_routes import identity
from .domain import workshop
from .domain import interactions

router = APIRouter(prefix='/api/animals')


def business_date(now=None):
    return (now or datetime.now(ZoneInfo('Asia/Shanghai'))).astimezone(ZoneInfo('Asia/Shanghai')).date()


def payload(aid, own):
    normalized = deepcopy(own)
    bag = dict(workshop.inventory(normalized))
    inv = normalized['inventory']
    return {'animalId': aid, 'inventory': bag, 'bag': bag,
            'collection': dict(inv.get('collection', {})), 'version': inv.get('version', 0),
            'crafting': own.get('crafting'), 'capacity': workshop.CAPACITY,
            'usedSlots': workshop.used_slots(bag), 'items': workshop.ITEMS, 'recipes': workshop.RECIPES}


async def help_item(request, own):
    from .world.geometry import animal_sector
    raw = await request.app.state.redis.get('world:resources')
    resources = workshop.resource_state(json.loads(raw) if raw else [])
    choices = [p for p in resources if p.get('sector', p.get('habitat')) == animal_sector(own)]
    return min(choices, key=lambda p: (-p.get('stock', 0), p['id']))['item'] if choices else None


async def help_status(conn, key, aid, day, bag, item):
    helped = bool(key and await conn.fetchval(
        'SELECT 1 FROM help_gather_log WHERE visitor_key=$1 AND animal_id=$2 AND biz_date=$3', key, aid, day))
    count = await conn.fetchval('SELECT count(*) FROM help_gather_log WHERE animal_id=$1 AND biz_date=$2', aid, day)
    state = ('helped_today' if helped else 'daily_limit' if count >= 3 else
             'bag_full' if item is None or not workshop.can_add(bag, item) else 'available')
    return {'state': state, 'remaining': max(0, 3-count) if state == 'available' else 0,
            'helpedToday': helped, 'dailyCount': count, 'dailyLimit': 3}


@router.get('/{animal_id}/inventory')
async def get_inventory(request: Request, animal_id: int, deviceId: str | None = None,
                        user=Depends(get_current_user_optional)):
    snapshot = await request.app.state.harness.get_snapshot()
    own = snapshot.get(str(animal_id))
    if own is None:
        raise HTTPException(404, '动物不存在')
    result = payload(animal_id, own)
    key = identity(user, deviceId) if user is not None or deviceId else None
    status = await help_status(request.app.state.pool, key, animal_id, business_date(), result['bag'],
                               await help_item(request, own))
    result.update(helpedToday=status['helpedToday'], helpGather=status)
    return result


@router.post('/{animal_id}/help-gather')
async def help_gather(request: Request, animal_id: int, body: dict = Body(default={}), user=Depends(get_current_user_optional)):
    from .domain.affinity import award_affinity
    from .world.animal_harness import game_date, game_time
    key = identity(user, body.get('deviceId'))
    harness = request.app.state.harness
    # The DB-first affinity/inventory transaction can exceed 30s on a loaded
    # host. Keep ownership through publication instead of failing after commit.
    async with request.app.state.redis.lock('lock:world:snapshot', timeout=120, blocking_timeout=20):
        snapshot = deepcopy(await harness.get_snapshot())
        async with request.app.state.pool.acquire() as conn, conn.transaction():
            await workshop.reconcile(conn, snapshot)
        own = snapshot.get(str(animal_id))
        if own is None:
            raise HTTPException(404, '动物不存在')
        bag = workshop.inventory(own)
        item = await help_item(request, own)
        day = business_date()
        async with request.app.state.pool.acquire() as conn, conn.transaction():
            await conn.execute('SELECT pg_advisory_xact_lock($1::bigint)', animal_id)
            status = await help_status(conn, key, animal_id, day, bag, item)
            if status['state'] != 'available':
                raise HTTPException(409, {'code': status['state'], 'helpGather': status})
            accepted = await conn.fetchval('''INSERT INTO help_gather_log(visitor_key,animal_id,biz_date)
                VALUES($1,$2,$3) ON CONFLICT DO NOTHING RETURNING 1''', key, animal_id, day)
            if not accepted:
                raise HTTPException(409, {'code': 'helped_today'})
            if workshop.add_item(bag, item) != 1:
                raise HTTPException(409, {'code': 'bag_full'})
            affinity = await award_affinity(conn, key, animal_id, 'help_gather', game_date())
            await workshop.mirror(conn, animal_id, own)
            status = await help_status(conn, key, animal_id, day, bag, item)
        await harness.save_snapshot(snapshot)
        await interactions.flush(request.app.state.pool, request.app.state.redis, game_time(), [
            interactions.observation('help_gather', animal_id, own, item=workshop.ITEMS[item]['label'], item_key=item)])
    return {**payload(animal_id, own), 'item': item, 'amount': 1, 'affinity': affinity,
            'helpedToday': True, 'helpGather': status}


@router.post('/{animal_id}/eat-resource')
async def eat_resource(request: Request, animal_id: int, body: dict = Body(...), user=Depends(get_current_user_optional)):
    identity(user, body.get('deviceId'))
    item = body.get('item')
    if not isinstance(item, str) or not workshop.ITEMS.get(item, {}).get('edible'):
        raise HTTPException(400, '这件物品不可食用')
    h = request.app.state.harness
    async with request.app.state.redis.lock('lock:world:snapshot', timeout=30, blocking_timeout=20):
        snapshot = deepcopy(await h.get_snapshot())
        async with request.app.state.pool.acquire() as conn, conn.transaction():
            await workshop.reconcile(conn, snapshot)
        own = snapshot.get(str(animal_id))
        if own is None:
            raise HTTPException(404, '动物不存在')
        bag = workshop.inventory(own)
        if bag.get(item, 0) < 1:
            raise HTTPException(409, '背包里没有这份材料')
        state = own.setdefault('state', {})
        satiety = float(state.get('satiety', 75))
        if satiety >= 100:
            raise HTTPException(409, '它已经吃饱啦，留着材料下次用')
        bag[item] -= 1
        if not bag[item]:
            del bag[item]
        state['satiety'] = min(100, satiety + workshop.ITEMS[item]['satiety'])
        async with request.app.state.pool.acquire() as conn, conn.transaction():
            await workshop.mirror(conn, animal_id, own)
        await h.save_snapshot(snapshot)
    return {**payload(animal_id, own), 'satiety': state['satiety'],
            'message': f"吃了{workshop.ITEMS[item]['label']}，饱食 +{state['satiety']-satiety:g}"}
