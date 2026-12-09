"""FastAPI application composition and service lifecycle."""
import asyncio
from contextlib import asynccontextmanager
from functools import partial

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from world_harness.host import start_decisions

from .api import admin, analytics, animals, auth, garden, interactions, legacy, npc, workshop, world
from .config import validate_environment
from .domain.accounts import AuthError, seed_admin
from .domain.lifecycle import delete_animal
from .domain.settlement import run_daily_regression
from .infra.cache import create_cache
from .infra.db import create_pool
from .infra.migrate import migrate
from .world.animal_harness import AnimalHarness
from .world.runtime import start_scheduler


@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_environment()
    await asyncio.to_thread(migrate)
    app.state.pool = await create_pool(max_size=8)
    app.state.redis = create_cache()
    await seed_admin(app.state.pool)
    app.state.delete_animal = lambda aid: delete_animal(app, aid)
    app.state.harness = AnimalHarness(app.state.pool, app.state.redis)
    app.state.legacy_review_handler = animals.legacy_review
    app.state.legacy_admit_handler = partial(animals.legacy_admit, app)
    app.state.legacy_frames_handler = partial(animals.legacy_frames, app)
    await app.state.harness.restore()
    # Cognition is non-critical startup work: health and ticks become available
    # before the first daily plan/reflection completes.
    cognition_task = asyncio.create_task(app.state.harness.run_daily_cognition())
    task = start_decisions(app.state.harness.loop)
    scheduler = start_scheduler(app, partial(run_daily_regression, app))
    app.state.scheduler = scheduler
    try: yield
    finally:
        scheduler.shutdown(wait=False)
        app.state.harness.stop.set(); task.cancel(); cognition_task.cancel()
        await asyncio.gather(task, cognition_task, return_exceptions=True)
        await app.state.redis.aclose(); await app.state.pool.close()


async def health():
    return {"status": "ok"}


def create_app() -> FastAPI:
    application = FastAPI(title="Doodle Zoo API", version="2.0.0", lifespan=lifespan)
    # Traefik routes /api directly here, bypassing the frontend nginx gzip rules.
    application.add_middleware(GZipMiddleware, minimum_size=512, compresslevel=6)
    application.add_exception_handler(AuthError, auth.auth_error_handler)
    application.add_middleware(CORSMiddleware, allow_origins=["https://zoo.maxime-she.site"],
                               allow_methods=["GET", "POST", "PUT", "DELETE"], allow_headers=["*"])
    # Auth precedes admin: both historically register some of the same paths.
    for module in (auth, garden, workshop, interactions, npc):
        application.include_router(module.router)
    application.add_api_route("/health", health)
    for module in (analytics, animals, admin, world, legacy):
        application.include_router(module.router)
    return application


app = create_app()
