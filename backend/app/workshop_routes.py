"""Snapshot-locked workshop APIs. Public reads never expose visitor identities."""
from copy import deepcopy
import random
from fastapi import APIRouter, Body, Depends, HTTPException, Request
from .auth import get_current_user_optional
from .garden_routes import identity
from . import workshop

router = APIRouter(prefix='/api/animals')


def payload(aid, own):
    bag = dict(own.get('inventory', {}))
    return {'animalId': aid, 'inventory': bag, 'crafting': own.get('crafting'),
            'capacity': workshop.CAPACITY, 'usedSlots': workshop.used_slots(bag),
            'items': workshop.ITEMS, 'recipes': workshop.RECIPES}


@router.get('/{animal_id}/inventory')
async def get_inventory(request: Request, animal_id: int, deviceId: str | None = None,
                        user=Depends(get_current_user_optional)):
    snapshot = await request.app.state.harness.get_snapshot()
    own = snapshot.get(str(animal_id))
    if own is None:
        raise HTTPException(404, '动物不存在')
    result = payload(animal_id, own)
    if user is not None or deviceId:
        from .harness import game_date
        key = identity(user, deviceId)
        helped = bool(await request.app.state.pool.fetchval(
            '''SELECT 1 FROM help_gather_daily
               WHERE visitor_key=$1 AND animal_id=$2 AND game_date=$3''',
            key, animal_id, game_date()))
        result.update(helpedToday=helped, helpGather={'remaining': 0 if helped else 1})
    return result


@router.post('/{animal_id}/help-gather')
async def help_gather(request: Request, animal_id: int, body: dict = Body(default={}), user=Depends(get_current_user_optional)):
    from .affinity import award_affinity
    from .harness import game_date
    from .world import animal_sector
    key = identity(user, body.get('deviceId'))
    harness = request.app.state.harness
    async with request.app.state.redis.lock('lock:world:snapshot', timeout=30, blocking_timeout=20):
        snapshot = deepcopy(await harness.get_snapshot())
        own = snapshot.get(str(animal_id))
        if own is None:
            raise HTTPException(404, '动物不存在')
        bag = workshop.inventory(own)
        choices = [p['item'] for p in workshop.CONFIG['resources'] if p['sector'] == animal_sector(own) and workshop.can_add(bag, p['item'])]
        if not choices:
            raise HTTPException(409, '背包已满或没有可采集资源')
        item = random.choice(choices)
        day = game_date()
        async with request.app.state.pool.acquire() as conn, conn.transaction():
            accepted = await conn.fetchval('''INSERT INTO help_gather_daily(visitor_key,animal_id,game_date)
                VALUES($1,$2,$3) ON CONFLICT DO NOTHING RETURNING 1''', key, animal_id, day)
            if not accepted:
                raise HTTPException(409, '今天已经帮这只动物采集过啦')
            workshop.add_item(bag, item)
            affinity = await award_affinity(conn, key, animal_id, 'help_gather', day)
            await workshop.mirror(conn, animal_id, bag)
            # A rejected snapshot write must not consume quota or affinity.
            # Redis and Postgres are not a distributed transaction: a DB commit
            # failure after this write still requires operational reconciliation.
            await harness.save_snapshot(snapshot)
    return {**payload(animal_id, own), 'item': item, 'amount': 1, 'affinity': affinity, 'helpedToday': True}


@router.post('/{animal_id}/eat-resource')
async def eat_resource(request: Request, animal_id: int, body: dict = Body(...), user=Depends(get_current_user_optional)):
    """Eat only this animal's edible primary resource; no XP/affinity reward.

    Explicit visitor interaction leaves automatic forage triggers and main-food
    settlement unchanged. A full animal never wastes a resource.
    """
    identity(user, body.get('deviceId'))
    item = body.get('item')
    if not isinstance(item, str) or not workshop.ITEMS.get(item, {}).get('edible'):
        raise HTTPException(400, '这件物品不可食用')
    h = request.app.state.harness
    async with request.app.state.redis.lock('lock:world:snapshot', timeout=30, blocking_timeout=20):
        snapshot = deepcopy(await h.get_snapshot())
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
            await workshop.mirror(conn, animal_id, bag)
            await h.save_snapshot(snapshot)
    return {**payload(animal_id, own), 'satiety': state['satiety'],
            'message': f"吃了{workshop.ITEMS[item]['label']}，饱食 +{state['satiety']-satiety:g}"}
