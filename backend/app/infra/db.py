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
