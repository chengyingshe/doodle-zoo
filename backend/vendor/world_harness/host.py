"""Example assembly: decision coroutine and independent movement cadence."""
import asyncio


def start_decisions(loop):
    return asyncio.create_task(loop())


def schedule_movement(scheduler, advance, *, seconds, job_id):
    return scheduler.add_job(advance, 'interval', seconds=seconds, id=job_id,
                             max_instances=1, coalesce=True)
