"""Worker loop. Runs as threads inside the API (EMBEDDED_WORKER=true) or as separate processes
(`python -m app.worker`), which is how it scales out: add worker processes or containers."""
from __future__ import annotations

import logging
import os
import socket
import threading
import time

from ..config import get_settings
from ..db import SessionLocal
from ..models import Document, ProcessingEvent
from ..processing.types import ProcessingError
from . import queue
from .pipeline import process_document

log = logging.getLogger(__name__)


def run_one(worker_id: str) -> bool:
    """Claim and process one job. Returns False when the queue was empty."""
    db = SessionLocal()
    job = None
    try:
        job = queue.claim(db, worker_id)
        if job is None:
            return False
        stop = threading.Event()
        beat = threading.Thread(target=_heartbeat, args=(job.id, worker_id, stop), daemon=True)
        beat.start()
        try:
            process_document(db, job.document_id)
            queue.finish(db, job, worker_id)
        except Exception as exc:
            db.rollback()
            permanent = isinstance(exc, ProcessingError)
            if not permanent:
                log.exception("job %s failed", job.id)
            retried = queue.fail(db, job, str(exc), permanent, worker_id)
            doc = db.get(Document, job.document_id)
            if doc is not None:
                doc.status = "queued" if retried else "failed"
                doc.error = str(exc)[:2000]
                db.add(ProcessingEvent(document_id=doc.id, stage="job", status="error",
                                       message=f"{'Retrying' if retried else 'Failed'} (attempt {job.attempts}/{job.max_attempts}): {exc}"[:1000]))
                db.commit()
        return True
    finally:
        if job is not None:
            stop.set()
        db.close()


def _heartbeat(job_id: str, worker_id: str, stop: threading.Event, every_s: float = 60.0) -> None:
    """Keep a long job's lock fresh so stale-job recovery never hands it to a second worker."""
    while not stop.wait(every_s):
        db = SessionLocal()
        try:
            if not queue.heartbeat(db, job_id, worker_id):
                return
        except Exception:
            log.warning("heartbeat failed for job %s", job_id, exc_info=True)
        finally:
            db.close()


class WorkerPool:
    def __init__(self, threads: int):
        self.threads = threads
        self.stop_event = threading.Event()
        self._threads: list[threading.Thread] = []

    def _loop(self, n: int):
        wid = f"{socket.gethostname()}:{os.getpid()}:{n}"
        interval = get_settings().worker_poll_interval_s
        last_recover = 0.0
        while not self.stop_event.is_set():
            try:
                if time.time() - last_recover > 60:
                    db = SessionLocal()
                    try:
                        queue.recover_stale(db)
                    finally:
                        db.close()
                    last_recover = time.time()
                if not run_one(wid):
                    self.stop_event.wait(interval)
            except Exception:  # keep the worker alive on unexpected errors (e.g. DB restart)
                log.exception("worker loop error")
                self.stop_event.wait(5)

    def start(self):
        for n in range(self.threads):
            t = threading.Thread(target=self._loop, args=(n,), name=f"worker-{n}", daemon=True)
            t.start()
            self._threads.append(t)
        return self

    def stop(self, timeout: float = 5):
        self.stop_event.set()
        for t in self._threads:
            t.join(timeout)


def drain(max_jobs: int = 10_000) -> int:
    """Process queued jobs synchronously until the queue is empty (used by tests and the evaluator)."""
    n = 0
    while n < max_jobs and run_one("drain"):
        n += 1
    return n
