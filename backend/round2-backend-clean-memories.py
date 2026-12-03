"""Idempotent legacy food-token cleanup. Dry run by default; explicit DB required.
Candidate: --database zoo_uxfix_test --apply
Production (only separately authorized): --database <actual-name> --apply
Never prints connection strings or memory contents. Structured metadata is untouched.
"""
import argparse
import asyncio
import json
import os
import re
import asyncpg

FOODS = {"meat": "肉", "fish": "鱼", "bone": "肉骨头", "carrot": "胡萝卜",
         "grass": "青草", "leaf": "树叶", "berry": "浆果", "banana": "香蕉",
         "bamboo": "竹子", "veg": "青菜", "watergrass": "水草", "nut": "坚果",
         "seed": "种子", "bug": "虫子", "apple": "苹果", "honey": "蜂蜜"}
PATTERN = re.compile(r"(?<![A-Za-z0-9_])(" + "|".join(FOODS) + r")(?![A-Za-z0-9_])", re.I)

def clean(text):
    return PATTERN.sub(lambda m: FOODS[m.group(0).lower()], text)

async def migrate(conn, apply=False):
    rows = await conn.fetch("SELECT id,content FROM animal_memories ORDER BY id FOR UPDATE")
    changed = 0
    for row in rows:
        content = clean(row['content'])
        if content != row['content']:
            changed += 1
            if apply:
                await conn.execute("UPDATE animal_memories SET content=$2 WHERE id=$1", row['id'], content)
    return {'scanned': len(rows), 'changed': changed, 'applied': apply}

async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9_]+', args.database):
        parser.error('database must be an explicit simple database name')
    dsn = os.environ['DATABASE_URL'].replace('postgresql+asyncpg://', 'postgresql://').rsplit('/', 1)[0] + '/' + args.database
    conn = await asyncpg.connect(dsn)
    try:
        assert await conn.fetchval('SELECT current_database()') == args.database
        async with conn.transaction():
            result = await migrate(conn, args.apply)
        print(json.dumps({'database': args.database, **result}))
    finally:
        await conn.close()

if __name__ == '__main__':
    asyncio.run(main())
