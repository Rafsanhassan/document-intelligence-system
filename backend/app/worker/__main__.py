"""Standalone worker process: python -m app.worker"""
import logging
import signal

from ..config import get_settings
from ..db import init_engine
from .runner import WorkerPool

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
init_engine()
pool = WorkerPool(get_settings().worker_threads).start()
logging.info("worker started with %d threads", pool.threads)
signal.signal(signal.SIGTERM, lambda *_: pool.stop_event.set())
try:
    pool.stop_event.wait()
except KeyboardInterrupt:
    pass
pool.stop()
