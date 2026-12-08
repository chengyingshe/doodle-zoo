"""Agent memory storage and retention policy."""
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol


@dataclass(frozen=True)
class MemoryEntry:
    day: date
    content: str
    weight: float
    metadata: dict = field(default_factory=dict)


class MemoryStore(Protocol):
    async def append(self, agent_id: int, entry: MemoryEntry) -> None: ...
    async def recall(self, agent_id: int, query) -> list[MemoryEntry]: ...
    async def summarize_day(self, agent_id: int, day: date): ...


class InMemoryStore:
    def __init__(self, retention: int):
        if retention <= 0:
            raise ValueError('retention must be positive')
        self.retention, self._entries = retention, {}

    async def append(self, agent_id, entry):
        entries = self._entries.setdefault(agent_id, [])
        entries.append(entry)
        del entries[:-self.retention]

    async def recall(self, agent_id, query):
        return [entry for entry in self._entries.get(agent_id, ()) if query(entry)]

    async def summarize_day(self, agent_id, day):
        return await self.recall(agent_id, lambda entry: entry.day == day)
