"""Background job queue backed by the database.

Jobs survive restarts: on startup, jobs that were running are re-queued (up to
MAX_ATTEMPTS) so interrupted work is recovered instead of silently lost.
"""

import logging
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .config import settings
from .db import SessionLocal
from .models import Job, utcnow

log = logging.getLogger("agnoguard.jobs")

MAX_ATTEMPTS = 3

Handler = Callable[[Session, Job], None]
HANDLERS: dict[str, Handler] = {}


class JobCancelled(Exception):
    """Raised by a handler when it notices a cancellation request."""


def handler(job_type: str) -> Callable[[Handler], Handler]:
    def register(fn: Handler) -> Handler:
        HANDLERS[job_type] = fn
        return fn

    return register


def enqueue(db: Session, job_type: str, owner_id: str, product_id: str | None = None, payload: dict[str, Any] | None = None) -> Job:
    job = Job(type=job_type, owner_id=owner_id, product_id=product_id, payload=payload or {})
    db.add(job)
    db.commit()
    return job


def check_cancel(db: Session, job: Job) -> None:
    db.refresh(job, ["cancel_requested"])
    if job.cancel_requested:
        raise JobCancelled()


class JobRunner:
    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._pool: ThreadPoolExecutor | None = None
        self._slots = threading.Semaphore(settings.worker_threads)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._recover()
        self._stop.clear()
        self._pool = ThreadPoolExecutor(max_workers=settings.worker_threads, thread_name_prefix="agnoguard-job")
        self._thread = threading.Thread(target=self._loop, name="agnoguard-queue", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        if self._pool:
            self._pool.shutdown(wait=False, cancel_futures=True)

    def alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def _recover(self) -> None:
        with SessionLocal() as db:
            for job in db.scalars(select(Job).where(Job.status == "running")):
                if job.attempts < MAX_ATTEMPTS:
                    job.status = "queued"
                else:
                    job.status = "failed"
                    job.error = "Interrupted too many times."
                    job.finished_at = utcnow()
            db.commit()

    def _loop(self) -> None:
        while not self._stop.is_set():
            if not self._slots.acquire(timeout=1.0):
                continue
            job_id = self._claim()
            if job_id is None:
                self._slots.release()
                self._stop.wait(0.5)
                continue
            assert self._pool is not None
            self._pool.submit(self._run, job_id)

    def _claim(self) -> str | None:
        with SessionLocal() as db:
            job_id = db.scalars(select(Job.id).where(Job.status == "queued").order_by(Job.created_at).limit(1)).first()
            if job_id is None:
                return None
            claimed = db.execute(
                update(Job)
                .where(Job.id == job_id, Job.status == "queued")
                .values(status="running", started_at=utcnow(), attempts=Job.attempts + 1)
            )
            db.commit()
            return job_id if claimed.rowcount == 1 else None

    def _finish(self, job_id: str, status: str, error: str | None = None) -> None:
        with SessionLocal() as db:
            db.execute(update(Job).where(Job.id == job_id).values(status=status, error=error, finished_at=utcnow()))
            db.commit()

    def _run(self, job_id: str) -> None:
        try:
            with SessionLocal() as db:
                job = db.get(Job, job_id)
                if job is None:
                    return
                fn = HANDLERS.get(job.type)
                if fn is None:
                    self._finish(job_id, "failed", f"No handler for job type {job.type}")
                    return
                fn(db, job)
            self._finish(job_id, "succeeded")
        except JobCancelled:
            self._finish(job_id, "cancelled")
        except Exception as exc:  # handlers report user-facing errors themselves
            log.exception("Job %s failed", job_id)
            self._finish(job_id, "failed", str(exc)[:1000])
        finally:
            self._slots.release()


runner = JobRunner()
