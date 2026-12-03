"""Persisted world weather and rule-owned signature memory helpers."""
import json
import random
from .weather import weather_state
from .species_behavior import eligible_actions


async def sync_weather(pool, redis, day, publish):
    expected = weather_state(day)
    async with pool.acquire() as conn, conn.transaction():
        row = await conn.fetchrow('SELECT * FROM world_state WHERE id=1 FOR UPDATE')
        changed = row is None or row['game_date'] != day
        if changed:
            await conn.execute('''INSERT INTO world_state(id,game_date,weather,weather_seed,season)
                VALUES(1,$1,$2,$3,$4) ON CONFLICT(id) DO UPDATE SET
                game_date=$1,weather=$2,weather_seed=$3,season=$4,updated_at=now()''',
                day, expected['weather'], expected['weatherSeed'], expected['season'])
    await redis.set('world:state', json.dumps(expected, ensure_ascii=False))
    if changed:
        await publish({'type':'weather_changed', 'world':expected})
    return expected


async def read_world(pool, redis):
    raw = await redis.get('world:state')
    if raw:
        return json.loads(raw)
    row = await pool.fetchrow('SELECT * FROM world_state WHERE id=1')
    if row is None:
        raise RuntimeError('world_state migration has not been initialized')
    result = {'gameDate':row['game_date'].isoformat(), 'weather':row['weather'],
              'weatherSeed':row['weather_seed'], 'season':row['season'], 'activeEvent':None}
    await redis.set('world:state', json.dumps(result, ensure_ascii=False))
    return result


async def signature_tick(pool, aid, animal, own, contexts, day):
    own.pop('actionAnim', None)
    own.pop('signatureAction', None)
    if own.get('intent') not in {'walk','social','play','sunbathe','groom','rest','friend','shelter'}:
        return
    if float(own.get('state', {}).get('mood', 0)) < 50 or random.random() >= .25:
        return
    # DB record locks give restart-safe, transactional caps without new tables.
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute('SELECT pg_advisory_xact_lock($1::bigint)', aid)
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
    own.update(phaseLabel=action.label, intentLabel=action.label,
               actionAnim=action.animation, signatureAction=action.id)
