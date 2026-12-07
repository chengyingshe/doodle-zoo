"""Redis connection factory shared by the web and worker lifecycles."""
import os

from redis.asyncio import from_url


def create_cache():
    return from_url(os.environ['REDIS_URL'], decode_responses=True)
