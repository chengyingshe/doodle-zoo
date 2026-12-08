"""Template for serialized decision ticks and movement-only updates."""
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Any, Protocol, final

from .activity import ActivityDef, ActivityRegistry
from .decision import DecisionPolicy
from .economy import EconomyPlugin
from .grid import arrived_routes
from .tick import TickContext, TickEngine


class DomainPack(Protocol):
    def activities(self) -> list[ActivityDef]: ...


Phase = Callable[[TickContext], Awaitable[None]]


@dataclass(frozen=True)
class Settlement:
    """Storage and domain operations called in the base's commit order.

    Social processing may return rows already persisted within its own
    transaction. The event phase publishes those rows before the pending
    observations are persisted and published. Immediate events may have
    host-specific consumers; publish each separately in source order.
    """
    snapshot: Callable[[TickContext], dict]
    social: Callable[[TickContext, dict], Awaitable[Any]]
    finalize_snapshot: Callable[[dict], None]
    resources: Phase
    immediate_events: Callable[[], Any]
    publish_event: Callable[[Any], Awaitable[None]]
    checkpoint: Callable[[dict], Awaitable[None]]
    publish_rows: Callable[[Any], Awaitable[None]]
    persist_rows: Callable[[dict, list], Awaitable[Any]]
    after: Callable[[], None]
    retention: int

    def __post_init__(self):
        if self.retention <= 0:
            raise ValueError("event retention must be positive")


@dataclass(frozen=True)
class Movement:
    lock: Callable[[], AbstractAsyncContextManager]
    agents: Callable[[list[int]], Awaitable[dict]]
    advance: Callable[[dict], bool]
    begin: Callable[[], Any]
    arrive: Callable[[int, dict, dict, dict, Any], Awaitable[int]]
    finish: Callable[[dict, Any], Awaitable[None]]
    publish: Callable[[Any], Awaitable[None]]


_FIXED_OPERATIONS = ("tick", "_tick_locked", "_commit_tick", "advance_paths",
                     "reconcile_snapshot", "get_snapshot", "save_snapshot")


class NPCHarness:
    """Own the lock and phase order; adapt existing stores through callbacks.

    A host provides storage and rule phases; a subclass implements the
    activity, social, economy and persona hooks. Cognition providers are
    injected for hosts to run outside the decision loop.
    """

    def __init__(self, pack, store, rng, events, cognition=None, *,
                 tick_engine: TickEngine, interval: float, grid=None,
                 prepare: Phase, decide: Phase, settlement: Settlement,
                 reconcile: Callable[[dict], Awaitable[None]] | None = None,
                 movement: Movement | None = None,
                 before_save: Callable[[dict], None] | None = None):
        self.pack, self.cognition = pack, cognition
        self._snapshot_store, self._rng, self._event_bus = store, rng, events
        self._tick_engine, self.interval, self._grid = tick_engine, interval, grid
        self._settlement = settlement
        self._reconcile = reconcile
        self._tick_phases = (prepare, decide, self._commit_tick)
        self._movement = movement
        self._before_save = before_save
        self._activities = ActivityRegistry(self.activities())
        self._policy = DecisionPolicy()

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        for name, method in vars(NPCHarness).items():
            if name in _FIXED_OPERATIONS and getattr(cls, name) is not method:
                raise TypeError(f'{name} is a fixed NPCHarness operation')

    @final
    async def tick(self) -> None:
        await self._tick_engine.run(self.interval, self._tick_locked)

    @final
    async def _tick_locked(self) -> None:
        await self._tick_engine.pipeline(TickContext(rng=self._rng), self._tick_phases)

    @final
    async def _commit_tick(self, ctx: TickContext) -> None:
        ops = self._settlement
        snapshot = ops.snapshot(ctx)
        already_persisted = await ops.social(ctx, snapshot)
        ops.finalize_snapshot(snapshot)
        await self.save_snapshot(snapshot)
        await ops.resources(ctx)
        for event in ops.immediate_events():
            await ops.publish_event(event)
        await ops.checkpoint(snapshot)
        await ops.publish_rows(already_persisted)
        pending = ctx.events
        if len(pending) > ops.retention:
            pending = pending[-ops.retention:]
        await ops.publish_rows(await ops.persist_rows(ctx.clock, pending))
        ops.after()

    @final
    async def reconcile_snapshot(self, snapshot: dict) -> None:
        """Repair/version the snapshot using the authoritative storage adapter.

        Caller owns the world lock. The adapter owns the persisted version
        tokens and transactions; no second version is added by publication.
        """
        if self._reconcile is not None:
            await self._reconcile(snapshot)

    @final
    async def advance_paths(self) -> int:
        """Advance active routes, register arrivals, save, then publish."""
        movement = self._movement
        if movement is None:
            return 0
        async with movement.lock():
            snapshot = await self.get_snapshot()
            await self.reconcile_snapshot(snapshot)
            moving_ids = [int(key) for key, own in snapshot.items()
                          if str(key).isdigit() and own.get('path')]
            if not moving_ids:
                return 0
            agents = await movement.agents(moving_ids)
            settled, ctx = 0, movement.begin()
            for aid, own, agent in arrived_routes(snapshot, agents, moving_ids, movement.advance):
                settled += await movement.arrive(aid, own, agent, snapshot, ctx)
            await movement.finish(snapshot, ctx)
            await self.save_snapshot(snapshot)
            await movement.publish(ctx)
            return settled

    @final
    async def get_snapshot(self) -> dict:
        return await self._snapshot_store.get()

    @final
    async def save_snapshot(self, snapshot: dict) -> None:
        if self._before_save is not None:
            self._before_save(snapshot)
        await self._snapshot_store.save(snapshot)

    def activities(self) -> list[ActivityDef]:
        return self.pack.activities()

    def choose_activity(self, agent, plan, world) -> str:
        return self._policy.choose(agent, plan, world)

    def destination(self, agent, activity, world) -> list | None:
        definition = self._activities[activity]
        return definition.destination(agent, world) if definition.destination else None

    async def complete_activity(self, agent, activity, ctx) -> list:
        definition = self._activities[activity]
        return await definition.on_complete(agent, ctx) if definition.on_complete else []

    def needs_decay(self, agent, minutes: int) -> None:
        pass

    async def on_encounter(self, a, b, ctx) -> list:
        return []

    def economy(self) -> EconomyPlugin | None:
        return None

    def persona_factory(self, data: dict) -> dict:
        return dict(data)
