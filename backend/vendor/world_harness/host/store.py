"""Reference snapshot adapters; production clients are injected by hosts."""
from ..snapshot import MemorySnapshotStore

class InMemorySnapshotStore(MemorySnapshotStore):
    async def reconcile(self): return await self.get()

class RedisSnapshotAdapter:
    def __init__(self, redis, key='world:snapshot', tombstones='world:tombstones'):
        from ..snapshot import RedisSnapshotStore
        self.store=RedisSnapshotStore(redis,key,tombstones)
    async def get(self): return await self.store.get()
    async def save(self, snapshot): return await self.store.save(snapshot)
    async def reconcile(self): return await self.get()

class PostgresSnapshotAdapter:
    """DB-first adapter around async loader/writer callbacks."""
    def __init__(self, pool, load, write): self.pool,self.load,self.write=pool,load,write
    async def get(self): return await self.load(self.pool)
    async def save(self, snapshot):
        async with self.pool.acquire() as conn, conn.transaction(): await self.write(conn,snapshot)
    async def reconcile(self): return await self.get()
