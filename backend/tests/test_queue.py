"""Job queue: exclusive claiming, retries, stale-lock recovery, concurrent workers."""
import threading
from datetime import timedelta

from app.db import SessionLocal
from app.models import Document, Job
from app.worker import queue


def _doc(db):
    d = Document(filename="a.pdf", stored_path="x", file_type="pdf", sha256="s")
    db.add(d)
    queue.enqueue(db, d)
    db.commit()
    return d


def test_a_job_is_claimed_once():
    db = SessionLocal()
    _doc(db)
    first = queue.claim(db, "w1")
    assert first is not None and first.status == "running" and first.attempts == 1
    assert queue.claim(SessionLocal(), "w2") is None
    db.close()


def test_retry_until_max_attempts():
    db = SessionLocal()
    _doc(db)
    for attempt in range(1, 4):
        job = queue.claim(db, "w")
        retried = queue.fail(db, job, "boom", permanent=False, worker_id="w")
        assert retried == (attempt < 3)
    assert db.query(Job).one().status == "failed"
    db.close()


def test_permanent_failure_is_not_retried():
    db = SessionLocal()
    _doc(db)
    job = queue.claim(db, "w")
    assert queue.fail(db, job, "corrupted", permanent=True, worker_id="w") is False
    db.close()


def test_stale_running_job_is_requeued():
    db = SessionLocal()
    _doc(db)
    job = queue.claim(db, "w")
    job.locked_at = queue.now() - timedelta(hours=2)
    db.commit()
    assert queue.recover_stale(db) == 1
    assert db.get(Job, job.id).status == "queued"
    db.close()


def test_concurrent_workers_never_double_claim():
    db = SessionLocal()
    for _ in range(20):
        _doc(db)
    db.close()
    claimed: list[str] = []
    lock = threading.Lock()

    def worker(n):
        s = SessionLocal()
        while (job := queue.claim(s, f"w{n}")) is not None:
            with lock:
                claimed.append(job.id)
        s.close()

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(claimed) == 20 and len(set(claimed)) == 20


def test_recovered_job_cannot_be_finished_by_the_old_worker():
    db = SessionLocal()
    _doc(db)
    job = queue.claim(db, "old")
    assert queue.heartbeat(db, job.id, "old")
    job.locked_at = queue.now() - timedelta(hours=2)
    db.commit()
    queue.recover_stale(db)
    new = queue.claim(db, "new")
    assert new.id == job.id
    assert not queue.heartbeat(db, job.id, "old")
    assert queue.finish(db, job, "old") is False  # the stale worker cannot overwrite the new claim
    assert queue.finish(db, new, "new") is True
    db.close()
