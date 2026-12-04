"""Rule-only growth. Pass the snapshot gameTime['day'], never wall-clock dates.

award_exp owns a transaction (a savepoint when called inside another transaction).
Publish its returned levelup event ONLY after the outermost transaction commits.
"""
from datetime import date, timedelta
from math import isqrt

MAX_EXP = 18050
RULES = {'forage': (3, 15), 'social': (2, 10), 'fed': (4, 12),
         'pet': (1, 5), 'soothe': (1, 5), 'event': (5, 10),
         'signature': (1, 3), 'schedule': (6, 6)}


def as_day(value):
    return value if isinstance(value, date) else date.fromisoformat(value)


def growth_fields(exp):
    exp = max(0, min(MAX_EXP, int(exp)))
    level = min(20, isqrt(exp // 50) + 1)
    return {'exp': exp, 'level': level,
            'expToNext': max(0, 50 * level * level - exp) if level < 20 else 0,
            'growthTitle': ('小不点' if level < 5 else '园中常客' if level < 10 else
                            '老居民' if level < 15 else '园中明星' if level < 20 else '传奇居民')}


async def award_exp(conn, animal_id: int, source: str, game_day) -> dict:
    """Award one successful activity; pet+soothe share the same daily bucket.

    Returns growth fields, awarded, and optional levelup SSE payload. Caller must
    call only on completed actions (not every acting tick / duplicate event).
    """
    workshop = {'gather': 1, 'craft2': 2, 'craft3': 4}
    # v1.12's independent buckets sum to 61 (soothe shares pet).
    daily_cap = sum(cap for name, (_, cap) in RULES.items() if name != 'soothe')
    production_cap = int(daily_cap * .4)
    amount, cap = (workshop[source], production_cap) if source in workshop else RULES[source]
    day = as_day(game_day)
    bucket = 'production' if source in workshop else 'pet' if source == 'soothe' else source
    async with conn.transaction():
        row = await conn.fetchrow('SELECT exp,level FROM animals WHERE id=$1 FOR UPDATE', animal_id)
        if row is None:
            raise ValueError('animal not found')
        totals = await conn.fetchrow('''SELECT COALESCE(SUM(amount) FILTER (WHERE source=$3),0) AS used,
            COALESCE(SUM(amount),0) AS total_used FROM exp_daily WHERE animal_id=$1 AND game_date=$2''', animal_id, day, bucket)
        used, total_used = totals['used'], totals['total_used']
        gain = max(0, min(amount, cap-used, daily_cap-total_used, MAX_EXP-row['exp']))
        result = {**growth_fields(row['exp'] + gain), 'awarded': gain, 'levelup': None}
        if not gain:
            return result
        await conn.execute('''INSERT INTO exp_daily(animal_id,game_date,source,amount) VALUES($1,$2,$3,$4)
          ON CONFLICT(animal_id,game_date,source) DO UPDATE SET amount=exp_daily.amount+EXCLUDED.amount''', animal_id, day, bucket, gain)
        await conn.execute('UPDATE animals SET exp=$2,level=$3 WHERE id=$1', animal_id, result['exp'], result['level'])
        await conn.execute('INSERT INTO exp_events(animal_id,game_date,source,amount) VALUES($1,$2,$3,$4)', animal_id, day, source, gain)
        if result['level'] > row['level']:
            await conn.execute('''INSERT INTO animal_memories(animal_id,importance,content)
              VALUES($1,4,$2)''', animal_id, f"升到 {result['level']} 级啦")
            result['levelup'] = {'type': 'animal_levelup', 'animalId': animal_id, 'level': result['level']}
        return result


async def growth_history(conn, animal_id: int, game_day) -> list:
    day = as_day(game_day)
    rows = await conn.fetch('''SELECT game_date,SUM(amount)::int AS amount FROM exp_events
      WHERE animal_id=$1 AND game_date BETWEEN $2 AND $3 GROUP BY game_date''', animal_id, day-timedelta(days=6), day)
    totals = {r['game_date']: r['amount'] for r in rows}
    return [{'gameDate': (d := day-timedelta(days=i)).isoformat(), 'exp': totals.get(d, 0)} for i in range(6, -1, -1)]


async def prune_exp_events(conn) -> None:
    """Call once per game-day housekeeping. Never prune exp_daily with audit rows."""
    await conn.execute('''DELETE FROM exp_events WHERE id IN (
      SELECT id FROM (SELECT id,row_number() OVER (PARTITION BY animal_id ORDER BY id DESC) AS n
      FROM exp_events) ranked WHERE n>200)''')
