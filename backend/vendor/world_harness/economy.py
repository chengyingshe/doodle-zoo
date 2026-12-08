"""Optional production and trading contracts; no exchange implementation."""
from typing import Protocol


class EconomyPlugin(Protocol):
    def target_recipe(self, agent): ...
    async def try_start(self, agent, ctx): ...
    async def complete(self, agent, ctx): ...
    async def release(self, agent, ctx) -> None: ...
    async def quote(self, request, ctx): ...
    async def trade(self, quote, ctx): ...
    async def ledger(self, entry, ctx) -> None: ...


class NullEconomy:
    def target_recipe(self, agent):
        return None

    async def try_start(self, agent, ctx):
        return None

    async def complete(self, agent, ctx):
        return []

    async def release(self, agent, ctx) -> None:
        pass

    async def quote(self, request, ctx):
        return None

    async def trade(self, quote, ctx):
        return None

    async def ledger(self, entry, ctx) -> None:
        pass
