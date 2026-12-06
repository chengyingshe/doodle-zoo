"""Post-commit presentation bridge for persisted progression."""
from app.domain.growth import award_exp, growth_fields
from app.affinity import award_affinity, visitor_key, read_affinity
from app.visitor_presence import remember_location


async def interaction(conn, user, device_id, animal_id, action, day):
    key = visitor_key(user, device_id)
    affinity = await award_affinity(conn, key, animal_id, action, day)
    source = {'feed_main': 'fed', 'pet': 'pet', 'soothe': 'soothe'}.get(action)
    growth = await award_exp(conn, animal_id, source, day) if source else None
    return {'affinity': affinity, 'growth': growth}


async def announce(harness, animal_id, growth, own=None):
    if not growth:
        return
    # Publish to the harness exp cache before the Redis patch so a tick save
    # interleaved at any point converges on the awarded exp.
    exp_cache = getattr(harness, '_exp', None)
    # Concurrent awards serialize on the DB row lock, but their post-commit
    # announces can still invert: a stale announce must never regress the
    # cache (or the snapshot patch below) below the newer award.
    effective_exp = int(growth['exp'])
    if exp_cache is not None:
        effective_exp = max(exp_cache.get(int(animal_id), 0), effective_exp)
        exp_cache[int(animal_id)] = effective_exp
    stale = effective_exp != int(growth['exp'])
    fields = growth_fields(effective_exp)
    if own is not None:
        own.update(fields)
        if growth.get('levelup') and not stale:
            own.update(actionAnim='sparkle', levelupBubble=f"✨ 升到 Lv.{growth['level']} 啦")
    # Update only this mirror atomically; never overwrite another tick's state.
    await harness.redis.eval('''local raw=redis.call('GET','world:snapshot'); if not raw then return 0 end
        local snap=cjson.decode(raw); local own=snap[ARGV[1]]; if not own then return 0 end
        local fields=cjson.decode(ARGV[2]); for k,v in pairs(fields) do own[k]=v end
        redis.call('SET','world:snapshot',cjson.encode(snap)); return 1''', 0, str(animal_id), __import__('json').dumps(fields))
    if growth.get('levelup') and not stale:
        await harness.publish(growth['levelup'])


async def award(harness, animal_id, source, day, own=None):
    async with harness.pool.acquire() as conn:
        result = await award_exp(conn, animal_id, source, day)
    await announce(harness, animal_id, result, own)
    return result


async def note_visitor(harness, user, device_id, aid, nickname):
    if not user and not device_id:
        return
    snap = await harness.get_snapshot()
    await remember_location(harness.redis, visitor_key(user, device_id), aid, snap.get(str(aid), {}), nickname)
