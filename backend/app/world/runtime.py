"""Persisted world weather and rule-owned signature memory helpers."""
import random

from world_harness.snapshot import read_state, sync_state
from world_harness.tick import serialized_update
from app.domain.weather import weather_state
from app.domain.species_behavior import eligible_actions


async def sync_weather(pool, redis, day, publish):
    expected = weather_state(day)
    return await sync_state(pool, redis, 'world:state', expected,
                            lambda conn: persist_weather(conn, day, expected),
                            publish, 'weather_changed', 'world')


async def persist_weather(conn, day, expected):
    row = await conn.fetchrow('SELECT * FROM world_state WHERE id=1 FOR UPDATE')
    changed = row is None or row['game_date'] != day
    if changed:
        await conn.execute('''INSERT INTO world_state(id,game_date,weather,weather_seed,season)
            VALUES(1,$1,$2,$3,$4) ON CONFLICT(id) DO UPDATE SET
            game_date=$1,weather=$2,weather_seed=$3,season=$4,updated_at=now()''',
            day, expected['weather'], expected['weatherSeed'], expected['season'])
    return changed

async def read_world(pool, redis):
    return await read_state(redis, 'world:state', lambda: read_weather(pool))


async def read_weather(pool):
    row = await pool.fetchrow('SELECT * FROM world_state WHERE id=1')
    if row is None:
        raise RuntimeError('world_state migration has not been initialized')
    result = {'gameDate':row['game_date'].isoformat(), 'weather':row['weather'],
              'weatherSeed':row['weather_seed'], 'season':row['season'], 'activeEvent':None}
    return result


async def signature_tick(pool, aid, animal, own, contexts, day):
    own.pop('actionAnim', None)
    own.pop('signatureAction', None)
    if own.get('intent') not in {'walk','social','play','sunbathe','groom','rest','friend','shelter'}:
        return
    if float(own.get('state', {}).get('mood', 0)) < 50 or random.random() >= .25:
        return
    # DB record locks give restart-safe, transactional caps without new tables.
    async def locked(conn):
        memory = await conn.fetchrow('''SELECT id,metadata FROM animal_memories
            WHERE animal_id=$1 AND metadata->>'signatureDay'=$2 ORDER BY id LIMIT 1''', aid, day)
        counts = dict(memory['metadata'].get('counts', {})) if memory else {}
        choices = eligible_actions(animal, contexts, counts)
        if not choices:
            return
        action = random.choice(choices)
        counts[action.id] = counts.get(action.id, 0)+1
        metadata = {'signatureDay':day, 'counts':counts}
        if memory:
            await conn.execute('UPDATE animal_memories SET metadata=$2::jsonb WHERE id=$1', memory['id'], metadata)
        else:
            await conn.execute('''INSERT INTO animal_memories(animal_id,importance,content,metadata)
                VALUES($1,1,$2,$3::jsonb)''', aid, action.label, metadata)
        return action

    action = await serialized_update(pool, aid, locked)
    if action is None:
        return
    own.update(phaseLabel=action.label, intentLabel=action.label,
               actionAnim=action.animation, signatureAction=action.id)


def start_scheduler(app, run_daily_regression):
    from apscheduler.schedulers.asyncio import AsyncIOScheduler
    from world_harness.host import schedule_movement
    from app.domain.lifecycle import cleanup_expired_guests, retry_animal_deletions

    scheduler = AsyncIOScheduler(timezone="Asia/Shanghai")
    scheduler.add_job(run_daily_regression, "cron", hour=0, minute=0, id="daily-growth-regression", max_instances=1, coalesce=True)
    scheduler.add_job(app.state.harness.run_daily_cognition, "cron", hour=5, minute=0, id="daily-animal-cognition", max_instances=1, coalesce=True)
    scheduler.add_job(cleanup_expired_guests, "interval", minutes=1, args=[app], id="guest-animal-cleanup", max_instances=1, coalesce=True)
    schedule_movement(scheduler, app.state.harness.advance_paths, seconds=20, job_id="world-movement-advance")
    scheduler.add_job(retry_animal_deletions, "interval", seconds=30, args=[app], id="animal-deletion-cleanup", max_instances=1)
    from app.domain.npc.director import run_jobs
    scheduler.add_job(run_jobs, "interval", seconds=15, args=[app.state.harness], id="npc-director", max_instances=1, coalesce=True)
    scheduler.start()
    return scheduler
