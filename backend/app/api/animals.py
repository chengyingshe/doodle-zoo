import asyncio
import os
import re
import uuid
from typing import Any
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from app.domain.core import SPECIES, analyze_image, random_name, state_default
from ..domain.lifecycle import delete_animal, release_guest_animal
from app.infra.imaging import ensure_transparent_png
from ..infra.storage import public_url, put_object
from ..schemas import AdoptGuestIn, BirthRetryIn, GuestSessionIn
from app.domain.tasks import birth_pipeline
from app.infra.thumbnails import generate_thumbnails_safe, image_fields, refresh_thumbnails
from .deps import get_current_user, get_current_user_optional

router = APIRouter()


@router.get("/api/species")
async def species_catalog(request: Request):
    rows = await request.app.state.pool.fetch("""SELECT id,label,usage_count FROM custom_species
      WHERE is_disabled=false ORDER BY usage_count DESC,created_at DESC LIMIT 60""")
    return {
        "predefined": [{"id": key, "label": value[0], "habitat": value[1], "color": value[2]} for key, value in SPECIES.items()],
        "custom": [{"id": row["id"], "label": row["label"], "usageCount": row["usage_count"]} for row in rows],
    }


def public_animal(row, device_id=None, user_id=None):
    d = dict(row); ratings = d.pop("ratings", {}) or {}; owner = d.pop("device_id", None)
    mapping = {"species_label":"speciesLabel","image_url":"imageUrl","artist_name":"artistName","special_approval":"specialApproval","created_at":"createdAt","last_fed_at":"lastFedAt","feed_count":"feedCount","play_count":"playCount","rating_avg":"ratingAvg","rating_count":"ratingCount","is_custom":"isCustom","custom_kind":"customKind","custom_description":"customDescription","custom_foods":"customFoods","custom_species_id":"customSpeciesId","owner_user_id":"ownerUserId","guest_created":"guestCreated","guest_released":"guestReleased","guest_session_id":"guestSessionId","last_heartbeat_at":"lastHeartbeatAt","birth_status":"birthStatus"}
    out = {mapping.get(k,k):v for k,v in d.items() if k not in {"attrs","traits","diet","image_key","satiety_updated_at"}}
    owner_user_id = d.get("owner_user_id")
    out["myStars"] = ratings.get(f"user:{user_id}", 0) if user_id else (ratings.get(device_id, 0) if device_id else 0)
    out["isMine"] = bool((user_id and owner_user_id == user_id) or (not user_id and owner_user_id is None and device_id and owner == device_id and d.get("guest_created") and not d.get("guest_released")))
    out["claimable"] = bool(not user_id and device_id and owner == device_id and d.get("guest_created") and d.get("guest_released") and owner_user_id is None)
    out.update(image_fields(d))
    return out


async def _data_url(body: str) -> tuple[bytes, str]:
    import base64
    if not body.startswith("data:") or "," not in body: raise HTTPException(400, "图片格式不正确")
    header, encoded = body.split(",", 1)
    try: return base64.b64decode(encoded), header[5:].split(";", 1)[0] or "image/png"
    except Exception as e: raise HTTPException(400, "图片格式不正确") from e


def _normalize_species_label(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip()).lower()


_SENSITIVE_SPECIES_WORDS = ("傻逼", "操你", "妈的", "习近平", "六四", "法轮功", "纳粹")


def _preset_by_label(label: str) -> tuple[str, tuple[str, str, str]] | None:
    normalized = _normalize_species_label(label)
    return next(((key, value) for key, value in SPECIES.items() if _normalize_species_label(value[0]) == normalized), None)


def _validate_custom_label(value: str) -> tuple[str, str]:
    label = re.sub(r"\s+", " ", value.strip())
    normalized = _normalize_species_label(label)
    if not 1 <= len(label) <= 12:
        raise HTTPException(400, "物种名须为 1–12 个字")
    if any(word in normalized for word in _SENSITIVE_SPECIES_WORDS):
        raise HTTPException(400, "这个物种名不太合适，换一个吧")
    return label, normalized


async def legacy_review(body: dict[str, Any]):
    data, content_type = await _data_url(str(body.get("imageData") or ""))
    name = str(body.get("customLabel") or body.get("species") or "未命名")
    mode = str(body.get("speciesMode") or "ai")
    chosen_species = None
    if mode == "preset" and body.get("speciesKey") in SPECIES:
        key = str(body["speciesKey"]); info = SPECIES[key]
        chosen_species = {"species": key, "species_label": info[0], "default_habitat": info[1]}
    elif mode == "custom":
        label, _ = _validate_custom_label(str(body.get("customSpecies") or ""))
        preset = _preset_by_label(label)
        if preset:
            key, info = preset; chosen_species = {"species": key, "species_label": info[0], "default_habitat": info[1]}
        else:
            chosen_species = {"species": "custom", "species_label": label, "default_habitat": "林地"}
    data = await asyncio.to_thread(ensure_transparent_png, data)
    result, _ = await analyze_image(data, "image/png", name, chosen_species)
    return {"score": 100, "verdict": "分析完成即可入园", "comment": result["keeper_comment"], "suggestion": "", "passed": True, "analysis": result}


async def legacy_admit(app, body: dict[str, Any]):
    from io import BytesIO
    data, content_type = await _data_url(str(body.get("imageData") or ""))
    upload = UploadFile(file=BytesIO(data), filename="drawing.png", headers={"content-type": content_type})
    response = await _analyze(app, upload, str(body.get("name") or ""), False, str(body.get("deviceId") or "legacy"), str(body.get("artistName") or "访客"), str(body.get("guestSessionId") or "") or None, str(body.get("speciesMode") or "ai"), body.get("speciesKey"), body.get("customSpecies"), None, Depends(get_current_user_optional))
    row = await app.state.pool.fetchrow("SELECT * FROM animals WHERE id=$1", response["animalId"])
    return {"animal": public_animal(row, str(body.get("deviceId") or "")), "status": "queued"}


async def legacy_frames(app, body: dict[str, Any]):
    aid, device = int(body.get("animalId") or 0), str(body.get("deviceId") or "")
    owner = await app.state.pool.fetchval("SELECT device_id FROM animals WHERE id=$1", aid)
    if not owner: raise HTTPException(404, "找不到这只动物")
    if owner != device: raise HTTPException(403, "只有这只动物的主人可以生成它的动作")
    await app.state.pool.execute("UPDATE birth_jobs SET frames_status='queued',queued_at=now() WHERE animal_id=$1", aid)
    task = birth_pipeline.delay(aid)
    await app.state.pool.execute("UPDATE birth_jobs SET celery_task_id=$2 WHERE animal_id=$1", aid, task.id)
    return {"queued": True, "animalId": aid}


@router.post("/api/animals/analyze")
async def analyze(request: Request, image: UploadFile = File(...), name: str | None = Form(None), randomName: bool = Form(False), deviceId: str = Form(...), artistName: str = Form("访客"), guestSessionId: str | None = Form(None), speciesMode: str = Form(...), speciesKey: str | None = Form(None), customSpecies: str | None = Form(None), expansionRoster: str | None = Form(None), user=Depends(get_current_user_optional)):
    return await _analyze(request.app, image, name, randomName, deviceId, artistName, guestSessionId, speciesMode, speciesKey, customSpecies, expansionRoster, user)


async def _analyze(app, image, name, randomName, deviceId, artistName, guestSessionId, speciesMode, speciesKey, customSpecies, expansionRoster, user):
    user_id = user["id"] if user else None
    if speciesMode not in {"preset", "custom", "ai"}:
        raise HTTPException(400, "speciesMode 须为 preset / custom / ai")
    selected_species = "pending"
    selected_label = "待识别"
    selected_habitat = ""
    custom_label: str | None = None
    custom_norm: str | None = None
    if speciesMode == "preset":
        if not speciesKey or speciesKey not in SPECIES:
            raise HTTPException(400, "请选择有效的常见物种")
        selected_species = speciesKey
        selected_label, selected_habitat, _ = SPECIES[speciesKey]
    elif speciesMode == "custom":
        custom_label, custom_norm = _validate_custom_label(customSpecies or "")
        preset = _preset_by_label(custom_label)
        if preset:
            selected_species, info = preset
            selected_label, selected_habitat = info[0], info[1]
            custom_label = custom_norm = None
        else:
            selected_species, selected_label, selected_habitat = "custom", custom_label, "林地"
    roster = None
    if isinstance(expansionRoster, str):
        from ..domain.expansion_animals import ROSTER
        if not user or user.get('role') != 'admin' or user.get('email') != os.getenv('ADMIN_EMAIL', '').strip().lower():
            raise HTTPException(403, '仅指定园长可提交扩园名册')
        roster = ROSTER.get(expansionRoster)
        if not roster or randomName or name != expansionRoster or selected_label != roster[0]:
            raise HTTPException(400, '名字和物种须与扩园名册一致')
        selected_habitat = roster[1]
    if user and (not artistName or artistName == "访客"):
        artistName = user.get("nickname") or "访客"
    if not user:
        exists = await app.state.pool.fetchval(
            """SELECT 1 WHERE EXISTS(SELECT 1 FROM devices WHERE device_id=$1 AND guest_created) OR EXISTS(SELECT 1 FROM animals WHERE guest_created=true AND (device_id=$1 OR ($2::text IS NOT NULL AND guest_session_id=$2)))""",
            deviceId, guestSessionId,
        )
        if exists:
            raise HTTPException(403, "游客只能添加一只动物，登录后可以保存更多")
    data = await image.read()
    if not data or len(data) > 12*1024*1024:
        raise HTTPException(400, "图片为空或超过 12MB")
    data = await asyncio.to_thread(ensure_transparent_png, data)
    chosen = random_name() if randomName or not (name or "").strip() else name.strip()
    key = f"drawings/{uuid.uuid4().hex}.png"
    async with app.state.pool.acquire() as conn, conn.transaction():
        if not user:
            reserved = await conn.fetchval("""INSERT INTO devices(device_id,guest_created) VALUES($1,true)
              ON CONFLICT(device_id) DO UPDATE SET guest_created=true
              WHERE devices.guest_created=false RETURNING device_id""", deviceId)
            if not reserved:
                raise HTTPException(403, "游客只能添加一只动物，登录后可以保存更多")
        if roster:
            await conn.execute('SELECT pg_advisory_xact_lock(1140012)')
            if await conn.fetchval('SELECT 1 FROM animals WHERE name=$1', chosen):
                raise HTTPException(409, '扩园名单中已有同名动物')
        custom_species_id = None
        if custom_norm:
            row = await conn.fetchrow("""INSERT INTO custom_species(label,label_norm,created_by_device,created_by_user,usage_count)
              VALUES($1,$2,$3,$4,1)
              ON CONFLICT(label_norm) DO UPDATE SET usage_count=custom_species.usage_count+1
              WHERE custom_species.is_disabled=false RETURNING id""", custom_label, custom_norm, deviceId, user_id)
            if not row:
                raise HTTPException(400, "这个物种名不太合适，换一个吧")
            custom_species_id = row["id"]
        await asyncio.to_thread(put_object, key, data, "image/png")
        await asyncio.to_thread(generate_thumbnails_safe, key, data)
        animal_id = await conn.fetchval("UPDATE meta SET next_id=next_id+1 WHERE id=1 RETURNING next_id-1")
        await conn.execute("""INSERT INTO animals(id,name,species,species_label,habitat,image_url,artist_name,device_id,verdict,image_key,satiety,satiety_updated_at,owner_user_id,guest_created,guest_session_id,last_heartbeat_at,birth_status,custom_species_id,is_custom,custom_foods)
          VALUES($1,$2,$3,$4,$5,$6,$7,$8,'出生中',$9,75,now(),$10,$11,$12,CASE WHEN $11 THEN now() ELSE NULL END,'queued',$13,$14,$15::text[])""",
          animal_id, chosen, selected_species, selected_label, selected_habitat, public_url(key), artistName, deviceId, key, user_id, not bool(user), guestSessionId, custom_species_id, bool(custom_species_id), roster[3] if roster else None)
        await conn.execute("""INSERT INTO birth_jobs(animal_id,analysis_status,frames_status,relationships_status,queued_at)
          VALUES($1,'queued','pending','pending',now())""", animal_id)
        if roster:
            await conn.execute("UPDATE birth_jobs SET usage=usage||$2::jsonb WHERE animal_id=$1", animal_id, {'expansion_roster': expansionRoster})
    try:
        task = birth_pipeline.delay(animal_id)
        await app.state.pool.execute("UPDATE birth_jobs SET celery_task_id=$2 WHERE animal_id=$1", animal_id, task.id)
    except Exception as exc:
        await app.state.pool.execute("UPDATE birth_jobs SET analysis_status='failed',errors=errors||$2::jsonb WHERE animal_id=$1", animal_id, {"queue": type(exc).__name__})
        await app.state.pool.execute("UPDATE animals SET birth_status='failed' WHERE id=$1", animal_id)
        raise HTTPException(503, "出生队列暂时不可用，请稍后重试") from exc
    return {"animalId": animal_id, "name": chosen, "status": "queued", "birth": {"analysis":"queued","frames":"pending","relationships":"pending"}}


@router.get("/api/animals/{aid}/birth")
async def birth(request: Request, aid:int):
    app = request.app
    r=await app.state.pool.fetchrow("SELECT * FROM birth_jobs WHERE animal_id=$1",aid)
    if not r: raise HTTPException(404,"找不到出生任务")
    return dict(r)




@router.post("/api/animals/{aid}/release")
async def release_animal(request: Request, aid: int, body: BirthRetryIn, user=Depends(get_current_user_optional)):
    app = request.app
    if not await delete_animal(app, aid, release=True, user=user,
                               device_id=body.deviceId, guest_session_id=body.guestSessionId):
        raise HTTPException(404, "找不到这只动物")
    return {"released": True, "animalId": aid}


async def _retry_birth(app, aid: int, body: BirthRetryIn, user, frames_only: bool = False):
    animal = await app.state.pool.fetchrow("SELECT owner_user_id,device_id,guest_session_id,guest_created,guest_released FROM animals WHERE id=$1", aid)
    if not animal: raise HTTPException(404, "找不到这只动物")
    allowed = bool(user and (user.get("role") == "admin" or animal["owner_user_id"] == user["id"]))
    allowed = allowed or bool(not user and animal["guest_created"] and not animal["guest_released"] and ((body.guestSessionId and body.guestSessionId == animal["guest_session_id"]) or (body.deviceId and body.deviceId == animal["device_id"])))
    if not allowed: raise HTTPException(403, "只有主人或管理员可以重试")
    if frames_only:
        await app.state.pool.execute("""UPDATE birth_jobs SET
          frames_status=CASE WHEN frames_status IN ('failed','partial') THEN 'queued' ELSE frames_status END,
          queued_at=now(),updated_at=now() WHERE animal_id=$1""", aid)
    else:
        await app.state.pool.execute("""UPDATE birth_jobs SET
          analysis_status=CASE WHEN analysis_status='failed' THEN 'queued' ELSE analysis_status END,
          frames_status=CASE WHEN frames_status IN ('failed','partial') THEN 'queued' ELSE frames_status END,
          relationships_status=CASE WHEN relationships_status IN ('failed','partial') THEN 'queued' ELSE relationships_status END,
          queued_at=now(),updated_at=now() WHERE animal_id=$1""", aid)
        await app.state.pool.execute("UPDATE animals SET birth_status=CASE WHEN birth_status='failed' THEN 'queued' ELSE birth_status END WHERE id=$1", aid)
    try:
        task = birth_pipeline.delay(aid)
        await app.state.pool.execute("UPDATE birth_jobs SET celery_task_id=$2 WHERE animal_id=$1", aid, task.id)
    except Exception as exc:
        await app.state.pool.execute("UPDATE birth_jobs SET errors=errors||$2::jsonb,updated_at=now() WHERE animal_id=$1", aid, {"queue": type(exc).__name__})
        raise HTTPException(503, "出生队列暂时不可用，请稍后重试") from exc
    return {"queued": True, "animalId": aid, "taskId": task.id}


@router.post("/api/animals/{aid}/birth/retry")
async def retry_birth(request: Request, aid:int, body:BirthRetryIn, user=Depends(get_current_user_optional)):
    return await _retry_birth(request.app, aid, body, user)


@router.post("/api/animals/{aid}/frames/retry")
async def retry_frames(request: Request, aid:int, body:BirthRetryIn, user=Depends(get_current_user_optional)):
    return await _retry_birth(request.app, aid, body, user, frames_only=True)


@router.post("/api/guest/heartbeat")
async def guest_heartbeat(request: Request, body: GuestSessionIn):
    app = request.app
    result = await app.state.pool.execute(
        "UPDATE animals SET last_heartbeat_at=now() WHERE guest_created=true AND guest_session_id=$1", body.guestSessionId
    )
    return {"updated": int(result.rsplit(" ", 1)[-1])}


@router.post("/api/guest/session-end")
async def guest_session_end(request: Request, body: GuestSessionIn):
    app = request.app
    rows = await app.state.pool.fetch(
        "SELECT id FROM animals WHERE guest_created=true AND guest_released=false AND guest_session_id=$1",
        body.guestSessionId,
    )
    released = 0
    for row in rows:
        try:
            released += bool(await release_guest_animal(app, row["id"]))
        except Exception:
            continue
    return {"released": released}


@router.post("/api/animals/adopt-guest")
async def adopt_guest(request: Request, body: AdoptGuestIn, user=Depends(get_current_user)):
    app = request.app
    async with app.state.pool.acquire() as conn, conn.transaction():
        animal = await conn.fetchrow("""UPDATE animals SET owner_user_id=$1,guest_released=false,guest_session_id=NULL,last_heartbeat_at=NULL,
          artist_name=COALESCE(NULLIF($2,''),artist_name) WHERE id=(SELECT id FROM animals WHERE guest_created=true
          AND owner_user_id IS NULL AND (guest_session_id=$3 OR ($4::text IS NOT NULL AND device_id=$4))
          ORDER BY created_at DESC LIMIT 1 FOR UPDATE) RETURNING id""",
          user["id"], user.get("nickname", ""), body.guestSessionId, body.deviceId)
        if body.deviceId:
            fresh = await conn.fetchval("""SELECT keeper_points=0 AND feed_count=0 AND rate_count=0 AND five_star_count=0
              AND pick_count=0 AND play_count=0 AND soothe_count=0 FROM users WHERE id=$1 FOR UPDATE""", user["id"])
            if fresh:
                await conn.execute("""UPDATE users u SET keeper_points=d.keeper_points,inventory=d.inventory,feed_count=d.feed_count,
                  rate_count=d.rate_count,five_star_count=d.five_star_count,pick_count=d.pick_count,play_count=d.play_count,
                  soothe_count=d.soothe_count,achievements=d.achievements,tasks_date=d.tasks_date,tasks=d.tasks,updated_at=now()
                  FROM devices d WHERE u.id=$1 AND d.device_id=$2""", user["id"], body.deviceId)
            from ..domain.legacy import merge_device_progress
            await merge_device_progress(conn, user['id'], body.deviceId)
    return {"adoptedAnimalId": animal["id"] if animal else None}


async def mind_data(app, aid:int):
    p=await app.state.pool.fetchrow("SELECT a.id,a.name,a.species,a.species_label,a.habitat,a.image_url,p.* FROM animals a JOIN personas p ON p.animal_id=a.id WHERE a.id=$1",aid)
    if not p: raise HTTPException(404,"找不到这只动物")
    rels=await app.state.pool.fetch("""SELECT r.*,a.id other_id,a.name other_name FROM relationships r JOIN animals a ON a.id=CASE WHEN r.a_id=$1 THEN r.b_id ELSE r.a_id END WHERE r.a_id=$1 OR r.b_id=$1 ORDER BY r.affinity DESC""",aid)
    memories=await app.state.pool.fetch("SELECT id,happened_at AS ts,importance,content,metadata FROM animal_memories WHERE animal_id=$1 ORDER BY happened_at DESC LIMIT 5",aid)
    reflection=await app.state.pool.fetchrow("SELECT thought,target_id,impression,reflection_date FROM animal_reflections WHERE animal_id=$1 ORDER BY reflection_date DESC LIMIT 1",aid)
    from ..world.animal_harness import game_time, game_date
    clock = game_time()
    plan=await app.state.pool.fetchrow("SELECT plan,source,plan_date FROM daily_plans WHERE animal_id=$1 AND plan_date=$2",aid,game_date(clock))
    return {"animal":{"id":p["id"],"name":p["name"],"species":p["species"],"speciesLabel":p["species_label"],"habitat":p["habitat"],"imageUrl":p["image_url"]},"traits":p["traits_base"],"attrs":p["attrs_base"],"diet":p["diet"],"backstory":p["backstory"],"voice":p["voice"],"keeperComment":p["keeper_comment"],"relationships":[dict(x) for x in rels],"recentMemories":[dict(x) for x in memories],"reflection":dict(reflection) if reflection else None,"todayPlan":dict(plan) if plan else None,"gameTime":clock}


@router.get("/api/animals/{aid}/mind")
async def mind(request: Request, aid:int): return await mind_data(request.app, aid)


@router.get("/api/animals/{aid}/panel")
async def panel(request: Request, aid:int, deviceId:str|None=None, guestSessionId:str|None=None, user=Depends(get_current_user_optional)):
    app = request.app
    await refresh_thumbnails()
    pub=await mind_data(request.app, aid)
    pub["animal"].update(image_fields(pub["animal"]))
    pub["mediumUrl"] = pub["animal"]["mediumUrl"]
    owner=await app.state.pool.fetchrow("SELECT device_id,owner_user_id,guest_created,guest_released,guest_session_id FROM animals WHERE id=$1",aid)
    is_owner = bool(owner and (
        (user and owner["owner_user_id"] == user["id"])
        or (
            not user and owner["owner_user_id"] is None and owner["guest_created"] and not owner["guest_released"]
            and deviceId and owner["device_id"] == deviceId
            and (
                (guestSessionId and owner["guest_session_id"] == guestSessionId)
                or owner["guest_session_id"] is None
            )
        )
    ))
    from ..domain.legacy import _camel_animal
    rating_row = await app.state.pool.fetchrow("SELECT * FROM animals WHERE id=$1", aid)
    pub["animal"].update(_camel_animal(rating_row, deviceId, user["id"] if user else None, guestSessionId))
    pub["animal"]["isMine"] = is_owner
    pub["nocturnal"] = pub["animal"]["nocturnal"] = rating_row["nocturnal"]
    pub["signatureAction"] = pub["animal"]["signatureAction"] = rating_row["signature_action"]
    snap=await app.state.harness.get_snapshot()
    current_state=snap.get(str(aid),state_default(pub["animal"]["habitat"]))
    from app.domain.growth import growth_fields, growth_history
    from ..domain.affinity import visitor_key, read_affinity, affinity_fields
    from ..world.animal_harness import game_date
    pub['growth'] = growth_fields(rating_row['exp'])
    async with app.state.pool.acquire() as conn:
        pub['growth']['history'] = await growth_history(conn, aid, game_date())
        pub['affinity'] = await read_affinity(conn, visitor_key(user, deviceId), aid, game_date()) if user or deviceId else affinity_fields()
    pub['greeting'] = None
    if pub['affinity']['points'] >= 30:
        nickname = (user.get('nickname') or '朋友') if user else '朋友'
        sound = {'cat': '喵', 'dog': '汪', 'bird': '啾', 'duck': '嘎'}.get(pub['animal'].get('species'), '嘿')
        pub['greeting'] = f"{sound}，{nickname}，你来啦！" if pub['affinity']['points'] < 70 else f"{nickname}，好想和你待在一起！" if pub['affinity']['points'] < 150 else f"{nickname}，有你在就是最开心的一天！"
    if not is_owner: return {"access":"public",**pub,"currentState":current_state}
    p=await app.state.pool.fetchrow("SELECT traits_base,traits_now,attrs_base,attrs_now FROM personas WHERE animal_id=$1",aid)
    yesterday=await app.state.pool.fetchrow("SELECT state FROM attr_snapshots WHERE animal_id=$1 AND snapshot_date<current_date ORDER BY snapshot_date DESC LIMIT 1",aid)
    events=await app.state.pool.fetch("SELECT * FROM world_events WHERE actor_id=$1 OR target_id=$1 ORDER BY ts DESC LIMIT 20",aid)
    history=await app.state.pool.fetch("SELECT snapshot_date,state,traits_now,attrs_now FROM attr_snapshots WHERE animal_id=$1 ORDER BY snapshot_date DESC LIMIT 7",aid)
    return {"access":"owner",**pub,"currentState":current_state,"yesterdayState":dict(yesterday["state"]) if yesterday else None,"attributes":{"traits":{"base":p["traits_base"],"now":p["traits_now"]},"attrs":{"base":p["attrs_base"],"now":p["attrs_now"]}},"recentEvents":[dict(x) for x in events],"trend":[dict(x) for x in history]}
