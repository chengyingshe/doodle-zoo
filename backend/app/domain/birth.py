import asyncio
import json
import os
from functools import wraps
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

import asyncpg
import redis.asyncio as redis

from app.core import (POSES, POSE_PROMPTS, analyze_image, clamp, generate_image,
                   get_object, llm_json, now_values, public_url, put_object,
                   render_prompt, state_default)
from app.harness import AnimalHarness
from app.world import spawn_state
from app.species_behavior import behavior_fields
from app.imaging import ensure_transparent_png
from app.thumbnails import generate_thumbnails_safe


def dsn() -> str:
    return os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://", 1)


async def init_conn(conn):
    await conn.set_type_codec("json", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


@asynccontextmanager
async def worker_context():
    pool = await asyncpg.create_pool(dsn(), min_size=1, max_size=4, init=init_conn)
    client = redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
    harness = AnimalHarness(pool, client)
    try:
        yield pool, client, harness
    finally:
        await client.aclose()
        await pool.close()


async def _snapshot_add(harness: AnimalHarness, aid: int, habitat: str):
    lock = harness.redis.lock("lock:world:snapshot", timeout=20, blocking_timeout=20)
    async with lock:
        snap = await harness.get_snapshot()
        if str(aid) not in snap:
            snap[str(aid)] = {**state_default(habitat), **spawn_state({"habitat": habitat})}
        await harness.save_snapshot(snap)


async def _finalize_admission(pool, harness: AnimalHarness, aid: int):
    row = await pool.fetchrow("""SELECT a.id,a.name,a.habitat,p.rendered_prompt
      FROM animals a JOIN personas p ON p.animal_id=a.id
      WHERE a.id=$1 AND a.birth_status='born'""", aid)
    if not row:
        return
    await _snapshot_add(harness, aid, row["habitat"])
    await harness.add_agent(dict(row))
    await harness.generate_plan(aid)
    event = await pool.fetchrow("""SELECT * FROM world_events
      WHERE actor_id=$1 AND action='animal_born' AND published_at IS NULL ORDER BY id LIMIT 1""", aid)
    if event:
        payload = dict(event); payload["ts"] = payload["ts"].isoformat()
        await harness.publish(payload)
        await pool.execute("UPDATE world_events SET published_at=now() WHERE id=$1 AND published_at IS NULL", event["id"])


def alive_step(fn):
    """Serialize each birth stage with deletion, including external uploads.

    A session lock on a dedicated connection avoids holding a DB transaction
    open during image/LLM calls. Delete uses the matching transaction lock.
    """
    @wraps(fn)
    async def guarded(pool, *args):
        aid = args[-1]
        async with pool.acquire() as guard:
            await guard.execute("SELECT pg_advisory_lock($1)", aid)
            try:
                if not await guard.fetchval("SELECT 1 FROM animals WHERE id=$1", aid):
                    return False
                return await fn(pool, *args)
            finally:
                await guard.execute("SELECT pg_advisory_unlock($1)", aid)
    return guarded


@alive_step
async def analysis_step(pool, harness: AnimalHarness, aid: int):
    row = await pool.fetchrow("""SELECT a.id,a.name,a.image_key,a.birth_status,a.species,a.species_label,a.habitat,a.custom_species_id,b.analysis_status,b.usage
      FROM animals a JOIN birth_jobs b ON b.animal_id=a.id WHERE a.id=$1""", aid)
    if not row:
        return False
    if row["analysis_status"] == "complete":
        await _finalize_admission(pool, harness, aid)
        return True
    await pool.execute("""UPDATE birth_jobs SET analysis_status='running',analysis_attempts=analysis_attempts+1,
      updated_at=now(),errors=errors-'analysis' WHERE animal_id=$1""", aid)
    await pool.execute("UPDATE animals SET birth_status='analyzing' WHERE id=$1", aid)
    image = await asyncio.to_thread(get_object, row["image_key"])
    chosen_species = None
    if row["species"] != "pending":
        chosen_species = {
            "species": row["species"],
            "species_label": row["species_label"],
            "default_habitat": row["habitat"] or "林地",
        }
    result, usage = await analyze_image(image, "image/png", row["name"], chosen_species)
    if (roster_key := row['usage'].get('expansion_roster')):
        from app.expansion_animals import ROSTER
        _, habitat, diet, _, _ = ROSTER[roster_key]
        result.update(habitat=habitat, diet=diet)
    prompt = render_prompt(row["name"], {"traits_base": result["traits"], "attrs_base": result["attrs"], **result})
    async with pool.acquire() as conn, conn.transaction():
        locked = await conn.fetchrow("SELECT analysis_status FROM birth_jobs WHERE animal_id=$1 FOR UPDATE", aid)
        if not locked or locked["analysis_status"] == "complete":
            return True
        nocturnal, signature_action = behavior_fields(result)
        await conn.execute("""UPDATE animals SET species=$2,species_label=$3,habitat=$4,verdict='已入园',comment=$5,
          diet=$6,attrs=$7::jsonb,traits=$8::jsonb,birth_status='born',nocturnal=$9,signature_action=$10 WHERE id=$1""",
          aid, result["species"], result["species_label"], result["habitat"], result["keeper_comment"],
          result["diet"], result["attrs"], result["traits"], nocturnal, signature_action)
        await conn.execute("""INSERT INTO personas(animal_id,diet,traits_base,traits_now,attrs_base,attrs_now,backstory,voice,keeper_comment,source_image_key,prompt_version,rendered_prompt)
          SELECT $1,$2,$3::jsonb,$4::jsonb,$5::jsonb,$6::jsonb,$7,$8,$9,a.image_key,'v2.2',$10 FROM animals a WHERE a.id=$1
          ON CONFLICT(animal_id) DO NOTHING""", aid, result["diet"], result["traits"], now_values(result["traits"]),
          result["attrs"], now_values(result["attrs"]), result["backstory"], result["voice"], result["keeper_comment"], prompt)
        await conn.execute("""UPDATE birth_jobs SET analysis_status='complete',usage=usage||$2::jsonb,
          updated_at=now(),errors=errors-'analysis' WHERE animal_id=$1""", aid, {"analysis": usage})
        event = await conn.fetchrow("""INSERT INTO world_events(actor_id,action,delta) VALUES($1,'animal_born',$2::jsonb)
          ON CONFLICT(actor_id,action) WHERE action='animal_born' DO NOTHING RETURNING *""", aid, {"habitat": result["habitat"]})
    await _finalize_admission(pool, harness, aid)
    return True


@alive_step
async def frames_step(pool, harness: AnimalHarness, aid: int):
    row = await pool.fetchrow("SELECT image_key,frames FROM animals WHERE id=$1 AND birth_status='born'", aid)
    if not row:
        return
    frames = dict(row["frames"] or {})
    todo = [p for p in POSES if not frames.get(p)]
    if not todo:
        await pool.execute("UPDATE birth_jobs SET frames_status='complete',updated_at=now() WHERE animal_id=$1", aid)
        return
    await pool.execute("UPDATE birth_jobs SET frames_status='running',frame_attempts=frame_attempts+1,updated_at=now(),errors=errors-'frames' WHERE animal_id=$1", aid)
    source = await asyncio.to_thread(get_object, row["image_key"])
    failures = {}
    async def one(p):
        try:
            image = await generate_image(source, POSE_PROMPTS[p])
            image = await asyncio.to_thread(ensure_transparent_png, image)
            key = f"frames/{aid}-{p}.png"
            await asyncio.to_thread(put_object, key, image)
            await asyncio.to_thread(generate_thumbnails_safe, key, image)
            frames[p] = public_url(key)
        except Exception as exc:
            failures[p] = type(exc).__name__
    await asyncio.gather(*(one(p) for p in todo))
    status = "complete" if all(frames.get(p) for p in POSES) else "partial"
    await pool.execute("UPDATE animals SET frames=$2::jsonb WHERE id=$1", aid, frames)
    await pool.execute("""UPDATE birth_jobs SET frames_status=$2,errors=errors||$3::jsonb,updated_at=now(),
      completed_at=CASE WHEN $2='complete' AND relationships_status='complete' THEN now() ELSE completed_at END WHERE animal_id=$1""",
      aid, status, {"frames": failures} if failures else {})
    if status == "complete":
        await harness.publish({"type": "frames_complete", "animalId": aid, "ts": datetime.now(timezone.utc).isoformat()})


@alive_step
async def relationships_step(pool, aid: int):
    status = await pool.fetchval("SELECT relationships_status FROM birth_jobs WHERE animal_id=$1", aid)
    if status == "complete":
        return
    new = await pool.fetchrow("""SELECT a.id,a.species,a.species_label,a.habitat,p.traits_base,p.backstory,p.diet,p.attrs_base
      FROM animals a JOIN personas p ON p.animal_id=a.id WHERE a.id=$1 AND a.birth_status='born'""", aid)
    if not new:
        return
    await pool.execute("UPDATE birth_jobs SET relationships_status='running',relationship_attempts=relationship_attempts+1,updated_at=now(),errors=errors-'relationships' WHERE animal_id=$1", aid)
    others = await pool.fetch("""SELECT a.id,a.species,a.species_label,a.habitat,p.traits_base,p.backstory,p.diet,p.attrs_base
      FROM animals a JOIN personas p ON p.animal_id=a.id WHERE a.id<>$1 AND a.birth_status='born'""", aid)
    failures = []
    for old in others:
        rel = {"kind": "淡漠", "affinity": 0, "trust": 0, "summary": "尚未有深入交集"}
        if len(others) < 20 or old["habitat"] == new["habitat"]:
            prompt = "判断两只动物初始关系。结合种类先验、食性、凶猛度与看图性格，但种类先验不是结论。只返回JSON: kind(亲近/玩伴/敬畏/捕食本能/较劲/淡漠), affinity(-1到1), trust(0到1), summary(一句来历)。"
            try:
                rel, _ = await llm_json([{"role":"system","content":prompt},{"role":"user","content":json.dumps({"new":dict(new),"other":dict(old)},ensure_ascii=False,default=str)}])
            except Exception:
                failures.append(old["id"])
        a, b = sorted((aid, old["id"]))
        async with pool.acquire() as conn, conn.transaction():
            # The other animal may have been released during the LLM call.
            living = await conn.fetch("SELECT id FROM animals WHERE id=ANY($1::bigint[]) ORDER BY id FOR KEY SHARE", [a, b])
            if len(living) != 2:
                continue
            await conn.execute("""INSERT INTO relationships(a_id,b_id,kind,affinity,trust,summary) VALUES($1,$2,$3,$4,$5,$6)
              ON CONFLICT(a_id,b_id) DO UPDATE SET kind=EXCLUDED.kind,affinity=EXCLUDED.affinity,trust=EXCLUDED.trust,summary=EXCLUDED.summary""",
              a, b, str(rel.get("kind", "淡漠"))[:50], clamp(float(rel.get("affinity", 0)), -1, 1),
              clamp(float(rel.get("trust", 0)), 0, 1), str(rel.get("summary", "尚未有深入交集"))[:500])
    final = "complete" if not failures else "partial"
    await pool.execute("""UPDATE birth_jobs SET relationships_status=$2,errors=errors||$3::jsonb,updated_at=now(),
      completed_at=CASE WHEN $2='complete' AND frames_status='complete' THEN now() ELSE completed_at END WHERE animal_id=$1""",
      aid, final, {"relationships": failures} if failures else {})


async def run_pipeline(aid: int):
    async with worker_context() as (pool, _redis, harness):
        if not await pool.fetchval("SELECT 1 FROM animals WHERE id=$1", aid):
            return "deleted"
        await analysis_step(pool, harness, aid)
        await frames_step(pool, harness, aid)
        await relationships_step(pool, aid)
        return "complete"


async def mark_failure(aid: int, exc: Exception, exhausted: bool):
    async with worker_context() as (pool, _redis, _harness):
        job = await pool.fetchrow("SELECT analysis_status,frames_status,relationships_status FROM birth_jobs WHERE animal_id=$1", aid)
        if not job:
            return False
        step = "analysis" if job["analysis_status"] != "complete" else ("frames" if job["frames_status"] == "running" else "relationships")
        status = "failed" if exhausted else "queued"
        await pool.execute(f"UPDATE birth_jobs SET {step}_status=$2,errors=errors||$3::jsonb,updated_at=now() WHERE animal_id=$1", aid, status, {step: type(exc).__name__})
        if step == "analysis" and exhausted:
            await pool.execute("UPDATE animals SET birth_status='failed' WHERE id=$1", aid)
        return bool(await pool.fetchval("SELECT 1 FROM animals WHERE id=$1", aid))
