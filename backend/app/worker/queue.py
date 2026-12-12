"""Job queue stored in the database.

Claiming is a conditional UPDATE (status='queued' -> 'running') checked by row count, so any number
of worker threads or processes can poll the same table safely on PostgreSQL or SQLite. Jobs whose
worker died are re-queued after job_lock_timeout_s. This avoids running Redis for a workload whose
jobs take seconds to minutes; a Redis/BullMQ or Celery backend could implement the same four functions.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Document, Job, ProcessingEvent


def now() -> datetime:
    return datetime.now(timezone.utc)


def enqueue(db: Session, document: Document, reason: str = "uploaded") -> Job:
    job = Job(document=document, max_attempts=get_settings().job_max_attempts)
    document.status = "queued"
    document.error = None
    db.add(job)
    db.add(ProcessingEvent(document=document, stage="queue", status="ok", message=f"Job queued ({reason})"))
    return job


def claim(db: Session, worker_id: str) -> Job | None:
    for _ in range(5):
        cand = db.scalars(select(Job.id).where(Job.status == "queued").order_by(Job.created_at).limit(1)).first()
        if cand is None:
            return None
        res = db.execute(
            update(Job).where(Job.id == cand, Job.status == "queued")
            .values(status="running", worker_id=worker_id, locked_at=now(), attempts=Job.attempts + 1)
        )
        db.commit()
        if res.rowcount == 1:
            return db.get(Job, cand)
    return None


def _owned(job: Job, worker_id: str):
    return update(Job).where(Job.id == job.id, Job.worker_id == worker_id, Job.status == "running")


def heartbeat(db: Session, job_id: str, worker_id: str) -> bool:
    """Refresh the lock of a running job. Returns False when this worker no longer owns it."""
    res = db.execute(update(Job).where(Job.id == job_id, Job.worker_id == worker_id, Job.status == "running")
                     .values(locked_at=now()))
    db.commit()
    return res.rowcount == 1


def finish(db: Session, job: Job, worker_id: str) -> bool:
    """Mark the job done, only if this worker still owns it (it may have been recovered as stale)."""
    res = db.execute(_owned(job, worker_id).values(status="done", finished_at=now(), error=None))
    db.commit()
    return res.rowcount == 1


def fail(db: Session, job: Job, error: str, permanent: bool, worker_id: str) -> bool:
    """Record a failure. Returns True when the job was re-queued for another attempt."""
    retry = not permanent and job.attempts < job.max_attempts
    values = {"error": error[:2000]}
    values.update({"status": "queued", "worker_id": None, "locked_at": None} if retry else
                  {"status": "failed", "finished_at": now()})
    db.execute(_owned(job, worker_id).values(**values))
    db.commit()
    db.refresh(job)
    return retry


def recover_stale(db: Session) -> int:
    cutoff = now() - timedelta(seconds=get_settings().job_lock_timeout_s)
    res = db.execute(
        update(Job).where(Job.status == "running", Job.locked_at < cutoff)
        .values(status="queued", worker_id=None, locked_at=None)
    )
    db.commit()
    return res.rowcount or 0


def queue_depth(db: Session) -> dict:
    from sqlalchemy import func

    rows = db.execute(select(Job.status, func.count()).group_by(Job.status)).all()
    return {s: c for s, c in rows}
