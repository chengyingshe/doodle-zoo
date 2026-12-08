"""Animal lifecycle operations shared by guest cleanup and administrators."""
from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any

from fastapi import HTTPException

from app.domain.core import POSES
from app.infra.storage import minio_client
from app.infra.thumbnails import remove_derivatives

log = logging.getLogger(__name__)


def _object_key(value: str | None) -> str | None:
    if not value:
        return None
    marker = "/img/"
    if marker in value:
        remainder = value.split(marker, 1)[1]
        return remainder.split("/", 1)[1] if "/" in remainder else None
    return value


def check_release_owner(row, user, device_id, guest_session_id):
    if user:
        allowed = row["owner_user_id"] == user["id"]
    else:
        # Expired sessions are intentionally cleared by release_guest_animal.
        # Claimable animals therefore use the same device proof as adoption.
        allowed = bool(row["owner_user_id"] is None and row["guest_created"]
                       and device_id and row["device_id"] == device_id
                       and (row["guest_released"] or
                            (guest_session_id and row["guest_session_id"] == guest_session_id)))
    if not allowed:
        raise HTTPException(403, "只有主人可以放生这只动物")
    if row["birth_status"] != "born":
        raise HTTPException(409, "它还在出生中，稍后再放生")


async def finish_animal_deletion(app: Any, animal_id: int):
    # Lock the outbox row so scheduled retries and the request cannot race.
    async with app.state.pool.acquire() as conn, conn.transaction():
        pending = await conn.fetchrow("SELECT * FROM animal_deletions WHERE animal_id=$1 FOR UPDATE", animal_id)
        if not pending:
            return
        client = minio_client()
        for key in pending["object_keys"]:
            await asyncio.to_thread(remove_derivatives, client, os.environ["MINIO_BUCKET"], key)
            await asyncio.to_thread(client.remove_object, os.environ["MINIO_BUCKET"], key)
        lock = app.state.redis.lock("lock:world:snapshot", timeout=20, blocking_timeout=20)
        async with lock:
            # Atomic tombstone + removal also prevents stale snapshot writers
            # from restoring this animal after deletion.
            await app.state.redis.eval("""
              redis.call('SADD', 'world:deleted', ARGV[1])
              local raw = redis.call('GET', 'world:snapshot')
              if raw then
                local snap = cjson.decode(raw)
                snap[ARGV[1]] = nil
                redis.call('SET', 'world:snapshot', cjson.encode(snap))
              end
              return 1
            """, 0, str(animal_id))
        app.state.harness.agents.pop(animal_id, None)
        app.state.harness.locks.pop(animal_id, None)
        await app.state.redis.publish("world:events", json.dumps(pending["event"], ensure_ascii=False))
        await conn.execute("DELETE FROM animal_deletions WHERE animal_id=$1", animal_id)


async def retry_animal_deletions(app: Any):
    for row in await app.state.pool.fetch("SELECT animal_id FROM animal_deletions ORDER BY created_at"):
        try:
            await finish_animal_deletion(app, row["animal_id"])
        except Exception:
            log.exception("Animal resource cleanup pending: %s", row["animal_id"])


async def delete_animal(app: Any, animal_id: int, *, release=False, user=None,
                        device_id=None, guest_session_id=None) -> bool:
    """Authorize and delete atomically; retain durable external cleanup work."""
    async with app.state.redis.lock('lock:world:snapshot', timeout=30, blocking_timeout=20), app.state.pool.acquire() as conn, conn.transaction():
        if release:
            # Fail promptly for queued/analyzing animals instead of waiting
            # for analysis to finish and then accepting their release.
            initial = await conn.fetchrow("SELECT * FROM animals WHERE id=$1", animal_id)
            if not initial:
                return False
            check_release_owner(initial, user, device_id, guest_session_id)
        # Same advisory lock as the birth worker, before any row locks.
        await conn.execute("SELECT pg_advisory_xact_lock($1)", animal_id)
        row = await conn.fetchrow("SELECT * FROM animals WHERE id=$1 FOR UPDATE", animal_id)
        if not row:
            return False
        if release:
            check_release_owner(row, user, device_id, guest_session_id)
        keys = {_object_key(row["image_key"]), _object_key(row["image_url"])}
        keys.update(_object_key(value) for value in (row["frames"] or {}).values())
        # Include partially uploaded frames not yet recorded in animals.frames.
        keys.update(f"frames/{animal_id}-{pose}.png" for pose in POSES)
        if row["guest_created"] and row["device_id"]:
            await conn.execute("""INSERT INTO devices(device_id,guest_created) VALUES($1,true)
              ON CONFLICT(device_id) DO UPDATE SET guest_created=true""", row["device_id"])
        await conn.execute("DELETE FROM relationships WHERE a_id=$1 OR b_id=$1", animal_id)
        await conn.execute("DELETE FROM animal_reflections WHERE animal_id=$1 OR target_id=$1", animal_id)
        await conn.execute("""DELETE FROM animal_memories WHERE animal_id=$1 OR event_id IN
          (SELECT id FROM world_events WHERE actor_id=$1 OR target_id=$1)""", animal_id)
        await conn.execute("DELETE FROM world_events WHERE actor_id=$1 OR target_id=$1", animal_id)
        for table in ("daily_plans", "agent_states", "attr_snapshots", "birth_jobs", "personas"):
            await conn.execute(f"DELETE FROM {table} WHERE animal_id=$1", animal_id)
        from . import workshop
        snapshot = await app.state.harness.get_snapshot()
        own = snapshot.get(str(animal_id), {})
        await workshop.reconcile(conn, {str(animal_id): own})
        await workshop.cancel(conn, animal_id, own)
        await conn.execute("DELETE FROM animals WHERE id=$1", animal_id)
        event = {"type": "animal_farewell" if release else "animal_removed", "animalId": animal_id}
        if release:
            event["name"] = row["name"]
        await conn.execute("INSERT INTO animal_deletions(animal_id,object_keys,event) VALUES($1,$2::jsonb,$3::jsonb)",
                           animal_id, sorted(key for key in keys if key), event)
    try:
        await finish_animal_deletion(app, animal_id)
    except Exception:
        log.exception("Animal resource cleanup pending: %s", animal_id)
        raise HTTPException(503, "动物已离园，资源清理正在重试")
    return True


async def release_guest_animal(app: Any, animal_id: int, conn: Any | None = None) -> bool:
    """Release guest ownership while keeping the animal and all of its resources."""
    executor = conn or app.state.pool
    result = await executor.execute(
        """UPDATE animals SET guest_released=true,guest_session_id=NULL
           WHERE id=$1 AND guest_created=true AND guest_released=false""",
        animal_id,
    )
    if result.endswith(" 0"):
        return False
    await app.state.redis.publish(
        "world:events", json.dumps({"type": "animal_released", "animalId": animal_id})
    )
    return True


async def cleanup_expired_guests(app: Any) -> int:
    ids = await app.state.pool.fetch(
        """SELECT id FROM animals WHERE guest_created=true AND guest_released=false
           AND last_heartbeat_at < now()-interval '10 minutes' ORDER BY id"""
    )
    released = 0
    for row in ids:
        try:
            released += bool(await release_guest_animal(app, row["id"]))
        except Exception:
            continue
    return released
