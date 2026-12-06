"""Serialized ticks; the host provides the body of the decision tick."""


class TickEngine:
    def __init__(self, redis, lock_key: str):
        self.redis, self.lock_key = redis, lock_key

    async def run(self, interval, tick_locked):
        lock = self.redis.lock(self.lock_key, timeout=max(20, interval * 2), blocking_timeout=20)
        async with lock:
            await tick_locked()
