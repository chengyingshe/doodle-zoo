"""Ephemeral online visitor locations; never stored in public snapshots."""
import hashlib
import json


def presence_key(visitor_key):
    return 'visitor:online:' + hashlib.sha256(visitor_key.encode()).hexdigest()


async def heartbeat(redis, visitor_key):
    await redis.set(presence_key(visitor_key), '1', ex=90)


async def remember_location(redis, visitor_key, animal_id, own, nickname):
    from app.world.geometry import world_map
    tile = own.get('tile')
    if not tile:
        return
    x, y = map(int, tile)
    sectors = world_map()['layers']['sector']
    if not (0 <= y < len(sectors) and 0 <= x < len(sectors[y])):
        return
    await heartbeat(redis, visitor_key)
    await redis.hset('visitor:last-location:' + str(animal_id), visitor_key,
                     json.dumps({'sector': sectors[y][x], 'nickname': nickname[:40]}, ensure_ascii=False))


async def approach_goal(pool, redis, animal_id, animal, own, rng):
    if own.get('intent') not in {'walk', 'rest', 'social', 'play', 'sunbathe', 'groom'} or rng.random() >= .1:
        return None
    from app.world.geometry import tiles_of_address, is_walkable
    locations = await redis.hgetall('visitor:last-location:' + str(animal_id))
    if not locations:
        return None
    rows = await pool.fetch('SELECT visitor_key FROM visitor_affinity WHERE animal_id=$1 AND points>=70', animal_id)
    for row in rows:
        key = row['visitor_key']
        if key not in locations or not await redis.exists(presence_key(key)):
            continue
        location = json.loads(locations[key])
        tiles = [tile for suffix in ('social', 'activity', 'path')
                 for tile in tiles_of_address(location['sector'] + ':' + suffix)
                 if is_walkable(*tile, animal)]
        if tiles:
            return [rng.choice(tiles)]
    return None
