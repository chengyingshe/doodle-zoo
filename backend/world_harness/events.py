"""Event publication without host-specific reactions."""
import json
from typing import Any


class EventBus:
    def __init__(self, redis, channel: str):
        self.redis, self.channel = redis, channel

    async def publish(self, event: dict[str, Any]):
        await self.redis.publish(self.channel, json.dumps(event, ensure_ascii=False, default=str))
