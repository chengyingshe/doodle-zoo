"""Compatibility rules and persistence for the pre-migration Vercel API.

PostgreSQL is the source of truth.  Visitor interactions are accepted and
recorded as world events; the world harness performs dynamic-state changes.
"""
from __future__ import annotations

from app.infra.thumbnails import image_fields

from datetime import date, datetime, timezone
from typing import Any

import asyncpg
from fastapi import HTTPException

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
from app.world.geometry import world_map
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
    from app.world.animal_harness import game_date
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
    from .affinity import merge_device_affinity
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
