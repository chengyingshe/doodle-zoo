"""Zoo public context and asynchronous director job consumer."""
from datetime import date

from world_harness.cognition import director as engine

from ..interactions import persist, publish_rows
from . import note
from ..planting import CROPS
from app.domain.weather import weather_state
from app.domain.calendar import arrival_game_date
from ..workshop import ITEMS

from app.world.domain_pack.cognition import FALLBACK, LIMITS, TIMEOUT, WEATHER, SEASONS, messages, template

public_label = engine.public_label


async def summary(pool, snapshot, day, hhmm, world):
    async with pool.acquire() as conn:
        animals = await conn.fetch("SELECT id,name,species_label,habitat,created_at FROM animals WHERE birth_status='born' ORDER BY id LIMIT 150")
        events = await conn.fetch('SELECT event_type,start_game_min,status FROM world_events_calendar WHERE game_date=$1 ORDER BY start_game_min LIMIT 20', day)
        crafts = await conn.fetch('SELECT recipe_key,count(*) AS count FROM craft_log WHERE finished_at>=now()-interval \'2 hours\' GROUP BY recipe_key ORDER BY count DESC,recipe_key LIMIT 10')
        crops = await conn.fetch("SELECT state,crop,count(*) AS count FROM garden_plots WHERE state<>'empty' GROUP BY state,crop ORDER BY state,crop")
    from app.domain.calendar import LABELS
    return {
        'day': day.isoformat(), 'time': hhmm, 'weather': WEATHER.get(world.get('weather'), '未知'),
        'season': SEASONS.get(world.get('season'), '未知'),
                'animals': [{**engine.public_fields(row, labels=('name','species_label','habitat')),
                     **engine.public_fields(snapshot.get(str(row['id']), {}).get('state', {}),
                                            numbers=('satiety','energy','mood'))} for row in animals],
        'arrivals': [public_label(row['name']) for row in animals if row['created_at'] and arrival_game_date(row['created_at']) == day],
        'events': [{'label': LABELS.get(row['event_type'], '园中活动'), 'minute': row['start_game_min'], 'status': row['status']} for row in events],
        'workshop': {ITEMS[r['recipe_key']]['label']: r['count'] for r in crafts if r['recipe_key'] in ITEMS},
        'garden': [{'crop': CROPS[r['crop']]['label'], 'state': r['state'], 'count': r['count']} for r in crops if r['crop'] in CROPS],
    }


async def reserve(pool, kind, ip_key=None, *, cycle=None):
    return await engine.reserve(pool, kind, ip_key, limits=LIMITS, cycle=cycle)


settings = engine.settings
usage_today = engine.usage_today


def relay(messages, streaming, config):
    return engine.relay(messages, streaming, config, timeout=TIMEOUT)


def answer(pool, kind, prompts, fallback, ip_key=None, *, cycle=None):
    async def claim(pool, kind, ip_key):
        return await reserve(pool, kind, ip_key, cycle=cycle)
    return engine.answer(pool, kind, prompts, fallback, ip_key, settings=settings,
                         reserve=claim, relay=relay, timeout=TIMEOUT)


async def run_jobs(harness):
    from app.world.animal_harness import game_time
    clock = game_time()
    day = date.fromisoformat(clock['day'])
    # Independent scheduler: never hold the tick snapshot lock across network I/O.
    lock = harness.redis.lock('lock:npc:director', timeout=75, blocking=False)
    if not await lock.acquire():
        return
    try:
        if clock['hhmm'] >= '06:00' and getattr(harness, '_npc_brief_day', None) != day:
            await harness.pool.execute("""INSERT INTO npc_director_jobs(game_day,kind,event_id,hhmm)
                VALUES($1,'briefing',0,$2) ON CONFLICT DO NOTHING""", day, clock['hhmm'])
            harness._npc_brief_day = day
        job = await harness.pool.fetchrow('''SELECT * FROM npc_director_jobs WHERE game_day=$1 AND NOT finished
            ORDER BY CASE WHEN kind='briefing' THEN 0 ELSE 1 END,hhmm,event_id LIMIT 1''', day)
        if job is None:
            return
        kind, eid, label = job['kind'], job['event_id'], public_label(job['label'])
        context = await summary(harness.pool, await harness.get_snapshot(), day, clock['hhmm'], weather_state(day))
        instruction = '用中文写2–4句晨会简报，只返回正文。' if kind == 'briefing' else f'就刚开始的活动「{label}」写一句中文到场点评，只返回正文。'
        # Persist a pessimistic claim before a paid call so crash recovery can
        # publish a template without spending again for this game day/event.
        async with harness.pool.acquire() as conn, conn.transaction():
            existing = await conn.fetchval('''UPDATE npc_director_jobs SET started=true
                WHERE game_day=$1 AND kind=$2 AND event_id=$3 AND NOT started RETURNING started''', day, kind, eid)
        fallback = template(kind, context, label)
        text, used_fallback = fallback, True
        if existing:
            async for text, used_fallback, _ in answer(harness.pool, kind, messages(context, [{'role':'user','content':instruction}]), fallback, cycle=day):
                pass
        async with harness.redis.lock('lock:world:snapshot', timeout=20, blocking_timeout=20):
            async with harness.pool.acquire() as conn, conn.transaction():
                rows = await persist(conn, dict(day=day.isoformat(),hhmm=job['hhmm']),
                                     [note('director_'+kind,'director',text=text, fallback=used_fallback)], details=True, strict=True)
                await conn.execute('UPDATE npc_director_jobs SET finished=true WHERE game_day=$1 AND kind=$2 AND event_id=$3', day, kind, eid)
            await publish_rows(harness.redis, rows)
    finally:
        await lock.release()
