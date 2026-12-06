"""Visitor affinity, independent of animal-animal relationship scores.

All mutation uses real SQL transactions and identity advisory locks. Dates come
from snapshot.gameTime. Daily caps apply AFTER the streak multiplier.
"""
from datetime import timedelta
from app.domain.growth import as_day

POINTS = {'feed_main': 3, 'feed_supplement': 1, 'pet': 1, 'soothe': 2, 'rate': 1, 'help_gather': 1}


def visitor_key(user=None, device_id=None):
    if user:
        return f"u:{user['id']}"
    if not device_id:
        raise ValueError('visitor identity required')
    return f'd:{device_id}'


def affinity_fields(row=None, game_day=None):
    row = dict(row or {})
    points = row.get('points', 0)
    last = row.get('last_interact_game_date')
    streak = row.get('streak_days', 0)
    if game_day is not None and last and as_day(game_day) > last + timedelta(days=1):
        streak = 0
    return {'points': points, 'label': ('初次见面' if points < 10 else '有点熟了' if points < 30
            else '好朋友' if points < 70 else '亲密伙伴' if points < 150 else '灵魂伴侣'),
            'streak': streak, 'lastInteractGameDate': last.isoformat() if last else None}


def next_streak(last, streak, day):
    if last == day:
        return streak
    return streak + 1 if last == day - timedelta(days=1) else 1


def affinity_gain(action, streak, used):
    base = POINTS[action]
    return max(0, min(6-used, base * 3 // 2 if streak >= 3 else base))


async def _lock(conn, key):
    await conn.execute('SELECT pg_advisory_xact_lock(hashtextextended($1, 1120))', key)


async def _identity(conn, key):
    if not key.startswith(('d:', 'u:')) or len(key) < 3:
        raise ValueError('invalid visitor key')
    await _lock(conn, key)
    # Device possession is not account authentication. In particular, logout
    # must immediately return to a separate guest identity, never an alias.
    return key


async def award_affinity(conn, key: str, animal_id: int, action: str, game_day) -> dict:
    """One accepted interaction. Unsupported/wrong-food actions must not call this.

    Stale events cannot rewind streak or reopen earlier daily caps. A capped
    interaction still counts as today's interaction for streak purposes.
    """
    if action not in POINTS:
        raise ValueError('unsupported affinity action')
    day = as_day(game_day)
    async with conn.transaction():
        key = await _identity(conn, key)
        await conn.execute('''INSERT INTO visitor_affinity(visitor_key,animal_id) VALUES($1,$2)
          ON CONFLICT DO NOTHING''', key, animal_id)
        row = await conn.fetchrow('SELECT * FROM visitor_affinity WHERE visitor_key=$1 AND animal_id=$2 FOR UPDATE', key, animal_id)
        last = row['last_interact_game_date']
        if last and day < last:
            return {**affinity_fields(row, day), 'awarded': 0}
        streak = next_streak(last, row['streak_days'], day)
        used = await conn.fetchval('SELECT amount FROM affinity_daily WHERE visitor_key=$1 AND animal_id=$2 AND game_date=$3', key, animal_id, day) or 0
        gain = affinity_gain(action, streak, used)
        await conn.execute('''INSERT INTO affinity_daily(visitor_key,animal_id,game_date,amount) VALUES($1,$2,$3,$4)
          ON CONFLICT(visitor_key,animal_id,game_date) DO UPDATE SET amount=affinity_daily.amount+EXCLUDED.amount''', key, animal_id, day, gain)
        row = await conn.fetchrow('''UPDATE visitor_affinity SET points=points+$3,
          last_interact_game_date=$4,streak_days=$5,updated_at=now()
          WHERE visitor_key=$1 AND animal_id=$2 RETURNING *''', key, animal_id, gain, day, streak)
        return {**affinity_fields(row, day), 'awarded': gain}


async def read_affinity(conn, key: str, animal_id: int, game_day) -> dict:
    async with conn.transaction():
        key = await _identity(conn, key)
        row = await conn.fetchrow('SELECT * FROM visitor_affinity WHERE visitor_key=$1 AND animal_id=$2', key, animal_id)
        return affinity_fields(row, game_day)


async def merge_device_affinity(conn, user_id: int, device_id: str) -> None:
    """MUST run inside the existing login/task merge transaction.

    Totals and same-day expenditure take max, never sum. Keep the latest date's
    streak (max on ties), never combine an old streak with a newer date.
    Guest rows are removed. Identity locks order concurrent interactions before
    or after migration; later unauthenticated requests start fresh guest state.
    Never redirect a device identity to an account: only authentication may do so.
    """
    if not conn.is_in_transaction():
        raise RuntimeError('affinity merge requires caller transaction')
    guest, account = f'd:{device_id}', f'u:{user_id}'
    await _lock(conn, guest)
    await _lock(conn, account)
    await conn.execute('''INSERT INTO visitor_affinity AS dst
      (visitor_key,animal_id,points,last_interact_game_date,streak_days)
      SELECT $2,animal_id,points,last_interact_game_date,streak_days FROM visitor_affinity WHERE visitor_key=$1
      ON CONFLICT(visitor_key,animal_id) DO UPDATE SET
      points=GREATEST(dst.points,EXCLUDED.points),
      streak_days=CASE
        WHEN dst.last_interact_game_date IS NULL THEN EXCLUDED.streak_days
        WHEN EXCLUDED.last_interact_game_date IS NULL THEN dst.streak_days
        WHEN EXCLUDED.last_interact_game_date>dst.last_interact_game_date THEN EXCLUDED.streak_days
        WHEN EXCLUDED.last_interact_game_date<dst.last_interact_game_date THEN dst.streak_days
        ELSE GREATEST(dst.streak_days,EXCLUDED.streak_days) END,
      last_interact_game_date=GREATEST(dst.last_interact_game_date,EXCLUDED.last_interact_game_date),updated_at=now()''', guest, account)
    await conn.execute('''INSERT INTO affinity_daily AS dst(visitor_key,animal_id,game_date,amount)
      SELECT $2,animal_id,game_date,amount FROM affinity_daily WHERE visitor_key=$1
      ON CONFLICT(visitor_key,animal_id,game_date) DO UPDATE SET amount=GREATEST(dst.amount,EXCLUDED.amount)''', guest, account)
    await conn.execute('DELETE FROM affinity_daily WHERE visitor_key=$1', guest)
    await conn.execute('DELETE FROM visitor_affinity WHERE visitor_key=$1', guest)
