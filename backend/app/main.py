from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .api.documents import jobs_router, router as documents_router
from .api.invoices import router as invoices_router, search_router
from .config import get_settings
from .db import get_db, init_engine
from .models import Document, Invoice, ValidationIssue
from .security import SecurityHeaders, require_api_key
from .worker import queue
from .worker.runner import WorkerPool

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("docintel")


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    init_engine()
    pool = None
    if s.embedded_worker:
        pool = WorkerPool(s.worker_threads).start()
        log.info("embedded worker pool started (%d threads)", s.worker_threads)
    log.info("extractor: %s", "gemini + rules" if s.use_llm else "rules only (set GEMINI_API_KEY to enable the LLM)")
    yield
    if pool:
        pool.stop()


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="Document Intelligence API", version="1.0.0", lifespan=lifespan,
                  description="Upload invoices (PDF, images, spreadsheets), extract structured data, validate and search it.")
    app.add_middleware(SecurityHeaders)
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origin_list, allow_methods=["GET", "POST", "PATCH", "DELETE"],
                       allow_headers=["Content-Type", "X-API-Key"], allow_credentials=False)

    guarded = [Depends(require_api_key)]
    for r in (documents_router, jobs_router, invoices_router, search_router):
        app.include_router(r, dependencies=guarded)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):  # never leak stack traces to clients
        log.exception("unhandled error on %s", request.url.path)
        return JSONResponse({"detail": "Internal server error"}, status_code=500)

    @app.get("/api/health", tags=["meta"])
    def health():
        return {"status": "ok", "extractor": "llm+rules" if get_settings().use_llm else "rules"}

    @app.get("/api/stats", tags=["meta"], dependencies=guarded)
    def stats(db: Session = Depends(get_db)):
        docs = dict(db.execute(select(Document.status, func.count()).group_by(Document.status)).all())
        invs = dict(db.execute(select(Invoice.status, func.count()).group_by(Invoice.status)).all())
        issues = dict(db.execute(select(ValidationIssue.code, func.count()).where(ValidationIssue.severity != "info")
                                 .group_by(ValidationIssue.code)).all())
        avg_ms = db.scalar(select(func.avg(Document.processing_ms)).where(Document.processing_ms.is_not(None)))
        return {"documents": docs, "invoices": invs, "issues": issues, "jobs": queue.queue_depth(db),
                "avg_processing_ms": round(avg_ms or 0)}

    return app


app = create_app()
