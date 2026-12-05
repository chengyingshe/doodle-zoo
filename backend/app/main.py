import asyncio
import json
import os
import re
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any

import asyncpg
import redis.asyncio as redis
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from .core import (apply_environment_state, ATTRS, ENVIRONMENT_RULES, PAIR_RULES, POSES, SPECIES, TRAITS, analyze_image, clamp,
                   generate_image, get_object, now_values, public_url, put_object, random_name,
                   render_prompt, state_default, llm_json)
from .harness import AnimalHarness
from .imaging import ensure_transparent_png
from .thumbnails import generate_thumbnails_safe, image_fields, refresh_thumbnails
from .tasks import birth_pipeline
from .lifecycle import cleanup_expired_guests, delete_animal, release_guest_animal, retry_animal_deletions
from .auth import (AuthError, auth_error_handler, get_current_admin, get_current_user,
                   get_current_user_optional, router as auth_router, seed_admin)

REQUIRED_ENV = ("DATABASE_URL", "LLM_BASE_URL", "LLM_API_KEY", "LLM_CHAT_MODEL", "LLM_VISION_MODEL", "IMAGE_BASE_URL", "IMAGE_API_KEY", "IMAGE_MODEL", "REDIS_URL", "MINIO_ENDPOINT", "MINIO_ACCESS_KEY", "MINIO_SECRET_KEY", "MINIO_BUCKET", "JWT_SECRET", "ADMIN_EMAIL", "ADMIN_PASSWORD", "ADMIN_USERNAME", "CELERY_BROKER_URL", "CELERY_RESULT_BACKEND")
RELATIONSHIP_MAJOR_EVENTS = {"chase_caught", "chase_escape", "conflict", "befriend", "predation", "捕食", "结交", "冲突"}


def dsn(): return os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://", 1)


@asynccontextmanager
async def lifespan(app: FastAPI):
    missing = [x for x in REQUIRED_ENV if not os.getenv(x)]
    if missing: raise RuntimeError("Missing required environment variables: " + ", ".join(missing))
    async def init_conn(conn):
        await conn.set_type_codec("json", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")
        await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")
    app.state.pool = await asyncpg.create_pool(dsn(), min_size=1, max_size=8, init=init_conn)
    migrations = os.path.join(os.path.dirname(__file__), "..", "migrations")
    if os.path.isdir(migrations):
        async with app.state.pool.acquire() as conn:
            for name in sorted(os.listdir(migrations)):
                if name.endswith(".sql"):
                    sql = open(os.path.join(migrations, name)).read()
                    if name == "001_initial.sql":
                        sql = sql.replace("ON CONFLICT (id) DO UPDATE SET next_id = 1, next_custom_id = 1;", "ON CONFLICT (id) DO NOTHING;")
                    await conn.execute(sql)
    app.state.redis = redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
    await seed_admin(app.state.pool)
    app.state.delete_animal = lambda aid: delete_animal(app, aid)
    app.state.harness = AnimalHarness(app.state.pool, app.state.redis)
    app.state.legacy_review_handler = legacy_review
    app.state.legacy_admit_handler = legacy_admit
    app.state.legacy_frames_handler = legacy_frames
    await app.state.harness.restore()
    task = asyncio.create_task(app.state.harness.loop())
    scheduler = AsyncIOScheduler(timezone="Asia/Shanghai")
    scheduler.add_job(run_daily_regression, "cron", hour=0, minute=0, id="daily-growth-regression", max_instances=1, coalesce=True)
    scheduler.add_job(app.state.harness.run_daily_cognition, "cron", hour=5, minute=0, id="daily-animal-cognition", max_instances=1, coalesce=True)
    scheduler.add_job(cleanup_expired_guests, "interval", minutes=1, args=[app], id="guest-animal-cleanup", max_instances=1, coalesce=True)
    scheduler.add_job(app.state.harness.advance_paths, "interval", seconds=20, id="world-movement-advance", max_instances=1, coalesce=True)
    scheduler.add_job(retry_animal_deletions, "interval", seconds=30, args=[app], id="animal-deletion-cleanup", max_instances=1)
    from .director import run_jobs
    scheduler.add_job(run_jobs, "interval", seconds=15, args=[app.state.harness], id="npc-director", max_instances=1, coalesce=True)
    scheduler.start()
    app.state.scheduler = scheduler
    try: yield
    finally:
        scheduler.shutdown(wait=False)
        app.state.harness.stop.set(); task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await app.state.redis.aclose(); await app.state.pool.close()


app = FastAPI(title="Doodle Zoo API", version="2.0.0", lifespan=lifespan)
# Traefik routes /api directly here, bypassing the frontend nginx gzip rules.
app.add_middleware(GZipMiddleware, minimum_size=512, compresslevel=6)
app.add_exception_handler(AuthError, auth_error_handler)
app.include_router(auth_router)
from .garden_routes import router as garden_router
app.include_router(garden_router)
from .workshop_routes import router as workshop_router
app.include_router(workshop_router)
from .interaction_routes import router as interaction_router
app.include_router(interaction_router)
from .npc_routes import router as npc_router
app.include_router(npc_router)
app.add_middleware(CORSMiddleware, allow_origins=["https://zoo.maxime-she.site"], allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["*"])


@app.get("/health")
async def health(): return {"status": "ok"}


class VisitIn(BaseModel):
    visitor_id: str
    path: str


def _validate_visit(body: VisitIn):
    if not body.visitor_id or len(body.visitor_id) > 64:
        raise HTTPException(400, "visitor_id 必填且不能超过 64 个字符")
    if not body.path or not body.path.startswith("/") or body.path.startswith("/api"):
        raise HTTPException(400, "path 必须是非 /api 的公开页面路径")


async def _public_visit_stats():
    row = await app.state.pool.fetchrow("""SELECT count(*) AS total_visits,
      count(*) FILTER (WHERE (created_at AT TIME ZONE 'Asia/Shanghai')::date = (now() AT TIME ZONE 'Asia/Shanghai')::date) AS today_visits
      FROM page_visits""")
    return {"total_visits": row["total_visits"], "today_visits": row["today_visits"]}


@app.post("/api/analytics/track")
async def track_visit(body: VisitIn):
    _validate_visit(body)
    await app.state.pool.execute("""INSERT INTO page_visits(visitor_id,path)
      SELECT $1,$2 WHERE NOT EXISTS (
        SELECT 1 FROM page_visits WHERE visitor_id=$1 AND path=$2 AND created_at >= now() - interval '30 minutes'
      )""", body.visitor_id, body.path)
    return await _public_visit_stats()


@app.get("/api/analytics/stats/public")
async def public_visit_stats():
    return await _public_visit_stats()


@app.get("/api/v1/admin/overview")
async def admin_overview(admin=Depends(get_current_admin)):
    row = await app.state.pool.fetchrow("""SELECT
      (SELECT count(*) FROM users) users_total,
      (SELECT count(*) FROM animals) animals_total,
      (SELECT count(*) FROM users WHERE created_at>=current_date) today_new_users,
      (SELECT count(*) FROM animals WHERE guest_created=true AND owner_user_id IS NULL) unclaimed_guest_animals""")
    from .director import usage_today
    return {**dict(row), "director_usage": await usage_today(app.state.pool)}


@app.get("/api/species")
async def species_catalog():
    rows = await app.state.pool.fetch("""SELECT id,label,usage_count FROM custom_species
      WHERE is_disabled=false ORDER BY usage_count DESC,created_at DESC LIMIT 60""")
    return {
        "predefined": [{"id": key, "label": value[0], "habitat": value[1], "color": value[2]} for key, value in SPECIES.items()],
        "custom": [{"id": row["id"], "label": row["label"], "usageCount": row["usage_count"]} for row in rows],
    }


@app.get("/api/v1/admin/species")
async def admin_species(admin=Depends(get_current_admin)):
    rows = await app.state.pool.fetch("""SELECT cs.*,u.email AS creator_email FROM custom_species cs
      LEFT JOIN users u ON u.id=cs.created_by_user ORDER BY cs.created_at DESC""")
    return {"items": [{**dict(row), "usageCount": row["usage_count"], "isDisabled": row["is_disabled"],
                       "createdByDevice": row["created_by_device"], "createdByUser": row["created_by_user"],
                       "createdAt": row["created_at"]} for row in rows]}


@app.post("/api/v1/admin/species/{species_id}/toggle")
async def admin_toggle_species(species_id: int, admin=Depends(get_current_admin)):
    row = await app.state.pool.fetchrow("""UPDATE custom_species SET is_disabled=NOT is_disabled
      WHERE id=$1 RETURNING id,label,is_disabled""", species_id)
    if not row: raise HTTPException(404, "找不到这个物种")
    return {"id": row["id"], "label": row["label"], "isDisabled": row["is_disabled"]}


@app.get("/api/v1/admin/animals")
async def admin_animals(page: int = 1, page_size: int = 20, admin=Depends(get_current_admin)):
    page, page_size = max(1, page), min(100, max(1, page_size))
    total = await app.state.pool.fetchval("SELECT count(*) FROM animals")
    rows = await app.state.pool.fetch("""SELECT a.*,u.email AS owner_email FROM animals a
      LEFT JOIN users u ON u.id=a.owner_user_id ORDER BY a.created_at DESC LIMIT $1 OFFSET $2""", page_size, (page-1)*page_size)
    return {"items": [public_animal(row) for row in rows], "total": total, "page": page, "pageSize": page_size}


@app.delete("/api/v1/admin/animals/{aid}")
async def admin_delete_animal(aid: int, admin=Depends(get_current_admin)):
    if not await delete_animal(app, aid):
        raise HTTPException(404, "找不到这只动物")
    return {"deleted": True, "animalId": aid}


@app.get("/api/admin/analytics/stats", dependencies=[Depends(get_current_admin)])
async def admin_visit_stats():
    stats = await _public_visit_stats()
    devices_total = await app.state.pool.fetchval("SELECT count(*) FROM devices")
    today_visitors = await app.state.pool.fetchval("""SELECT count(DISTINCT visitor_id) FROM page_visits
      WHERE (created_at AT TIME ZONE 'Asia/Shanghai')::date = (now() AT TIME ZONE 'Asia/Shanghai')::date""")
    trend_rows = await app.state.pool.fetch("""SELECT (created_at AT TIME ZONE 'Asia/Shanghai')::date AS date,
      count(*) AS visits, count(DISTINCT visitor_id) AS visitors
      FROM page_visits
      WHERE (created_at AT TIME ZONE 'Asia/Shanghai')::date >= (now() AT TIME ZONE 'Asia/Shanghai')::date - 29
      GROUP BY 1 ORDER BY 1""")
    by_date = {row["date"]: row for row in trend_rows}
    today = await app.state.pool.fetchval("SELECT (now() AT TIME ZONE 'Asia/Shanghai')::date")
    daily_trend = []
    for offset in range(29, -1, -1):
        day = today - timedelta(days=offset)
        row = by_date.get(day)
        daily_trend.append({"date": day.isoformat(), "visits": row["visits"] if row else 0, "visitors": row["visitors"] if row else 0})
    top_rows = await app.state.pool.fetch("SELECT path,count(*) AS visits FROM page_visits GROUP BY path ORDER BY visits DESC,path LIMIT 10")
    return {"devices_total": devices_total, **stats, "today_visitors": today_visitors,
            "daily_trend": daily_trend, "top_pages": [dict(row) for row in top_rows]}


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


async def legacy_admit(body: dict[str, Any]):
    from io import BytesIO
    data, content_type = await _data_url(str(body.get("imageData") or ""))
    upload = UploadFile(file=BytesIO(data), filename="drawing.png", headers={"content-type": content_type})
    response = await analyze(upload, str(body.get("name") or ""), False, str(body.get("deviceId") or "legacy"), str(body.get("artistName") or "访客"), str(body.get("guestSessionId") or "") or None, str(body.get("speciesMode") or "ai"), body.get("speciesKey"), body.get("customSpecies"), None)
    row = await app.state.pool.fetchrow("SELECT * FROM animals WHERE id=$1", response["animalId"])
    return {"animal": public_animal(row, str(body.get("deviceId") or "")), "status": "queued"}


async def legacy_frames(body: dict[str, Any]):
    aid, device = int(body.get("animalId") or 0), str(body.get("deviceId") or "")
    owner = await app.state.pool.fetchval("SELECT device_id FROM animals WHERE id=$1", aid)
    if not owner: raise HTTPException(404, "找不到这只动物")
    if owner != device: raise HTTPException(403, "只有这只动物的主人可以生成它的动作")
    await app.state.pool.execute("UPDATE birth_jobs SET frames_status='queued',queued_at=now() WHERE animal_id=$1", aid)
    task = birth_pipeline.delay(aid)
    await app.state.pool.execute("UPDATE birth_jobs SET celery_task_id=$2 WHERE animal_id=$1", aid, task.id)
    return {"queued": True, "animalId": aid}


@app.post("/api/animals/analyze")
async def analyze(image: UploadFile = File(...), name: str | None = Form(None), randomName: bool = Form(False), deviceId: str = Form(...), artistName: str = Form("访客"), guestSessionId: str | None = Form(None), speciesMode: str = Form(...), speciesKey: str | None = Form(None), customSpecies: str | None = Form(None), expansionRoster: str | None = Form(None), user=Depends(get_current_user_optional)):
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
        from .expansion_animals import ROSTER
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


@app.get("/api/animals/{aid}/birth")
async def birth(aid:int):
    r=await app.state.pool.fetchrow("SELECT * FROM birth_jobs WHERE animal_id=$1",aid)
    if not r: raise HTTPException(404,"找不到出生任务")
    return dict(r)


class BirthRetryIn(BaseModel):
    deviceId: str | None = None
    guestSessionId: str | None = None


@app.post("/api/animals/{aid}/release")
async def release_animal(aid: int, body: BirthRetryIn, user=Depends(get_current_user_optional)):
    if not await delete_animal(app, aid, release=True, user=user,
                               device_id=body.deviceId, guest_session_id=body.guestSessionId):
        raise HTTPException(404, "找不到这只动物")
    return {"released": True, "animalId": aid}


async def _retry_birth(aid: int, body: BirthRetryIn, user, frames_only: bool = False):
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


@app.post("/api/animals/{aid}/birth/retry")
async def retry_birth(aid:int, body:BirthRetryIn, user=Depends(get_current_user_optional)):
    return await _retry_birth(aid, body, user)


@app.post("/api/animals/{aid}/frames/retry")
async def retry_frames(aid:int, body:BirthRetryIn, user=Depends(get_current_user_optional)):
    return await _retry_birth(aid, body, user, frames_only=True)


@app.get("/api/world/map")
async def get_world_map():
    from .world import world_map
    return world_map()


@app.get("/api/world/snapshot")
async def world_snapshot():
    payload = await app.state.harness.snapshot_payload()
    from .growth import growth_fields
    for row in await app.state.pool.fetch("SELECT id,exp FROM animals WHERE birth_status='born'"):
        if str(row['id']) in payload['animals']:
            payload['animals'][str(row['id'])].update(growth_fields(row['exp']))
    return payload


@app.get("/api/world/stream")
async def stream(request:Request):
    async def events():
        pub=app.state.redis.pubsub(); await pub.subscribe("world:events")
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


class GuestSessionIn(BaseModel):
    guestSessionId: str


class AdoptGuestIn(GuestSessionIn):
    deviceId: str | None = None


@app.post("/api/guest/heartbeat")
async def guest_heartbeat(body: GuestSessionIn):
    result = await app.state.pool.execute(
        "UPDATE animals SET last_heartbeat_at=now() WHERE guest_created=true AND guest_session_id=$1", body.guestSessionId
    )
    return {"updated": int(result.rsplit(" ", 1)[-1])}


@app.post("/api/guest/session-end")
async def guest_session_end(body: GuestSessionIn):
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


@app.post("/api/animals/adopt-guest")
async def adopt_guest(body: AdoptGuestIn, user=Depends(get_current_user)):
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
            from .legacy import merge_device_progress
            await merge_device_progress(conn, user['id'], body.deviceId)
    return {"adoptedAnimalId": animal["id"] if animal else None}


@app.get("/api/world/graph")
async def graph():
    await refresh_thumbnails()
    nodes=await app.state.pool.fetch("SELECT id,name,species,species_label,habitat,image_url,frames,guest_created AS \"guestCreated\",guest_released AS \"guestReleased\",owner_user_id AS \"ownerUserId\" FROM animals WHERE birth_status='born' ORDER BY id")
    from .harness import game_time
    from datetime import date
    clock = game_time()
    edges=await app.state.pool.fetch("""WITH active AS (
      SELECT DISTINCT LEAST(actor_id,target_id) a_id, GREATEST(actor_id,target_id) b_id
      FROM interaction_events WHERE target_id IS NOT NULL AND actor_type='animal'
      AND (game_day=$1::date OR (game_day=$1::date-1 AND game_hhmm >= $2))
    ) SELECT r.a_id,r.b_id,r.kind,r.affinity,r.trust,r.summary,r.last_interaction_at,
      active.a_id IS NOT NULL AS recently_active FROM relationships r
      LEFT JOIN active USING (a_id,b_id)
      JOIN animals a ON a.id=r.a_id AND a.birth_status='born' JOIN animals b ON b.id=r.b_id AND b.birth_status='born' ORDER BY r.a_id,r.b_id""", date.fromisoformat(clock["day"]),clock["hhmm"])
    return {"nodes":[{**dict(x), **image_fields(dict(x))} for x in nodes],"edges":[dict(x) for x in edges]}


async def mind_data(aid:int):
    p=await app.state.pool.fetchrow("SELECT a.id,a.name,a.species,a.species_label,a.habitat,a.image_url,p.* FROM animals a JOIN personas p ON p.animal_id=a.id WHERE a.id=$1",aid)
    if not p: raise HTTPException(404,"找不到这只动物")
    rels=await app.state.pool.fetch("""SELECT r.*,a.id other_id,a.name other_name FROM relationships r JOIN animals a ON a.id=CASE WHEN r.a_id=$1 THEN r.b_id ELSE r.a_id END WHERE r.a_id=$1 OR r.b_id=$1 ORDER BY r.affinity DESC""",aid)
    memories=await app.state.pool.fetch("SELECT id,happened_at AS ts,importance,content,metadata FROM animal_memories WHERE animal_id=$1 ORDER BY happened_at DESC LIMIT 5",aid)
    reflection=await app.state.pool.fetchrow("SELECT thought,target_id,impression,reflection_date FROM animal_reflections WHERE animal_id=$1 ORDER BY reflection_date DESC LIMIT 1",aid)
    from .harness import game_time, game_date
    clock = game_time()
    plan=await app.state.pool.fetchrow("SELECT plan,source,plan_date FROM daily_plans WHERE animal_id=$1 AND plan_date=$2",aid,game_date(clock))
    return {"animal":{"id":p["id"],"name":p["name"],"species":p["species"],"speciesLabel":p["species_label"],"habitat":p["habitat"],"imageUrl":p["image_url"]},"traits":p["traits_base"],"attrs":p["attrs_base"],"diet":p["diet"],"backstory":p["backstory"],"voice":p["voice"],"keeperComment":p["keeper_comment"],"relationships":[dict(x) for x in rels],"recentMemories":[dict(x) for x in memories],"reflection":dict(reflection) if reflection else None,"todayPlan":dict(plan) if plan else None,"gameTime":clock}


@app.get("/api/animals/{aid}/mind")
async def mind(aid:int): return await mind_data(aid)


@app.get("/api/animals/{aid}/panel")
async def panel(aid:int, deviceId:str|None=None, guestSessionId:str|None=None, user=Depends(get_current_user_optional)):
    await refresh_thumbnails()
    pub=await mind_data(aid)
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
    from .legacy import _camel_animal
    rating_row = await app.state.pool.fetchrow("SELECT * FROM animals WHERE id=$1", aid)
    pub["animal"].update(_camel_animal(rating_row, deviceId, user["id"] if user else None, guestSessionId))
    pub["animal"]["isMine"] = is_owner
    pub["nocturnal"] = pub["animal"]["nocturnal"] = rating_row["nocturnal"]
    pub["signatureAction"] = pub["animal"]["signatureAction"] = rating_row["signature_action"]
    snap=await app.state.harness.get_snapshot()
    current_state=snap.get(str(aid),state_default(pub["animal"]["habitat"]))
    from .growth import growth_fields, growth_history
    from .affinity import visitor_key, read_affinity, affinity_fields
    from .harness import game_date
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


class EventIn(BaseModel):
    animalId:int
    action:str
    deviceId:str|None=None
    foodId:str|None=None
    targetId:int|None=None
    nickname:str|None=None


@app.post("/api/world/events")
async def enqueue(body:EventIn, request:Request, user=Depends(get_current_user_optional)):
    action={"feed":"feed","pet":"pet","soothe":"soothe","call":"call"}.get(body.action)
    if not action: raise HTTPException(400,"action 须为 feed / pet / soothe / call")
    animal = await app.state.pool.fetchrow("SELECT species,diet,custom_foods,owner_user_id FROM animals WHERE id=$1",body.animalId)
    if not animal: raise HTTPException(404,"找不到这只动物")
    from .legacy import interact_animal, record_visitor_action, visitor_name
    if action == "feed":
        return await interact_animal(request, {**body.model_dump(), "action": "feed"}, user)
    progress = {}
    async with app.state.pool.acquire() as conn, conn.transaction():
        # Match feed/rating lock order: animal -> visitor -> affinity.
        if not await conn.fetchval('SELECT id FROM animals WHERE id=$1 FOR UPDATE', body.animalId):
            raise HTTPException(404, '找不到这只动物')
        progress = await record_visitor_action(conn, user, body.deviceId, action, body.animalId)
        if action in {'pet', 'soothe'}:
            from .progression import interaction
            from .harness import game_date
            progress.update(await interaction(conn, user, body.deviceId, body.animalId, action, game_date()))
        delta={"queued":True,"deviceId":body.deviceId,"nickname":visitor_name(user,dict(animal))}
        row=await conn.fetchrow("INSERT INTO world_events(actor_id,action,target_id,speech,delta) VALUES(NULL,$1,$2,$3,$4::jsonb) RETURNING *","visitor_"+action,body.animalId,delta["nickname"],delta)
    event=dict(row); event["ts"]=event["ts"].isoformat(); await app.state.harness.publish(event)
    from .progression import announce, note_visitor
    await announce(app.state.harness, body.animalId, progress.get('growth'))
    await note_visitor(app.state.harness, user, body.deviceId, body.animalId, delta['nickname'])
    await settle_environment(body.animalId, "pet" if action == "soothe" else action, event["id"])
    return {"queued":True,"eventId":row["id"],**progress}



async def settle_environment(aid:int,kind:str,source_event:int|None=None):
    rule=ENVIRONMENT_RULES.get(kind)
    if not rule:return
    _,growth=rule; snap=await app.state.harness.get_snapshot(); world=snap.setdefault(str(aid),state_default(await app.state.pool.fetchval("SELECT habitat FROM animals WHERE id=$1",aid) or "林地")); changes=apply_environment_state(world["state"], kind)
    growth_changes=await apply_growth(aid,growth,kind)
    world["updated_at"]=datetime.now(timezone.utc).isoformat(); await app.state.harness.save_snapshot(snap)
    await app.state.harness.write_event(aid,"settle_"+kind,delta={"sourceEvent":source_event,"state":changes,"growth":growth_changes})


async def apply_growth(aid:int,growth:dict,reason:str):
    if not growth:return {}
    p=await app.state.pool.fetchrow("SELECT traits_base,traits_now,attrs_base,attrs_now FROM personas WHERE animal_id=$1",aid); changes={}; band=float(os.getenv("DYNAMICS_SLOW_BAND","2")); cap=float(os.getenv("DYNAMICS_DAILY_DRIFT_CAP","0.3"))
    for group in ("traits","attrs"):
        base=dict(p[group+"_base"]); now=dict(p[group+"_now"]); requested=growth.get(group,{})
        for key,delta in requested.items():
            b=float(base.get(key,{}).get("value",base.get(key,5)) if isinstance(base.get(key),dict) else base.get(key,5)); old=float(now.get(key,b)); used=await app.state.pool.fetchval("SELECT COALESCE(sum(abs((e.value->>'to')::float-(e.value->>'from')::float)),0) FROM world_events w CROSS JOIN LATERAL jsonb_each(COALESCE(w.delta->'growth'->$2,'{}'::jsonb)) e WHERE w.actor_id=$1 AND w.ts::date=current_date AND e.key=$3",aid,group,key) or 0
            allowed=max(0,cap-float(used)); new=clamp(old+clamp(float(delta),-allowed,allowed),max(0,b-band),min(10,b+band)); now[key]=round(new,3); changes.setdefault(group,{})[key]={"from":old,"to":new,"reason":reason}
        await app.state.pool.execute(f"UPDATE personas SET {group}_now=$2::jsonb,updated_at=now() WHERE animal_id=$1",aid,now)
    return changes


async def run_daily_regression():
    run_id = await app.state.pool.fetchval("INSERT INTO job_runs(job_name,status) VALUES('daily_growth_regression','running') RETURNING id")
    processed = changed = 0
    try:
        async with app.state.pool.acquire() as conn:
            locked = await conn.fetchval("SELECT pg_try_advisory_lock(hashtext('zoo_daily_growth_regression'))")
            if not locked:
                await conn.execute("UPDATE job_runs SET status='complete',completed_at=now(),details=$2::jsonb WHERE id=$1", run_id, {"skipped": "already_running"})
                return {"runId": run_id, "processed": 0, "changed": 0, "skipped": "already_running"}
            try:
                rows = await conn.fetch("SELECT animal_id,traits_base,traits_now,attrs_base,attrs_now FROM personas ORDER BY animal_id")
                snap = await app.state.harness.get_snapshot()
                band = float(os.getenv("DYNAMICS_SLOW_BAND", "2")); cap = float(os.getenv("DYNAMICS_DAILY_DRIFT_CAP", "0.3")); rate = float(os.getenv("DYNAMICS_REGRESSION_RATE", "0.1"))
                for row in rows:
                    aid = row["animal_id"]; changes = {}
                    async with conn.transaction():
                        for group in ("traits", "attrs"):
                            base = dict(row[group + "_base"]); now = dict(row[group + "_now"])
                            for key, old_value in list(now.items()):
                                base_value = base.get(key, 5)
                                b = float(base_value.get("value", 5) if isinstance(base_value, dict) else base_value); old = float(old_value)
                                used = await conn.fetchval("SELECT COALESCE(sum(abs((e.value->>'to')::float-(e.value->>'from')::float)),0) FROM world_events w CROSS JOIN LATERAL jsonb_each(COALESCE(w.delta->'growth'->$2,'{}'::jsonb)) e WHERE w.actor_id=$1 AND (w.ts AT TIME ZONE 'Asia/Shanghai')::date=(now() AT TIME ZONE 'Asia/Shanghai')::date AND e.key=$3", aid, group, key) or 0
                                allowed = max(0.0, cap - float(used)); step = clamp((b - old) * rate, -allowed, allowed)
                                new = round(clamp(old + step, max(0, b - band), min(10, b + band)), 3)
                                if new != old:
                                    now[key] = new; changes.setdefault(group, {})[key] = {"from": old, "to": new, "reason": "daily_regression"}
                            await conn.execute(f"UPDATE personas SET {group}_now=$2::jsonb,updated_at=now() WHERE animal_id=$1", aid, now)
                        state = snap.get(str(aid), {}).get("state", {})
                        current = await conn.fetchrow("SELECT traits_now,attrs_now FROM personas WHERE animal_id=$1", aid)
                        await conn.execute("""INSERT INTO attr_snapshots(animal_id,snapshot_date,state,traits_now,attrs_now) VALUES($1,(now() AT TIME ZONE 'Asia/Shanghai')::date,$2::jsonb,$3::jsonb,$4::jsonb)
                          ON CONFLICT(animal_id,snapshot_date) DO UPDATE SET state=EXCLUDED.state,traits_now=EXCLUDED.traits_now,attrs_now=EXCLUDED.attrs_now,created_at=now()""", aid, state, current["traits_now"], current["attrs_now"])
                        await conn.execute("INSERT INTO world_events(actor_id,action,delta) VALUES($1,'daily_growth_regression',$2::jsonb)", aid, {"growth": changes})
                    processed += 1; changed += bool(changes)
            finally:
                await conn.execute("SELECT pg_advisory_unlock(hashtext('zoo_daily_growth_regression'))")
        details = {"processed": processed, "changed": changed}
        await app.state.pool.execute("UPDATE job_runs SET status='complete',completed_at=now(),details=$2::jsonb WHERE id=$1", run_id, details)
        return {"runId": run_id, **details}
    except Exception as exc:
        await app.state.pool.execute("UPDATE job_runs SET status='failed',completed_at=now(),details=$2::jsonb WHERE id=$1", run_id, {"errorType": type(exc).__name__})
        raise


async def rewrite_relationship_summary(aid:int,bid:int,kind:str,old_affinity:float,new_affinity:float,old_trust:float,new_trust:float):
    a, b = sorted((aid, bid))
    animals = await app.state.pool.fetch("SELECT a.id,a.name,a.species,p.backstory,p.traits_now,p.attrs_now FROM animals a JOIN personas p ON p.animal_id=a.id WHERE a.id=ANY($1::bigint[]) ORDER BY a.id", [a, b])
    if len(animals) != 2: return False
    prompt = "一次重大互动改变了两只动物的关系。根据双方资料、事件类型及变化前后数值，重写这条关系边的小传。只返回JSON：summary（一句简洁中文，说明关系如何演变），kind（亲近/玩伴/敬畏/捕食本能/较劲/淡漠）。"
    payload = {"animals": [dict(x) for x in animals], "event": kind, "before": {"affinity": old_affinity, "trust": old_trust}, "after": {"affinity": new_affinity, "trust": new_trust}}
    try:
        result, _ = await llm_json([{"role":"system","content":prompt},{"role":"user","content":json.dumps(payload,ensure_ascii=False,default=str)}])
    except Exception:
        return False
    summary = str(result.get("summary") or "").strip()[:500]
    if not summary: return False
    relation_kind = str(result.get("kind") or "").strip()[:50]
    if relation_kind:
        await app.state.pool.execute("UPDATE relationships SET summary=$3,kind=$4 WHERE a_id=$1 AND b_id=$2", a, b, summary, relation_kind)
    else:
        await app.state.pool.execute("UPDATE relationships SET summary=$3 WHERE a_id=$1 AND b_id=$2", a, b, summary)
    return True


@app.post("/api/admin/settle/daily-regression", dependencies=[Depends(get_current_admin)])
async def manual_daily_regression():
    return {"settled": True, **await run_daily_regression()}


@app.post("/api/admin/settle/environment/{aid}", dependencies=[Depends(get_current_admin)])
async def manual_environment(aid:int,kind:str="sunny"):
    await settle_environment(aid,kind); return {"settled":True,"kind":kind}


@app.post("/api/admin/settle/pair/{aid}/{bid}", dependencies=[Depends(get_current_admin)])
async def manual_pair(aid:int,bid:int,kind:str="play"):
    rule=PAIR_RULES.get(kind)
    if not rule: raise HTTPException(400,"未知互动")
    sa,sb,edge,ga,gb=rule; snap=await app.state.harness.get_snapshot()
    for x,delta in ((aid,sa),(bid,sb)):
        world=snap.setdefault(str(x),state_default(await app.state.pool.fetchval("SELECT habitat FROM animals WHERE id=$1",x) or "林地"))
        for k,d in delta.items(): world["state"][k]=clamp(float(world["state"].get(k,50))+d,0,100)
    await app.state.harness.save_snapshot(snap); ca=await apply_growth(aid,ga,kind); cb=await apply_growth(bid,gb,kind); a,b=sorted((aid,bid))
    rel=await app.state.pool.fetchrow("SELECT affinity,trust FROM relationships WHERE a_id=$1 AND b_id=$2",a,b)
    if not rel: raise HTTPException(404,"找不到关系边")
    old_affinity=float(rel["affinity"]); old_trust=float(rel["trust"])
    updated=await app.state.pool.fetchrow("UPDATE relationships SET affinity=LEAST(1,GREATEST(-1,affinity+$3)),trust=LEAST(1,GREATEST(0,trust+$4)),last_interaction_at=now() WHERE a_id=$1 AND b_id=$2 RETURNING affinity,trust",a,b,edge.get("affinity",0),edge.get("trust",0))
    magnitude=max(abs(float(updated["affinity"])-old_affinity),abs(float(updated["trust"])-old_trust)); threshold=float(os.getenv("RELATIONSHIP_SUMMARY_THRESHOLD","0.15"))
    rewritten=False
    if magnitude >= threshold or kind in RELATIONSHIP_MAJOR_EVENTS:
        rewritten=await rewrite_relationship_summary(aid,bid,kind,old_affinity,float(updated["affinity"]),old_trust,float(updated["trust"]))
    await app.state.harness.write_event(aid,kind,bid,delta={"actorGrowth":ca,"targetGrowth":cb,"relationship":{**edge,"magnitude":magnitude,"summaryRewritten":rewritten}}); return {"settled":True,"summaryRewritten":rewritten}


try:
    from .legacy import router as legacy_router
    app.include_router(legacy_router)
except ImportError:
    @app.get("/api/state")
    async def state(deviceId:str|None=None):
        meta=await app.state.pool.fetchrow("SELECT * FROM meta WHERE id=1"); rows=await app.state.pool.fetch("SELECT * FROM animals ORDER BY id"); snap=await app.state.harness.get_snapshot()
        animals=[]
        for r in rows:
            x=public_animal(r,deviceId); x["satiety"]=snap.get(str(r["id"]),{}).get("state",{}).get("satiety",r["satiety"]); animals.append(x)
        return {"meta":dict(meta),"animals":animals}
