"""FastAPI host template with independent decision and movement clocks."""
from __future__ import annotations
import asyncio, json
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

@dataclass
class HostConfig:
    decision_seconds: float = 180.0
    movement_seconds: float = 20.0
    integrations: dict[str, Any] = field(default_factory=lambda: {'app_shell': None, 'credits_redeem': None, 'visit_stats': None, 'tag_deploy': None})

def create_app(harness, *, config: HostConfig | None = None, cognition=None, snapshot_store=None):
    try:
        from fastapi import FastAPI
        from fastapi.responses import StreamingResponse
    except ImportError as exc: raise RuntimeError('install world-harness[host] or fastapi') from exc
    cfg = config or HostConfig(); subscribers: list[asyncio.Queue] = []
    if snapshot_store is not None:
        harness._snapshot_store = snapshot_store
    app_snapshot_store = snapshot_store or getattr(harness, '_snapshot_store', None)
    async def publish(event):
        for subscriber in tuple(subscribers): await subscriber.put(event)
    async def decision_loop():
        while True:
            await harness.tick(); await publish({'type':'tick','snapshot': await harness.get_snapshot()})
            await asyncio.sleep(cfg.decision_seconds)
    async def movement_loop():
        while True:
            moved = await harness.advance_paths()
            if moved: await publish({'type':'movement','arrivals':moved,'snapshot':await harness.get_snapshot()})
            await asyncio.sleep(cfg.movement_seconds)
    @asynccontextmanager
    async def lifespan(app):
        app.state.tasks = [asyncio.create_task(decision_loop()), asyncio.create_task(movement_loop())]
        try: yield
        finally:
            for task in app.state.tasks: task.cancel()
            await asyncio.gather(*app.state.tasks, return_exceptions=True)
    app = FastAPI(title='World Harness Host', lifespan=lifespan)
    @app.get('/healthz')
    async def healthz(): return {'ok': True, 'cognition': cognition is not None}
    @app.get('/snapshot')
    async def snapshot(): return await harness.get_snapshot()
    @app.get('/events')
    async def events():
        q = asyncio.Queue(); subscribers.append(q)
        async def stream():
            try:
                while True: yield f"data: {json.dumps(await q.get(), ensure_ascii=False)}\n\n"
            finally:
                if q in subscribers: subscribers.remove(q)
        return StreamingResponse(stream(), media_type='text/event-stream')
    app.state.event_subscribers = subscribers; app.state.integrations = cfg.integrations
    app.state.snapshot_store = app_snapshot_store
    return app
