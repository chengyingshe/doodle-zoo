"""Authenticated visitor-scoped garden routes and affinity presence."""
from copy import deepcopy
from contextlib import asynccontextmanager
from fastapi import APIRouter, Body, Depends, HTTPException, Request
from ..auth import get_current_user_optional
from ..domain import interactions, planting

router = APIRouter(prefix='/api')


def identity(user, device):
    try:
        return planting.visitor_key(user, device)
    except planting.PlantingError as exc:
        raise HTTPException(exc.status_code, exc.detail)


@router.get('/affinity')
async def affinities(request: Request, deviceId: str | None = None, user=Depends(get_current_user_optional)):
    from ..domain.affinity import affinity_fields
    from ..world.animal_harness import game_date
    from ..domain.visitor_presence import heartbeat
    key = identity(user, deviceId)
    await heartbeat(request.app.state.redis, key)
    rows = await request.app.state.pool.fetch('SELECT * FROM visitor_affinity WHERE visitor_key=$1', key)
    return {'animals': {str(r['animal_id']): affinity_fields(r, game_date()) for r in rows}}


@router.get('/visitor/stream')
async def visitor_stream(request: Request, deviceId: str | None = None, user=Depends(get_current_user_optional)):
    from fastapi.responses import StreamingResponse
    from ..domain.visitor_presence import presence_key, heartbeat
    key = identity(user, deviceId)
    channel = presence_key(key)+':events'
    async def events():
        pub = request.app.state.redis.pubsub()
        await pub.subscribe(channel)
        try:
            while not await request.is_disconnected():
                await heartbeat(request.app.state.redis, key)
                message = await pub.get_message(ignore_subscribe_messages=True, timeout=15)
                yield 'data: '+message['data']+'\n\n' if message else ': keepalive\n\n'
        finally:
            await pub.unsubscribe(channel)
            await pub.aclose()
    return StreamingResponse(events(), media_type='text/event-stream', headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})


@router.get('/garden')
async def garden(request: Request, deviceId: str | None = None, user=Depends(get_current_user_optional)):
    from ..world.animal_harness import game_date
    day = game_date()
    key = identity(user, deviceId)
    async with request.app.state.pool.acquire() as conn:
        await planting.advance_growth(conn, day)
        plots = await planting.list_plots(conn)
        count = await conn.fetchval('SELECT count FROM garden_daily_plantings WHERE visitor_key=$1 AND game_date=$2', key, day) or 0
    # Planting identities are private; public plots expose ownership only as a boolean.
    for plot in plots:
        plot['isMine'] = plot.pop('planted_by', None) == key
    return {'plots': plots, 'crops': [{'id': crop, **value} for crop, value in planting.CROPS.items()],
            'plantedToday': count, 'dailyLimit': 3, 'gameDate': day.isoformat()}


@asynccontextmanager
async def mutation_snapshot(request, action):
    if action != 'harvest':
        yield None
        return
    async with request.app.state.redis.lock('lock:world:snapshot', timeout=30, blocking_timeout=20):
        from ..domain import workshop
        snapshot = deepcopy(await request.app.state.harness.get_snapshot())
        async with request.app.state.pool.acquire() as conn, conn.transaction():
            await workshop.reconcile(conn, snapshot)
        yield snapshot


async def mutate(request, plot_id, body, user, action):
    from ..world.animal_harness import game_date, game_time
    from ..domain.legacy import _device, _user_state
    device = body.get('deviceId')
    key = identity(user, device)
    try:
        async with mutation_snapshot(request, action) as snapshot:
            async with request.app.state.pool.acquire() as conn, conn.transaction():
                day = game_date()
                await planting.advance_growth(conn, day)
                # Refresh task day before the mutation; do not pre-lock inventory rows.
                if user:
                    await _user_state(conn, user['id'])
                else:
                    await _device(conn, device)
                if action == 'plant':
                    result = await planting.plant(conn, plot_id, body.get('crop'), key, day)
                else:
                    result = await planting.harvest(conn, plot_id, key, (user.get('nickname') or '游客') if user else '游客',
                                                    snapshot=snapshot)
                table, column, value = ('users', 'id', user['id']) if user else ('devices', 'device_id', device)
                await conn.execute(f'''UPDATE {table} SET tasks=jsonb_set(COALESCE(tasks,'{{}}'::jsonb),
                    ARRAY[$2::text],to_jsonb(COALESCE((tasks->>$2)::int,0)+1)) WHERE {column}=$1''', value, action)
            if action == 'harvest':
                await request.app.state.harness.save_snapshot(snapshot)
                aid = result['recipient_animal_id']
                await interactions.flush(request.app.state.pool, request.app.state.redis, game_time(), [
                    interactions.observation('harvest_gift', aid, snapshot[str(aid)],
                        food=planting.CROPS[result['food']]['label'], crop=result['food'],
                        amount=result['amount'], plot_id=plot_id)])
    except planting.PlantingError as exc:
        raise HTTPException(exc.status_code, exc.detail)
    event = result.pop('event', None)
    if event:
        from ..domain.visitor_presence import presence_key
        planter = event.pop('visitorKey')
        event.pop('harvestedBy', None)
        # Private channel, never publish visitor keys on the public world stream.
        if await request.app.state.redis.exists(presence_key(planter)):
            await request.app.state.redis.publish(presence_key(planter)+':events', __import__('json').dumps(event, ensure_ascii=False))
    result.pop('planterKey', None)
    result['plot']['isMine'] = result['plot'].pop('planted_by', None) == key
    return result


@router.post('/garden/{plot_id}/plant')
async def plant(request: Request, plot_id: int, body: dict = Body(...), user=Depends(get_current_user_optional)):
    return await mutate(request, plot_id, body, user, 'plant')


@router.post('/garden/{plot_id}/harvest')
async def harvest(request: Request, plot_id: int, body: dict = Body(...), user=Depends(get_current_user_optional)):
    return await mutate(request, plot_id, body, user, 'harvest')
