import asyncio
import random

from .domain.birth import mark_failure, run_pipeline
from app.infra.celery import celery_app


@celery_app.task(bind=True, name="app.tasks.birth_pipeline", max_retries=3)
def birth_pipeline(self, animal_id: int):
    try:
        return asyncio.run(run_pipeline(animal_id))
    except Exception as exc:
        exhausted = self.request.retries >= self.max_retries
        if not asyncio.run(mark_failure(animal_id, exc, exhausted)):
            return "deleted"
        if exhausted:
            raise
        delay = min(300, 2 ** (self.request.retries + 1)) + random.uniform(0, 1)
        raise self.retry(exc=exc, countdown=delay)
