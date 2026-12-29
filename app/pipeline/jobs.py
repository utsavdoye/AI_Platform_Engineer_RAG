"""Runs sync jobs in the background, one at a time, and remembers the recent ones.

The list lives in this process's memory. That is enough for one API process; several processes
would need a shared place for it (see docs/DECISIONS.md).
"""

import asyncio

from app.connectors.gdrive import DriveClient
from app.pipeline.sync import SyncJob, run_sync
from app.rag import cache
from app.search.store import ChunkStore

_KEEP = 20  # how many finished jobs stay readable
_jobs: dict[str, SyncJob] = {}  # oldest first
_tasks: set[asyncio.Task] = set()  # asyncio only keeps a weak reference to a running task


class SyncAlreadyRunning(Exception):
    """Raised with the id of the job that is still running."""


def start(drive: DriveClient, store: ChunkStore, full: bool = False) -> tuple[SyncJob, asyncio.Task]:
    """Start a sync in the background and return at once.

    There is no `await` between the check and the registration, so two requests arriving together
    cannot both get past the check.
    """
    running = next((job for job in _jobs.values() if job.status == "running"), None)
    if running:
        raise SyncAlreadyRunning(running.id)
    job = SyncJob()
    _jobs[job.id] = job
    while len(_jobs) > _KEEP:
        del _jobs[next(iter(_jobs))]
    task = asyncio.create_task(_run(job, drive, store, full))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return job, task


async def _run(job: SyncJob, drive: DriveClient, store: ChunkStore, full: bool) -> None:
    try:
        await run_sync(job, drive, store, full)
    finally:
        await drive.aclose()
        # Only a run that skipped every file is sure to have left the index alone. A run that
        # failed half-way may have changed it without counting the change.
        if full or job.indexed or job.deleted or job.failed or job.status != "completed":
            cache.answers.clear()  # remembered answers may be out of date


def get(job_id: str) -> SyncJob | None:
    return _jobs.get(job_id)
