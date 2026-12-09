"""Bounded reflection requests and normalized changes for a host to apply."""
from dataclasses import dataclass
import math

from .gateway import LlmUnavailable
from .planner import context_messages


@dataclass(frozen=True)
class Reflection:
    thought: str
    target_id: int | None
    impression: str
    affinity_delta: float
    mood_delta: float


def _delta(value, bound):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError('invalid weight')
    return max(-bound, min(bound, number))


class Reflector:
    """The caller serializes and persists its real-day attempt before releasing its lock."""

    def __init__(self, gateway, *, prompt, max_per_day=1, memory_limit=20, relationship_limit=6):
        if max_per_day not in (0, 1):
            raise ValueError('cannot exceed one reflection per agent per real day')
        self.gateway, self.prompt = gateway, prompt
        self.max_per_day = max_per_day
        self.memory_limit, self.relationship_limit = memory_limit, relationship_limit

    async def reflect(self, animal, memories, relationships, *, thought, attempts_today):
        if attempts_today >= self.max_per_day:
            raise LlmUnavailable('budget')
        rels = list(relationships)[:self.relationship_limit]
        result, usage = await self.gateway.json(context_messages(self.prompt, {
            'animal': dict(animal) if animal else {},
            'memories': [dict(row) for row in list(memories)[:self.memory_limit]],
            'relationships': [dict(row) for row in rels],
        }))
        try:
            candidate = result.get('target_id')
            candidate = int(candidate) if candidate else None
            target = candidate if candidate in {row['other_id'] for row in rels} else None
            value = Reflection(
                str(result.get('thought') or thought)[:300], target, str(result.get('impression') or '')[:300],
                _delta(result.get('affinity_delta', 0), .03) if target else 0.,
                _delta(result.get('mood_delta', 0), 2.),
            )
        except (ValueError, TypeError, OverflowError):
            raise LlmUnavailable('invalid-reflection') from None
        return value, usage
