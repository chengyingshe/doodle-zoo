"""PostgreSQL connection pool and JSON codecs."""
import json
import os

import asyncpg


def dsn() -> str:
    return os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://", 1)


async def init_conn(conn):
    await conn.set_type_codec("json", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


async def create_pool(*, max_size: int):
    return await asyncpg.create_pool(dsn(), min_size=1, max_size=max_size, init=init_conn)


async def replay_sql_migrations(pool):
    migrations = os.path.join(os.path.dirname(__file__), "..", "..", "migrations")
    if os.path.isdir(migrations):
        async with pool.acquire() as conn:
            for name in sorted(os.listdir(migrations)):
                if name.endswith(".sql"):
                    sql = open(os.path.join(migrations, name)).read()
                    if name == "001_initial.sql":
                        sql = sql.replace("ON CONFLICT (id) DO UPDATE SET next_id = 1, next_custom_id = 1;", "ON CONFLICT (id) DO NOTHING;")
                    await conn.execute(sql)
