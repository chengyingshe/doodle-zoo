"""Host contract and a serialized, in-process tick inbox."""
from collections import deque
from copy import deepcopy
from typing import Protocol

from ..events import validate_event
from ..tick import TickContext, TickEngine


class HostAdapter(Protocol):
    async def get_snapshot(self): ...
    async def list_agents(self): ...
    async def agent_state(self, id: str): ...
    async def enqueue_command(self, cmd: dict): ...
    async def run_ticks(self, n: int): ...
    async def trajectory(self): ...
    async def perf_stats(self): ...


class CommandInbox:
    """Use this from the host's tick loop (and its optional run_ticks method).

    All callers must share this inbox in one event loop. `prepare` loads an
    isolated TickContext; `apply` stages changes on that context; `commit`
    persists the tick including its events. No commands are removed until
    commit returns. The host owns durable storage, rollback and recovery.
    """
    def __init__(self, engine: TickEngine, rng, *, interval=1, initial_tick=0):
        self.engine, self.rng, self.interval = engine, rng, interval
        self._tick = initial_tick
        self._sequence = 0
        self._queue = deque()

    @property
    def tick(self):
        return self._tick

    async def enqueue_command(self, cmd):
        validate_event(cmd)
        receipt = None

        async def enqueue():
            nonlocal receipt
            self._sequence += 1
            self._queue.append((self._sequence, deepcopy(cmd)))
            receipt = {'accepted': True, 'tick': self._tick + 1, 'sequence': self._sequence}

        await self.engine.run(self.interval, enqueue)
        return receipt

    async def run_tick(self, prepare, apply, commit):
        """Apply queued commands in order on the next serialized tick boundary."""
        completed = None

        async def run():
            nonlocal completed
            pending = tuple(self._queue)
            number = self._tick + 1
            ctx = await prepare(number)

            async def consume(context: TickContext):
                for sequence, cmd in pending:
                    stream = self.rng.stream('mcp', (number, sequence))
                    await apply(context, deepcopy(cmd), stream)
                    context.events.append({'type': 'command.applied', 'tick': number,
                                           'source': 'mcp', 'sequence': sequence,
                                           'command': cmd['type']})

            await self.engine.pipeline(ctx, (consume, commit))
            for _ in pending:
                self._queue.popleft()
            self._tick = completed = number

        await self.engine.run(self.interval, run)
        return completed
