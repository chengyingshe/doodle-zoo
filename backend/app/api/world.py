import json
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from ..domain.settlement import settle_environment
from ..schemas import EventIn
from app.infra.thumbnails import image_fields, refresh_thumbnails
from .deps import get_current_user_optional

router = APIRouter()


@router.get("/api/world/map")
async def get_world_map():
    from ..world.geometry import world_map
    return world_map()


@router.get("/api/world/snapshot")
async def world_snapshot(request: Request):
    payload = await request.app.state.harness.snapshot_payload()
    from app.domain.growth import growth_fields
    for row in await request.app.state.pool.fetch("SELECT id,exp FROM animals WHERE birth_status='born'"):
        if str(row['id']) in payload['animals']:
            payload['animals'][str(row['id'])].update(growth_fields(row['exp']))
    return payload


@router.get("/api/world/stream")
async def stream(request:Request):
    async def events():
        pub=request.app.state.redis.pubsub(); await pub.subscribe("world:events")
        try:
            while not await request.is_disconnected():
                msg=await pub.get_message(ignore_subscribe_messages=True,timeout=15)
                if not msg:
                    yield ": keepalive\n\n"
                else:
                    payload = json.loads(msg["data"])
                    if payload.get("type") == "interaction_batch":
                        for item in payload["events"]:
                            yield "event: interaction\nid: "+str(item["id"])+"\ndata: "+json.dumps(item,ensure_ascii=False)+"\n\n"
                    else:
                        yield "data: "+msg["data"]+"\n\n"
        finally: await pub.unsubscribe("world:events"); await pub.aclose()
    return StreamingResponse(events(),media_type="text/event-stream",headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})


@router.get("/api/world/graph")
async def graph(request: Request):
    await refresh_thumbnails()
    nodes=await request.app.state.pool.fetch("SELECT id,name,species,species_label,habitat,image_url,frames,guest_created AS \"guestCreated\",guest_released AS \"guestReleased\",owner_user_id AS \"ownerUserId\" FROM animals WHERE birth_status='born' ORDER BY id")
    from ..world.animal_harness import game_time
    from datetime import date
    clock = game_time()
    edges=await request.app.state.pool.fetch("""WITH active AS (
      SELECT DISTINCT LEAST(actor_id,target_id) a_id, GREATEST(actor_id,target_id) b_id
      FROM interaction_events WHERE target_id IS NOT NULL AND actor_type='animal'
      AND (game_day=$1::date OR (game_day=$1::date-1 AND game_hhmm >= $2))
    ) SELECT r.a_id,r.b_id,r.kind,r.affinity,r.trust,r.summary,r.last_interaction_at,
      active.a_id IS NOT NULL AS recently_active FROM relationships r
      LEFT JOIN active USING (a_id,b_id)
      JOIN animals a ON a.id=r.a_id AND a.birth_status='born' JOIN animals b ON b.id=r.b_id AND b.birth_status='born' ORDER BY r.a_id,r.b_id""", date.fromisoformat(clock["day"]),clock["hhmm"])
    return {"nodes":[{**dict(x), **image_fields(dict(x))} for x in nodes],"edges":[dict(x) for x in edges]}


@router.post("/api/world/events")
async def enqueue(body:EventIn, request:Request, user=Depends(get_current_user_optional)):
    action={"feed":"feed","pet":"pet","soothe":"soothe","call":"call"}.get(body.action)
    if not action: raise HTTPException(400,"action 须为 feed / pet / soothe / call")
    animal = await request.app.state.pool.fetchrow("SELECT species,diet,custom_foods,owner_user_id FROM animals WHERE id=$1",body.animalId)
    if not animal: raise HTTPException(404,"找不到这只动物")
    from .legacy import interact_animal
    from ..domain.legacy import record_visitor_action, visitor_name
    if action == "feed":
        return await interact_animal(request, {**body.model_dump(), "action": "feed"}, user)
    progress = {}
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        # Match feed/rating lock order: animal -> visitor -> affinity.
        if not await conn.fetchval('SELECT id FROM animals WHERE id=$1 FOR UPDATE', body.animalId):
            raise HTTPException(404, '找不到这只动物')
        progress = await record_visitor_action(conn, user, body.deviceId, action, body.animalId)
        if action in {'pet', 'soothe'}:
            from ..domain.progression import interaction
            from ..world.animal_harness import game_date
            progress.update(await interaction(conn, user, body.deviceId, body.animalId, action, game_date()))
        delta={"queued":True,"deviceId":body.deviceId,"nickname":visitor_name(user,dict(animal))}
        row=await conn.fetchrow("INSERT INTO world_events(actor_id,action,target_id,speech,delta) VALUES(NULL,$1,$2,$3,$4::jsonb) RETURNING *","visitor_"+action,body.animalId,delta["nickname"],delta)
    event=dict(row); event["ts"]=event["ts"].isoformat(); await request.app.state.harness.publish(event)
    from ..domain.progression import announce, note_visitor
    await announce(request.app.state.harness, body.animalId, progress.get('growth'))
    await note_visitor(request.app.state.harness, user, body.deviceId, body.animalId, delta['nickname'])
    await settle_environment(request.app, body.animalId, "pet" if action == "soothe" else action, event["id"])
    return {"queued":True,"eventId":row["id"],**progress}
