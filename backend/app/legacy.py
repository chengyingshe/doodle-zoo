"""Compatibility routes for the pre-migration Vercel API.

PostgreSQL is the source of truth.  Visitor interactions are accepted and
recorded as world events; the world harness performs dynamic-state changes.
"""
from __future__ import annotations

from .thumbnails import image_fields, refresh_thumbnails

import asyncio
from datetime import date, datetime, timezone
from typing import Any

import asyncpg
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request

from .auth import get_current_user_optional, user_public
from .domain.lifecycle import release_guest_animal

router = APIRouter(prefix="/api", tags=["legacy"])

FOODS = [
    {"id": "meat", "label": "肉", "emoji": "🍖"}, {"id": "fish", "label": "鱼", "emoji": "🐟"},
    {"id": "bone", "label": "肉骨头", "emoji": "🦴"}, {"id": "carrot", "label": "胡萝卜", "emoji": "🥕"},
    {"id": "grass", "label": "青草", "emoji": "🌱"}, {"id": "leaf", "label": "树叶", "emoji": "🍃"},
    {"id": "berry", "label": "浆果", "emoji": "🫐"}, {"id": "banana", "label": "香蕉", "emoji": "🍌"},
    {"id": "bamboo", "label": "竹子", "emoji": "🎋"}, {"id": "veg", "label": "青菜", "emoji": "🥬"},
    {"id": "watergrass", "label": "水草", "emoji": "🌿"}, {"id": "nut", "label": "坚果", "emoji": "🌰"},
    {"id": "seed", "label": "种子", "emoji": "🌾"}, {"id": "bug", "label": "虫子", "emoji": "🐛"},
    {"id": "apple", "label": "苹果", "emoji": "🍎"}, {"id": "honey", "label": "蜂蜜", "emoji": "🍯"},
]
FOOD_LABEL = {item["id"]: item["label"] for item in FOODS}
DIETS = {
    "lion": ["meat"], "tiger": ["meat"], "cat": ["fish"], "penguin": ["fish"],
    "rabbit": ["carrot", "grass"], "deer": ["leaf", "berry"], "zebra": ["grass"],
    "elephant": ["banana", "leaf"], "giraffe": ["leaf"], "kangaroo": ["grass"],
    "hippo": ["watergrass"], "panda": ["bamboo"], "turtle": ["veg"], "dog": ["bone"],
    "monkey": ["banana"], "fox": ["meat", "berry"], "squirrel": ["nut"],
    "raccoon": ["berry", "fish"], "peacock": ["seed", "berry"], "bird": ["bug", "seed"],
    "bear": ["honey", "fish", "berry"], "wolf": ["meat"], "frog": ["bug"],
    "duck": ["seed", "watergrass"], "fish": ["watergrass", "bug"], "butterfly": ["honey"],
    "snake": ["meat"], "horse": ["grass", "carrot"], "sheep": ["grass", "leaf"],
    "pig": ["veg", "apple"], "chicken": ["seed", "bug"], "owl": ["meat"],
}
DIET_FOODS = {
    "食肉": ["meat", "fish"],
    "食草": ["grass", "leaf", "carrot", "veg", "watergrass", "bamboo", "berry", "apple", "banana", "seed", "nut"],
    "杂食": ["meat", "fish", "grass", "leaf", "carrot", "veg", "berry", "apple", "banana", "seed", "nut", "bug"],
}
SUPPLEMENTS = {"apple": ["rabbit", "deer", "monkey", "squirrel", "raccoon"], "honey": ["monkey", "squirrel", "raccoon"]}
FOOD_SOURCES = [
    {"id": "apple-tree", "label": "苹果树", "food": "apple", "emoji": "🍎", "habitats": ["林地", "草原", "雨林"]},
    {"id": "carrot-patch", "label": "胡萝卜地", "food": "carrot", "emoji": "🥕", "habitats": ["林地", "草原"]},
    {"id": "bamboo-grove", "label": "竹林", "food": "bamboo", "emoji": "🎋", "habitats": ["竹林"]},
    {"id": "berry-bush", "label": "浆果丛", "food": "berry", "emoji": "🫐", "habitats": ["林地", "雨林"]},
    {"id": "nut-tree", "label": "坚果树", "food": "nut", "emoji": "🌰", "habitats": ["林地"]},
    {"id": "fish-pond", "label": "鱼塘", "food": "fish", "emoji": "🐟", "habitats": ["水池"]},
    {"id": "banana-tree", "label": "香蕉树", "food": "banana", "emoji": "🍌", "habitats": ["雨林"]},
    {"id": "grass-meadow", "label": "青草地", "food": "grass", "emoji": "🌱", "habitats": ["草原", "林地"]},
    {"id": "leaf-tree", "label": "大树", "food": "leaf", "emoji": "🍃", "habitats": ["草原", "林地", "雨林"]},
    {"id": "veg-patch", "label": "青菜地", "food": "veg", "emoji": "🥬", "habitats": ["水池", "草原"]},
    {"id": "watergrass", "label": "水草丛", "food": "watergrass", "emoji": "🌿", "habitats": ["水池"]},
    {"id": "seed-feeder", "label": "谷物槽", "food": "seed", "emoji": "🌾", "habitats": ["草原", "雨林"]},
    {"id": "bug-log", "label": "朽木虫窝", "food": "bug", "emoji": "🐛", "habitats": ["林地", "雨林"]},
    {"id": "hunting-ground", "label": "猎场", "food": "meat", "emoji": "🍖", "habitats": ["草原"]},
    {"id": "stream-fish", "label": "溪鱼", "food": "fish", "emoji": "🐟", "habitats": ["林地"]},
    {"id": "snow-fish", "label": "冰湖鱼洞", "food": "fish", "emoji": "🐟", "habitats": ["雪地"]},
    {"id": "feed-meat", "label": "饲料站·肉块", "food": "meat", "emoji": "🍖", "habitats": ["饲料站"]},
    {"id": "feed-bone", "label": "饲料站·肉骨头", "food": "bone", "emoji": "🦴", "habitats": ["饲料站"]},
    {"id": "feed-honey", "label": "饲料站·蜂蜜", "food": "honey", "emoji": "🍯", "habitats": ["饲料站"]},
    {"id": "orchard-apple", "label": "果园苹果树", "food": "apple", "emoji": "🍎", "habitats": ["果园"]},
    {"id": "meadow-seed", "label": "花田种子槽", "food": "seed", "emoji": "🌾", "habitats": ["花田"]},
]
from .world import world_map
FOOD_SOURCES += world_map().get('foodSources', [])
SOURCE_MAP = {source["id"]: source for source in FOOD_SOURCES}
TASKS = [
    {"id": "feed", "label": "喂对 3 次主食", "target": 3, "route": "map"},
    {"id": "rate", "label": "给 2 只动物打分", "target": 2, "route": "map"},
    {"id": "soothe", "label": "安抚 1 只动物", "target": 1, "route": "map"},
    {"id": "plant", "label": "种一块地", "target": 1, "route": "map"},
    {"id": "harvest", "label": "收获一次", "target": 1, "route": "map"},
]


def main_foods(animal):
    return animal.get('custom_foods') or (DIET_FOODS.get(animal.get('diet'), [])
        if animal.get('species') == 'custom' else DIETS.get(animal.get('species'), []))


async def take_source_food(conn, source_id):
    return await conn.fetchval("""UPDATE sources SET stock=stock-1,updated_at=$2
        WHERE id=$1 AND stock>0 RETURNING stock""", source_id, int(datetime.now(timezone.utc).timestamp()*1000))


def task_day() -> str:
    from .harness import game_date
    return game_date().isoformat()


def daily_tasks(day: str) -> list[dict]:
    import hashlib
    # Stable across workers/restarts, rotating the same three slots for everyone.
    return sorted(TASKS, key=lambda task: hashlib.sha256(f"{day}:{task['id']}".encode()).digest())[:3]
TREE_IDS = ("forest", "grassland", "rainforest")


def _week_key(now: date | None = None) -> str:
    d = now or datetime.now(timezone.utc).date()
    year, week, _ = d.isocalendar()
    return f"{year}-W{week:02d}"


def _camel_animal(
    row: asyncpg.Record,
    device_id: str | None = None,
    user_id: int | None = None,
    guest_session_id: str | None = None,
) -> dict[str, Any]:
    data = dict(row)
    owner = data.pop("device_id", None)
    ratings = data.pop("ratings", None) or {}
    updated = data.pop("satiety_updated_at", None)
    satiety = data.get("satiety")
    if satiety is not None and updated is not None:
        satiety = max(0, int(satiety) - int((datetime.now(timezone.utc) - updated).total_seconds() // 120))
    mapping = {
        "species_label": "speciesLabel", "image_url": "imageUrl", "artist_name": "artistName",
        "special_approval": "specialApproval", "created_at": "createdAt", "last_fed_at": "lastFedAt",
        "feed_count": "feedCount", "play_count": "playCount", "rating_avg": "ratingAvg",
        "rating_count": "ratingCount", "is_custom": "isCustom", "custom_kind": "customKind",
        "custom_description": "customDescription", "custom_foods": "customFoods", "custom_species_id": "customSpeciesId",
        "owner_user_id": "ownerUserId", "guest_created": "guestCreated", "guest_released": "guestReleased",
        "guest_session_id": "guestSessionId", "last_heartbeat_at": "lastHeartbeatAt", "birth_status": "birthStatus",
    }
    hidden = {"attrs", "traits", "diet", "image_key"}
    result = {mapping.get(k, k): v for k, v in data.items() if k not in hidden}
    result.update(image_fields(data))
    result["satiety"] = satiety
    rating_key = f"user:{user_id}" if user_id else device_id
    result["myStars"] = int(ratings.get(rating_key, 0)) if rating_key else 0
    same_guest_session = bool(
        (guest_session_id and data.get("guest_session_id") == guest_session_id)
        or (data.get("guest_session_id") is None and not data.get("guest_released"))
    )
    unclaimed_device_guest = bool(
        device_id and owner == device_id and data.get("guest_created") and data.get("owner_user_id") is None
    )
    result["isMine"] = bool(
        (user_id and data.get("owner_user_id") == user_id)
        or (not user_id and unclaimed_device_guest and same_guest_session and not data.get("guest_released"))
    )
    result["claimable"] = bool(not user_id and unclaimed_device_guest and not result["isMine"])
    return result


async def _device(conn: asyncpg.Connection, device_id: str, *, lock: bool = False) -> dict[str, Any]:
    await conn.execute("""INSERT INTO devices(device_id) VALUES($1) ON CONFLICT (device_id) DO NOTHING""", device_id)
    suffix = " FOR UPDATE" if lock else ""
    row = await conn.fetchrow("SELECT * FROM devices WHERE device_id=$1" + suffix, device_id)
    assert row
    data = dict(row)
    today = task_day()
    if data["tasks_date"] != today:
        data["tasks_date"], data["tasks"], data["tasks_claimed"] = today, {"feed": 0, "rate": 0, "soothe": 0}, []
        await conn.execute("UPDATE devices SET tasks_date=$2,tasks=$3,tasks_claimed=$4 WHERE device_id=$1", device_id, today, data["tasks"], data["tasks_claimed"])
    return data


async def _add_board(conn: asyncpg.Connection, nickname: str | None, points: float) -> None:
    if not nickname or points <= 0:
        return
    await conn.execute("""INSERT INTO keeper_board(nickname,points,week) VALUES($1,$2,$3)
        ON CONFLICT(nickname,week) DO UPDATE SET points=keeper_board.points+EXCLUDED.points""", nickname[:20], int(points), _week_key())


async def _ensure_and_refresh_sources(conn: asyncpg.Connection) -> None:
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    await conn.execute("""INSERT INTO sources(id,stock,updated_at)
        SELECT id,5,$2 FROM unnest($1::text[]) WITH ORDINALITY AS ids(id,ord) ORDER BY ord
        ON CONFLICT(id) DO NOTHING""", list(SOURCE_MAP), now_ms)
    await conn.execute("""INSERT INTO trees(id,apples,updated_at)
        SELECT id,5,$2 FROM unnest($1::text[]) WITH ORDINALITY AS ids(id,ord) ORDER BY ord
        ON CONFLICT(id) DO NOTHING""", list(TREE_IDS), now_ms)
    rows = await conn.fetch("SELECT id,stock,updated_at FROM sources FOR UPDATE")
    refills = [(row["id"], min(5, row["stock"] + grown))
               for row in rows if (grown := max(0, (now_ms - int(row["updated_at"])) // 60000))]
    if refills:
        await conn.execute("""UPDATE sources SET stock=u.stock,updated_at=$3
            FROM unnest($1::text[],$2::int[]) AS u(id,stock) WHERE sources.id=u.id""",
            [r[0] for r in refills], [r[1] for r in refills], now_ms)
    apple = await conn.fetchval("SELECT stock FROM sources WHERE id='apple-tree'")
    await conn.execute("UPDATE trees SET apples=$1 WHERE apples IS DISTINCT FROM $1", apple if apple is not None else 5)


async def _user_state(conn: asyncpg.Connection, user_id: int, *, lock: bool = False) -> dict[str, Any]:
    suffix = " FOR UPDATE" if lock else ""
    row = await conn.fetchrow("SELECT * FROM users WHERE id=$1" + suffix, user_id)
    if not row:
        raise HTTPException(401, "用户不存在")
    data = dict(row)
    today = task_day()
    if data["tasks_date"] != today:
        data["tasks_date"], data["tasks"], data["tasks_claimed"] = today, {"feed": 0, "rate": 0, "soothe": 0}, []
        await conn.execute("UPDATE users SET tasks_date=$2,tasks=$3,tasks_claimed=$4,updated_at=now() WHERE id=$1", user_id, today, data["tasks"], data["tasks_claimed"])
    return data


async def _state_payload(conn: asyncpg.Connection, device_id: str | None, user=None, guest_session_id: str | None = None, snapshot: dict[str, Any] | None = None) -> dict[str, Any]:
    dev = await _user_state(conn, user["id"], lock=True) if user else await _device(conn, device_id or "guest", lock=True)
    new_achievements = await refresh_achievements(conn, dev, user, device_id)
    task_list = await available_tasks(conn, device_id, user, guest_session_id)
    tasks = dev["tasks"] or {"feed": 0, "rate": 0, "soothe": 0}
    claimed = dev.get("tasks_claimed") or []
    source_rows = await conn.fetch("SELECT id,stock,updated_at FROM sources")
    tree_rows = await conn.fetch("SELECT id,apples FROM trees")
    def animal_with_world_state(row: asyncpg.Record) -> dict[str, Any]:
        animal = _camel_animal(row, device_id, user["id"] if user else None, guest_session_id)
        state = (snapshot or {}).get(str(row["id"]), {}).get("state", {})
        for field in ("satiety", "energy", "mood"):
            if field in state:
                animal[field] = state[field]
        return animal
    return {
        "guestCreated": bool(not user and dev.get("guest_created")),
        "apples": (dev["inventory"] or {}).get("apple", 0), "inventory": dev["inventory"] or {},
        "tasks": [{**task, "progress": tasks.get(task["id"], 0), "claimed": task["id"] in claimed} for task in task_list],
        "achievements": dev["achievements"] or [], "newAchievements": new_achievements,
        "achievementProgress": dev["achievementProgress"],
        "trees": {r["id"]: {"apples": r["apples"]} for r in tree_rows},
        "sources": {r["id"]: {"stock": r["stock"], "updated_at": r["updated_at"]} for r in source_rows},
        "foodSources": FOOD_SOURCES, "keeperPoints": dev["keeper_points"],
        "animals": [animal_with_world_state(row) for row in await conn.fetch(
            """SELECT a.*,jsonb_build_object('analysis',b.analysis_status,'frames',b.frames_status,'relationships',b.relationships_status,
               'analysisAttempts',b.analysis_attempts,'frameAttempts',b.frame_attempts,'relationshipAttempts',b.relationship_attempts,'errors',b.errors) AS birth
               FROM animals a LEFT JOIN birth_jobs b ON b.animal_id=a.id WHERE a.owner_user_id=$1 ORDER BY a.created_at DESC""" if user else
            """SELECT a.*,jsonb_build_object('analysis',b.analysis_status,'frames',b.frames_status,'relationships',b.relationships_status,
               'analysisAttempts',b.analysis_attempts,'frameAttempts',b.frame_attempts,'relationshipAttempts',b.relationship_attempts,'errors',b.errors) AS birth
               FROM animals a LEFT JOIN birth_jobs b ON b.animal_id=a.id
               WHERE a.device_id=$1 AND a.guest_created=true AND a.owner_user_id IS NULL
               ORDER BY a.created_at DESC""",
            *([user["id"]] if user else [device_id]))],
        "user": user_public(user) if user else None,
    }


@router.get("/listAnimals")
async def list_animals(request: Request, deviceId: str | None = None, user=Depends(get_current_user_optional)) -> dict[str, Any]:
    await refresh_thumbnails()
    snapshot = await request.app.state.harness.get_snapshot()
    async with request.app.state.pool.acquire() as conn:
        animals = [_camel_animal(r, deviceId, user["id"] if user else None) for r in await conn.fetch("SELECT * FROM animals WHERE birth_status='born' ORDER BY created_at DESC")]
        for animal in animals:
            state = snapshot.get(str(animal["id"]), {}).get("state", {})
            for field in ("satiety", "energy", "mood"):
                if field in state:
                    animal[field] = state[field]
        species_rows = await conn.fetch("SELECT * FROM custom_species WHERE is_disabled=false ORDER BY usage_count DESC,created_at DESC LIMIT 60")
        board_rows = await conn.fetch("""SELECT * FROM (
            SELECT 'user:' || u.id::text identity,u.nickname,u.keeper_points points,
                   (u.id=$1) AS "isMe" FROM users u WHERE EXISTS
                (SELECT 1 FROM animals a WHERE a.owner_user_id=u.id AND a.birth_status='born')
            UNION ALL
            SELECT 'device:' || d.device_id identity,
                COALESCE((SELECT NULLIF(a.artist_name,'') FROM animals a WHERE a.device_id=d.device_id
                    AND a.owner_user_id IS NULL AND a.birth_status='born' ORDER BY a.created_at DESC LIMIT 1),'一位游客') nickname,
                d.keeper_points points,($1::bigint IS NULL AND d.device_id=$2) AS "isMe"
            FROM devices d WHERE EXISTS (SELECT 1 FROM animals a WHERE a.device_id=d.device_id
                AND a.owner_user_id IS NULL AND a.birth_status='born')
            ) board ORDER BY points DESC,identity LIMIT 10""", user["id"] if user else None, deviceId)
    custom_species = [{
        "id": r["id"], "label": r["label"], "usageCount": r["usage_count"],
        "createdBy": r["created_by_device"], "createdAt": r["created_at"],
        "kind": r.get("kind") or "", "habitat": r.get("habitat") or "", "description": r.get("description") or "",
    } for r in species_rows]
    recent = list(dict.fromkeys(a.get("artistName") for a in animals if a.get("artistName")))[:8]
    popular = sorted((a for a in animals if a["ratingAvg"] is not None), key=lambda a: a["ratingAvg"], reverse=True)[:10]
    return {"animals": animals, "customSpecies": custom_species, "recentArtists": recent,
            "keeperBoard": [dict(r) for r in board_rows], "popular": popular}


@router.get("/state")
async def legacy_state_get(request: Request, deviceId: str | None = None, guestSessionId: str | None = None, user=Depends(get_current_user_optional)) -> dict[str, Any]:
    await refresh_thumbnails()
    if not user and not deviceId:
        raise HTTPException(400, "需要 deviceId")
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        await _ensure_and_refresh_sources(conn)
        if not user:
            stale_ids = await conn.fetch(
                """SELECT id FROM animals WHERE device_id=$1 AND guest_created=true AND owner_user_id IS NULL
                   AND guest_released=false AND guest_session_id IS DISTINCT FROM $2""",
                deviceId, guestSessionId,
            )
            for row in stale_ids:
                await release_guest_animal(request.app, row["id"], conn)
        snapshot = await request.app.state.harness.get_snapshot()
        return await _state_payload(conn, deviceId, user, guestSessionId, snapshot)


@router.post("/state")
async def legacy_state_post(request: Request, body: dict[str, Any] = Body(...), user=Depends(get_current_user_optional)) -> dict[str, Any]:
    await refresh_thumbnails()
    device_id, claim = body.get("deviceId"), body.get("claimTask")
    if not user and not device_id:
        raise HTTPException(400, "需要 deviceId")
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        dev = await _user_state(conn, user["id"], lock=True) if user else await _device(conn, str(device_id), lock=True)
        task_list = await available_tasks(conn, device_id, user, body.get("guestSessionId"))
        # A completed rate task remains claimable after its last eligible animal was rated.
        task = next((t for t in task_list + daily_tasks(task_day()) if t["id"] == claim), None)
        if not task: raise HTTPException(400, "未知的任务")
        progress = (dev["tasks"] or {}).get(task["id"], 0)
        claimed = list(dev["tasks_claimed"] or [])
        if task["id"] in claimed:
            raise HTTPException(409, "今天已经领过这个任务的奖励了")
        if progress < task["target"]:
            raise HTTPException(409, "任务还没完成")
        inventory = dict(dev["inventory"] or {})
        for food in ("apple", "grass", "seed"):
            inventory[food] = inventory.get(food, 0) + 1
        claimed.append(task["id"])
        # Rating and its fallback occupy one reward slot, even if availability changes.
        if task["id"] in {"rate", "pet"}:
            claimed = sorted(set(claimed) | {"rate", "pet"})
        if user:
            await conn.execute("UPDATE users SET inventory=$2,tasks_claimed=$3,updated_at=now() WHERE id=$1", user["id"], inventory, claimed)
        else:
            await conn.execute("UPDATE devices SET inventory=$2,tasks_claimed=$3 WHERE device_id=$1", str(device_id), inventory, claimed)
    return {"inventory": inventory, "apples": inventory.get("apple", 0), "claimed": task["id"]}


@router.post("/interactAnimal")
async def interact_animal(request: Request, body: dict[str, Any] = Body(...), user=Depends(get_current_user_optional)) -> dict[str, Any]:
    animal_id, action = body.get("animalId"), str(body.get("action", ""))
    if not animal_id or action not in {"feed", "play", "soothe"}:
        raise HTTPException(400, "action 须为 feed / play / soothe")
    device_id = str(body["deviceId"]) if body.get("deviceId") else None
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        animal = await conn.fetchrow("SELECT * FROM animals WHERE id=$1 FOR UPDATE", int(animal_id))
        if not animal:
            raise HTTPException(404, "找不到这只动物")
        nickname = visitor_name(user, dict(animal))
        dev = await _user_state(conn, user["id"], lock=True) if user else (await _device(conn, device_id, lock=True) if device_id else None)
        feed_effect: str | None = None
        feed_food = ""
        points = {"feed": 5, "play": 0, "soothe": 4}[action]
        event_delta: dict[str, Any] = {"source": "visitor", "deviceId": device_id, "nickname": nickname, "userId": user["id"] if user else None}
        if action == "feed":
            if not dev:
                raise HTTPException(400, "喂食需要 deviceId")
            feed_food = str(body.get("foodId") or "apple")
            if feed_food not in FOOD_LABEL:
                raise HTTPException(400, "未知的食物")
            inventory = dict(dev["inventory"] or {})
            if inventory.get(feed_food, 0) < 1:
                raise HTTPException(409, f"{FOOD_LABEL[feed_food]}不够啦，先去采集")
            before_state = (await request.app.state.harness.get_snapshot()).get(str(animal_id), {}).get("state", {})
            before_satiety = before_state.get("satiety", animal["satiety"] or 0)
            if before_satiety >= 100:
                return {"animal": _camel_animal(animal, device_id, user["id"] if user else None),
                        "state": before_state, "inventory": inventory, "apples": inventory.get("apple", 0),
                        "feedEffect": "full", "feedFood": feed_food, "feedMessage": "它已经吃饱啦，晚点再来吧", "satietyGain": 0}
            inventory[feed_food] -= 1
            custom_foods = animal["custom_foods"]
            mains = main_foods(animal)
            feed_effect = "main" if feed_food in mains else ("supplement" if not custom_foods and animal["species"] in SUPPLEMENTS.get(feed_food, []) else "wrong")
            points = 5 if feed_effect == "main" else 3 if feed_effect == "supplement" else 2
            tasks = dict(dev["tasks"] or {})
            if feed_effect == "main":
                tasks["feed"] = tasks.get("feed", 0) + 1
            if user:
                await conn.execute("UPDATE users SET inventory=$2,feed_count=feed_count+1,tasks=$3,keeper_points=keeper_points+$4,updated_at=now() WHERE id=$1", user["id"], inventory, tasks, points)
            else:
                await conn.execute("UPDATE devices SET inventory=$2,feed_count=feed_count+1,tasks=$3,keeper_points=keeper_points+$4 WHERE device_id=$1", device_id, inventory, tasks, points)
            await conn.execute("UPDATE animals SET feed_count=feed_count+1 WHERE id=$1", int(animal_id))
            event_delta.update({"foodId": feed_food, "foodLabel": FOOD_LABEL[feed_food], "feedEffect": feed_effect})
        elif action == "play":
            if dev:
                tasks = dict(dev["tasks"] or {}); tasks["play"] = tasks.get("play", 0) + 1
                if user:
                    await conn.execute("UPDATE users SET play_count=play_count+1,tasks=$2,updated_at=now() WHERE id=$1", user["id"], tasks)
                else:
                    await conn.execute("UPDATE devices SET play_count=play_count+1,tasks=$2 WHERE device_id=$1", device_id, tasks)
            await conn.execute("UPDATE animals SET play_count=play_count+1 WHERE id=$1", int(animal_id))
        elif dev:
            tasks = dict(dev["tasks"] or {}); tasks["soothe"] = tasks.get("soothe", 0) + 1
            if user:
                await conn.execute("UPDATE users SET soothe_count=soothe_count+1,tasks=$2,keeper_points=keeper_points+$3,updated_at=now() WHERE id=$1", user["id"], tasks, points)
            else:
                await conn.execute("UPDATE devices SET soothe_count=soothe_count+1,tasks=$2,keeper_points=keeper_points+$3 WHERE device_id=$1", device_id, tasks, points)
        progression = None
        affinity_action = ('feed_' + feed_effect) if action == 'feed' and feed_effect in {'main', 'supplement'} else 'soothe' if action == 'soothe' else None
        if dev and affinity_action:
            from .domain.progression import interaction
            progression = await interaction(conn, user, device_id, int(animal_id), affinity_action, task_day())
        if dev and points:
            await _add_board(conn, nickname, points)
        event = await conn.fetchrow("INSERT INTO world_events(actor_id,action,target_id,delta) VALUES(NULL,$1,$2,$3) RETURNING *", f"visitor_{action}", int(animal_id), event_delta)
        if dev:
            updated = await _user_state(conn, user["id"]) if user else await _device(conn, device_id)
            await refresh_achievements(conn, updated, user, device_id)
        animal = await conn.fetchrow("SELECT * FROM animals WHERE id=$1", int(animal_id))
        inventory = (await conn.fetchval("SELECT inventory FROM users WHERE id=$1", user["id"])) if user else ((await conn.fetchval("SELECT inventory FROM devices WHERE device_id=$1", device_id)) if device_id else None)
    payload = dict(event); payload["ts"] = payload["ts"].isoformat()
    await request.app.state.harness.publish(payload)
    from .domain.progression import announce, note_visitor
    if progression:
        await announce(request.app.state.harness, int(animal_id), progression['growth'])
    await note_visitor(request.app.state.harness, user, device_id, int(animal_id), nickname)
    from .main import settle_environment
    settle_kind = f"feed_{feed_effect}" if action == "feed" else ("soothe" if action == "soothe" else None)
    if settle_kind:
        await settle_environment(int(animal_id), settle_kind, event["id"])
    result_animal = _camel_animal(animal, device_id, user["id"] if user else None)
    state = (await request.app.state.harness.get_snapshot()).get(str(animal_id), {}).get("state", {})
    for field in ("satiety", "energy", "mood"):
        if field in state:
            result_animal[field] = state[field]
    gain = min(100-before_satiety, {"main": 30, "supplement": 15, "wrong": 5}[feed_effect]) if action == "feed" else 0
    message = (f"吃得很香！饱食 +{gain:g}" if feed_effect == "main" else
               f"尝了点零食，饱食 +{gain:g}" if feed_effect == "supplement" else
               f"它不爱吃{FOOD_LABEL.get(feed_food, '这种食物')}，主食是{'、'.join(FOOD_LABEL.get(food, '专属食物') for food in mains) or '专属食物'}") if action == "feed" else None
    if message and progression and feed_effect in {'main', 'supplement'}:
        points = progression['affinity']['points']
        reaction = ('吃得很香', '开心地看了看你', '亲昵地摇了摇身子', '蹭了蹭你的手', '依偎着你，舍不得离开')
        tier = sum(points >= cutoff for cutoff in (10, 30, 70, 150))
        message = f'{reaction[tier]}！饱食 +{gain:g}'
    return {"animal": result_animal, "state": state, "inventory": inventory,
            "affinity": progression['affinity'] if progression else None,
            "feedMessage": message, "satietyGain": gain,
            "apples": inventory.get("apple", 0) if inventory else None, "leveledUp": False,
            "feedEffect": feed_effect, "feedFood": feed_food}


@router.post("/rateAnimal")
async def rate_animal(request: Request, body: dict[str, Any] = Body(...), user=Depends(get_current_user_optional)) -> dict[str, Any]:
    try:
        animal_id, stars = int(body.get("animalId")), int(body.get("stars"))
    except (TypeError, ValueError):
        raise HTTPException(400, "stars 须为 1-5 的整数，且需 deviceId")
    device_id = str(body.get("deviceId") or "")
    if (not user and not device_id) or stars < 1 or stars > 5:
        raise HTTPException(400, "stars 须为 1-5 的整数，游客还需 deviceId")
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        animal = await conn.fetchrow("SELECT * FROM animals WHERE id=$1 FOR UPDATE", animal_id)
        if not animal:
            raise HTTPException(404, "找不到这只动物")
        guest_session_id = str(body.get("guestSessionId") or "")
        if _camel_animal(animal, device_id, user["id"] if user else None, guest_session_id)["isMine"]:
            raise HTTPException(403, "不能给自己的动物打分")
        rating_key = f"user:{user['id']}" if user else device_id
        ratings = dict(animal["ratings"] or {})
        if rating_key in ratings:
            raise HTTPException(409, "每只动物每位用户只能打一次分")
        ratings[rating_key] = stars
        values = list(ratings.values())
        avg = round(sum(values) / len(values), 1)
        await conn.execute("UPDATE animals SET ratings=$2,rating_count=$3,rating_avg=$4 WHERE id=$1", animal_id, ratings, len(values), avg)
        dev = await _user_state(conn, user["id"], lock=True) if user else await _device(conn, device_id, lock=True)
        from .domain.progression import interaction
        progression = await interaction(conn, user, device_id, animal_id, 'rate', task_day())
        tasks = dict(dev["tasks"] or {}); tasks["rate"] = tasks.get("rate", 0) + 1
        if user:
            await conn.execute("UPDATE users SET rate_count=rate_count+1,five_star_count=five_star_count+$2,tasks=$3,keeper_points=keeper_points+3,updated_at=now() WHERE id=$1", user["id"], 1 if stars == 5 else 0, tasks)
        else:
            await conn.execute("UPDATE devices SET rate_count=rate_count+1,five_star_count=five_star_count+$2,tasks=$3,keeper_points=keeper_points+3 WHERE device_id=$1", device_id, 1 if stars == 5 else 0, tasks)
        updated = await _user_state(conn, user["id"]) if user else await _device(conn, device_id)
        await refresh_achievements(conn, updated, user, device_id)
        await _add_board(conn, user.get("nickname") if user else None, 3)
        event = await conn.fetchrow("INSERT INTO world_events(actor_id,action,target_id,delta) VALUES(NULL,'visitor_rate',$1,$2::jsonb) RETURNING *", animal_id, {"stars": stars, "nickname": str(body.get("nickname") or "游客")})
        animal = await conn.fetchrow("SELECT * FROM animals WHERE id=$1", animal_id)
    payload = dict(event); payload["ts"] = payload["ts"].isoformat(); await request.app.state.harness.publish(payload)
    return {"animal": _camel_animal(animal, device_id, user["id"] if user else None)}


@router.post("/collectFood")
async def collect_food(request: Request, body: dict[str, Any] = Body(...), user=Depends(get_current_user_optional)) -> dict[str, Any]:
    device_id, source_id = body.get("deviceId"), str(body.get("sourceId") or "")
    source = SOURCE_MAP.get(source_id)
    if (not user and not device_id) or not source:
        raise HTTPException(400, "游客需要 deviceId，并需提供合法的 sourceId")
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        await _ensure_and_refresh_sources(conn)
        row = await conn.fetchrow("SELECT * FROM sources WHERE id=$1 FOR UPDATE", source_id)
        if not row or row["stock"] < 1:
            raise HTTPException(409, f"这里的{FOOD_LABEL[source['food']]}采完啦，等一会儿再长出来")
        dev = await _user_state(conn, user["id"], lock=True) if user else await _device(conn, str(device_id), lock=True)
        inventory = dict(dev["inventory"] or {}); inventory[source["food"]] = inventory.get(source["food"], 0) + 1
        await take_source_food(conn, source_id)
        if user:
            await conn.execute("UPDATE users SET inventory=$2,pick_count=pick_count+1,updated_at=now() WHERE id=$1", user["id"], inventory)
        else:
            await conn.execute("UPDATE devices SET inventory=$2,pick_count=pick_count+1 WHERE device_id=$1", str(device_id), inventory)
        updated = await _user_state(conn, user["id"]) if user else await _device(conn, str(device_id))
        await refresh_achievements(conn, updated, user, device_id)
        rows = await conn.fetch("SELECT id,stock,updated_at FROM sources")
    return {"inventory": inventory, "food": source["food"], "foodLabel": FOOD_LABEL[source["food"]],
            "stock": row["stock"] - 1, "sources": {r["id"]: {"stock": r["stock"], "updated_at": r["updated_at"]} for r in rows}}


@router.post("/pickApple")
async def pick_apple(request: Request, body: dict[str, Any] = Body(...), user=Depends(get_current_user_optional)) -> dict[str, Any]:
    device_id, tree_id = body.get("deviceId"), str(body.get("treeId") or "")
    if (not user and not device_id) or tree_id not in TREE_IDS:
        raise HTTPException(400, "游客需要 deviceId，并需提供合法的 treeId")
    result = await collect_food(request, {"deviceId": device_id, "sourceId": "apple-tree"}, user)
    async with request.app.state.pool.acquire() as conn:
        trees = {r["id"]: {"apples": r["apples"]} for r in await conn.fetch("SELECT id,apples FROM trees")}
    return {"apples": result["inventory"].get("apple", 0), "inventory": result["inventory"],
            "treeApples": result["stock"], "trees": trees, "sources": result["sources"]}


@router.post("/addKeeperPoints")
async def add_keeper_points(request: Request, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    nickname = str(body.get("nickname") or "")[:20]
    try:
        points = float(body.get("points"))
    except (TypeError, ValueError):
        points = 0
    if not nickname or points <= 0:
        raise HTTPException(400, "需要 nickname 和正数 points")
    week = _week_key()
    async with request.app.state.pool.acquire() as conn:
        row = await conn.fetchrow("""INSERT INTO keeper_board(nickname,points,week) VALUES($1,$2,$3)
            ON CONFLICT(nickname,week) DO UPDATE SET points=keeper_board.points+EXCLUDED.points RETURNING points""", nickname, int(points), week)
    return {"nickname": nickname, "points": row["points"], "week": week}


# The new analyze/birth pipeline owns admission and frame generation. These two
# aliases intentionally delegate through app.state callables installed by main.
@router.post("/admitAnimal")
async def admit_compat(request: Request, body: dict[str, Any] = Body(...)) -> Any:
    handler = getattr(request.app.state, "legacy_admit_handler", None)
    if not handler:
        raise HTTPException(503, "新入园流水线尚未就绪")
    return await handler(body)


@router.post("/generateFrames")
async def frames_compat(request: Request, body: dict[str, Any] = Body(...)) -> Any:
    handler = getattr(request.app.state, "legacy_frames_handler", None)
    if not handler:
        raise HTTPException(503, "动作帧流水线尚未就绪")
    return await handler(body)


@router.post("/reviewDrawing")
async def review_compat(request: Request, body: dict[str, Any] = Body(...)) -> Any:
    handler = getattr(request.app.state, "legacy_review_handler", None)
    if not handler:
        raise HTTPException(503, "新分析流水线尚未就绪")
    return await handler(body)


COUNTERS = ("keeper_points", "feed_count", "rate_count", "five_star_count", "pick_count", "play_count", "soothe_count")


def merge_progress(account: dict, device: dict, today: str) -> dict:
    """Idempotent max merge; expired daily progress must never be resurrected."""
    result = {key: max(account.get(key, 0), device.get(key, 0)) for key in COUNTERS}
    result["achievements"] = sorted(set(account.get("achievements") or []) | set(device.get("achievements") or []))
    current = [row for row in (account, device) if row.get("tasks_date") == today]
    result["tasks"] = {key: max((row.get("tasks") or {}).get(key, 0) for row in current) for key in set().union(*(set(row.get("tasks") or {}) for row in current)) if key != "petAnimals"}
    pet_animals = sorted(set().union(*(set((row.get("tasks") or {}).get("petAnimals", [])) for row in current)))
    if pet_animals:
        result["tasks"].update(petAnimals=pet_animals, pet=max(result["tasks"].get("pet", 0), len(pet_animals)))
    result["tasks_claimed"] = sorted(set().union(*(set(row.get("tasks_claimed") or []) for row in current)))
    result["tasks_date"] = today
    return result


async def merge_device_progress(conn, user_id: int, device_id: str) -> None:
    # Caller owns the transaction. Do not merge consumable inventory: repeated
    # login must not restore food already spent on the account.
    account = await _user_state(conn, user_id, lock=True)
    device = await _device(conn, device_id, lock=True)
    from .domain.affinity import merge_device_affinity
    await merge_device_affinity(conn, user_id, device_id)
    merged = merge_progress(account, device, task_day())
    keys = list(merged)
    await conn.execute("UPDATE users SET " + ",".join(f"{key}=${i+2}" for i, key in enumerate(keys)) + ",updated_at=now() WHERE id=$1", user_id, *(merged[key] for key in keys))


def visitor_name(user, animal) -> str:
    return (user.get("nickname") or "园主") if user and animal.get("owner_user_id") == user["id"] else "一位游客"


async def refresh_achievements(conn, dev: dict, user=None, device_id=None) -> list[str]:
    rules = {"first-feed": ("feed_count", 1), "first-rate": ("rate_count", 1),
             "friend-play": ("play_count", 1), "feed-ten": ("feed_count", 10),
             "five-star-ten": ("five_star_count", 10), "keeper-hundred": ("keeper_points", 100),
             "apple-picker": ("pick_count", 10)}
    unlocked = {key for key, (field, target) in rules.items() if dev.get(field, 0) >= target}
    # Collection achievements describe the zoo, not arbitrary device ownership.
    stats = await conn.fetchrow("SELECT count(DISTINCT species) species, COALESCE(max(level),1) level FROM animals WHERE birth_status='born'")
    if stats and stats["species"] >= 5: unlocked.add("five-species")
    if stats and stats["level"] >= 2: unlocked.add("level-two")
    previous = set(dev.get("achievements") or [])
    progress = {key: {"progress": min(target, dev.get(field, 0)), "target": target}
                for key, (field, target) in rules.items()}
    progress["five-species"] = {"progress": min(5, stats["species"] if stats else 0), "target": 5}
    progress["level-two"] = {"progress": min(2, stats["level"] if stats else 0), "target": 2}
    for key in previous:
        if key in progress:
            progress[key]["progress"] = progress[key]["target"]
    dev["achievementProgress"] = progress
    dev["achievements"] = sorted(previous | unlocked)
    if unlocked - previous:
        table, key, identity = ("users", "id", user["id"]) if user else ("devices", "device_id", device_id)
        await conn.execute(f"UPDATE {table} SET achievements=$2 WHERE {key}=$1", identity, dev["achievements"])
    return sorted(unlocked - previous)


async def record_visitor_action(conn, user, device_id, action: str, animal_id: int) -> dict:
    """Shared world-events accounting. Caller supplies an open transaction."""
    if action not in {"pet", "soothe", "call"}:
        raise ValueError("unsupported visitor action")
    if not user and not device_id:
        raise HTTPException(400, "游客需要 deviceId")
    dev = await _user_state(conn, user["id"], lock=True) if user else await _device(conn, device_id, lock=True)
    tasks = dict(dev.get("tasks") or {})
    if action == "pet":
        # Keep distinct animals for the fallback daily task.
        seen = set(tasks.get("petAnimals", [])); seen.add(str(animal_id))
        tasks.update(petAnimals=sorted(seen), pet=len(seen))
    elif action == "soothe":
        tasks["soothe"] = tasks.get("soothe", 0) + 1
    table, key, identity = ("users", "id", user["id"]) if user else ("devices", "device_id", device_id)
    await conn.execute(f"UPDATE {table} SET tasks=$2,soothe_count=soothe_count+$3,keeper_points=keeper_points+$4 WHERE {key}=$1", identity, tasks, int(action == "soothe"), 4 if action == "soothe" else 0)
    dev.update(tasks=tasks, soothe_count=dev.get("soothe_count", 0)+int(action == "soothe"), keeper_points=dev.get("keeper_points", 0)+(4 if action == "soothe" else 0))
    new = await refresh_achievements(conn, dev, user, device_id)
    return {"tasks": tasks, "achievements": dev["achievements"], "newAchievements": new}


async def available_tasks(conn, device_id, user=None, guest_session_id=None) -> list[dict]:
    rating_key = f"user:{user['id']}" if user else device_id or ""
    available = await conn.fetchval("""SELECT EXISTS(SELECT 1 FROM animals WHERE birth_status='born'
        AND NOT (COALESCE(ratings,'{}'::jsonb) ? $1)
        AND NOT (owner_user_id IS NOT DISTINCT FROM $2::bigint AND $2::bigint IS NOT NULL)
        AND NOT ($2::bigint IS NULL AND owner_user_id IS NULL AND guest_created AND NOT guest_released
          AND device_id=$3 AND (guest_session_id IS NULL OR guest_session_id=$4)))""", rating_key, user["id"] if user else None, device_id, guest_session_id)
    return [({"id": "pet", "label": "抚摸 2 只动物", "target": 2, "route": "map"} if task["id"] == "rate" and not available else task) for task in daily_tasks(task_day())]
