"""Animal lifecycle operations shared by guest cleanup and administrators."""
from __future__ import annotations

import asyncio
import json
from typing import Any

from .core import minio_client


def _object_key(value: str | None) -> str | None:
    if not value:
        return None
    marker = "/img/"
    if marker in value:
        remainder = value.split(marker, 1)[1]
        return remainder.split("/", 1)[1] if "/" in remainder else None
    return value


async def delete_animal(app: Any, animal_id: int) -> bool:
    """Delete an animal and every external resource associated with it."""
    async with app.state.pool.acquire() as conn, conn.transaction():
        row = await conn.fetchrow("SELECT image_key,frames FROM animals WHERE id=$1 FOR UPDATE", animal_id)
        if not row:
            return False
        keys = {_object_key(row["image_key"])}
        keys.update(_object_key(value) for value in (row["frames"] or {}).values())
        # These deletes are explicit both for old databases without FKs and for
        # world_events, whose FKs intentionally use ON DELETE SET NULL.
        await conn.execute("DELETE FROM relationships WHERE a_id=$1 OR b_id=$1", animal_id)
        await conn.execute("DELETE FROM world_events WHERE actor_id=$1 OR target_id=$1", animal_id)
        for table in ("agent_states", "attr_snapshots", "birth_jobs", "personas"):
            await conn.execute(f"DELETE FROM {table} WHERE animal_id=$1", animal_id)
        await conn.execute("DELETE FROM animals WHERE id=$1", animal_id)

    client = minio_client()
    for key in keys:
        if key:
            try:
                await asyncio.to_thread(client.remove_object, __import__("os").environ["MINIO_BUCKET"], key)
            except Exception:
                # Database cleanup must not leave the animal alive merely because
                # an object was already absent or storage was temporarily down.
                pass
    lock = app.state.redis.lock("lock:world:snapshot", timeout=20, blocking_timeout=20)
    async with lock:
        snapshot = await app.state.harness.get_snapshot()
        snapshot.pop(str(animal_id), None)
        await app.state.harness.save_snapshot(snapshot)
    await app.state.redis.publish("world:events", json.dumps({"type": "animal_removed", "animalId": animal_id}))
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
            # One malformed animal must not stop release of the rest of the batch.
            continue
    return released
