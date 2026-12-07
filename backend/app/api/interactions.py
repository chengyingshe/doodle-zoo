"""Public read-only interaction theater endpoints."""
from fastapi import APIRouter, HTTPException, Query, Request

from ..domain.interactions import DETAILS, PARTICIPANTS, public_event

router = APIRouter(prefix='/api')


async def require_born(pool, aid):
    if not await pool.fetchval("SELECT 1 FROM animals WHERE id=$1 AND birth_status='born'", aid):
        raise HTTPException(404, '找不到这只动物')


async def page(pool, limit, before, aid=None):
    if aid is None:
        rows = await pool.fetch(f'''SELECT {DETAILS} FROM interaction_events e {PARTICIPANTS}
            WHERE e.id < $1 ORDER BY e.id DESC LIMIT $2''', before, limit + 1)
    else:
        rows = await pool.fetch(f'''WITH candidates AS (
           (SELECT id FROM interaction_events WHERE actor_type='animal' AND actor_id=$3 AND id<$1 ORDER BY id DESC LIMIT $2)
           UNION
           (SELECT id FROM interaction_events WHERE target_id=$3 AND id<$1 ORDER BY id DESC LIMIT $2)
         ) SELECT {DETAILS} FROM candidates c JOIN interaction_events e ON e.id=c.id
            {PARTICIPANTS} ORDER BY e.id DESC LIMIT $2''', before, limit + 1, aid)
    events = [public_event(row) for row in rows[:limit]]
    return {'events': events, 'next_before_id': events[-1]['id'] if len(rows) > limit else None}


@router.get('/world/interactions')
async def world(request: Request, limit: int = Query(50, ge=1, le=100),
                before_id: int = Query(2**63-1, ge=1, le=2**63-1)):
    from ..world.animal_harness import game_date
    pool = request.app.state.pool
    result = await page(pool, limit, before_id)
    if before_id == 2**63-1:
        fetchrow = getattr(pool, 'fetchrow', None)
        row = await fetchrow(f'''SELECT {DETAILS} FROM interaction_events e {PARTICIPANTS}
            WHERE e.actor_type='npc' AND e.actor_id=1 AND e.game_day=$1 AND e.event_type='director_briefing'
            ORDER BY e.id DESC LIMIT 1''', game_date()) if fetchrow else None
        result['briefing'] = public_event(row) if row else None
    return result


@router.get('/animals/{aid}/interactions')
async def animal(request: Request, aid: int, limit: int = Query(30, ge=1, le=100),
                 before_id: int = Query(2**63-1, ge=1, le=2**63-1)):
    pool = request.app.state.pool
    await require_born(pool, aid)
    return await page(pool, limit, before_id, aid)


@router.get('/animals/{aid}/friends')
async def friends(request: Request, aid: int):
    pool = request.app.state.pool
    await require_born(pool, aid)
    rows = await pool.fetch('''SELECT a.id, a.name, a.species, a.species_label, a.habitat,
        r.affinity, r.trust, GREATEST(r.last_interaction_at, recent.created_at) last_interaction_at
        FROM relationships r JOIN animals a ON a.id=CASE WHEN r.a_id=$1 THEN r.b_id ELSE r.a_id END
        LEFT JOIN LATERAL (SELECT e.created_at FROM interaction_events e
          WHERE e.actor_type='animal' AND ((e.actor_id=$1 AND e.target_id=a.id) OR (e.target_id=$1 AND e.actor_id=a.id))
          ORDER BY e.id DESC LIMIT 1) recent ON true
        WHERE (r.a_id=$1 OR r.b_id=$1) AND a.birth_status='born'
        ORDER BY r.affinity DESC, a.id LIMIT 10''', aid)
    memories = await pool.fetch('''SELECT m.id, m.happened_at, m.content, a.id other_id, a.name other_name
        FROM animal_memories m JOIN animals a ON a.birth_status='born'
          AND a.id=CASE WHEN (m.metadata->>'otherId') ~ '^[0-9]{1,18}$'
                       THEN (m.metadata->>'otherId')::bigint END
        WHERE m.animal_id=$1 ORDER BY m.happened_at DESC, m.id DESC LIMIT 5''', aid)
    return {'friends': [dict(row) for row in rows], 'memories': [dict(row) for row in memories]}
