from __future__ import annotations

import hashlib
import re
import unicodedata
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, selectinload

from ..config import get_settings
from ..db import get_db
from ..models import Document, Invoice, Job
from ..processing.detect import MIME_TYPES, type_from_extension
from ..schemas import DocumentDetail, DocumentOut, DocumentStatus, PageOut, Page, UploadResult
from ..security import upload_rate_limit
from ..worker import queue

router = APIRouter(prefix="/api/documents", tags=["documents"])
CHUNK = 1024 * 1024


def safe_filename(name: str) -> str:
    name = unicodedata.normalize("NFKC", Path(name or "upload").name)
    name = re.sub(r"[^\w.\- ()]+", "_", name).strip(" .") or "upload"
    return name[:200]


def invoice_counts(db: Session, doc_ids: list[str]) -> dict[str, tuple[int, int]]:
    if not doc_ids:
        return {}
    rows = db.execute(
        select(Invoice.document_id, func.count(Invoice.id), func.sum(case((Invoice.status == "needs_review", 1), else_=0)))
        .where(Invoice.document_id.in_(doc_ids)).group_by(Invoice.document_id)
    ).all()
    return {r[0]: (r[1] or 0, int(r[2] or 0)) for r in rows}


def doc_out(db: Session, doc: Document, cls=DocumentOut, counts: dict | None = None):
    out = cls.model_validate(doc)
    counts = counts if counts is not None else invoice_counts(db, [doc.id])
    out.invoice_count, out.review_count = counts.get(doc.id, (0, 0))
    return out


@router.post("", response_model=UploadResult, status_code=202, dependencies=[Depends(upload_rate_limit)])
async def upload_documents(files: list[UploadFile] = File(...), db: Session = Depends(get_db)):
    s = get_settings()
    if len(files) > s.max_files_per_request:
        raise HTTPException(413, f"At most {s.max_files_per_request} files per request")
    limit = s.max_upload_mb * 1024 * 1024
    accepted, rejected = [], []
    for up in files:
        name = safe_filename(up.filename or "")
        ftype = type_from_extension(name)
        if ftype is None:
            rejected.append({"filename": name, "reason": "Unsupported file type. Allowed: PDF, JPG, PNG, TIFF, XLSX, XLS, CSV"})
            continue
        doc_id = uuid.uuid4().hex
        dest = s.storage_dir / f"{doc_id}{Path(name).suffix.lower()}"
        sha, size = hashlib.sha256(), 0
        too_big = False
        with open(dest, "wb") as fh:
            while chunk := await up.read(CHUNK):
                size += len(chunk)
                if size > limit:
                    too_big = True
                    break
                sha.update(chunk)
                fh.write(chunk)
        await up.close()
        if too_big:
            dest.unlink(missing_ok=True)
            rejected.append({"filename": name, "reason": f"File exceeds {s.max_upload_mb} MB"})
            continue
        if size == 0:
            dest.unlink(missing_ok=True)
            rejected.append({"filename": name, "reason": "File is empty"})
            continue
        doc = Document(id=doc_id, filename=name, stored_path=str(dest), file_type=ftype,
                       mime_type=MIME_TYPES.get(Path(name).suffix.lower(), ""), size_bytes=size, sha256=sha.hexdigest())
        db.add(doc)
        queue.enqueue(db, doc)
        accepted.append(doc)
    db.commit()
    return UploadResult(accepted=[doc_out(db, d) for d in accepted], rejected=rejected)


@router.get("", response_model=Page)
def list_documents(
    status: str | None = None,
    file_type: str | None = None,
    q: str | None = Query(None, max_length=200, description="filename contains"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    stmt = select(Document)
    if status:
        stmt = stmt.where(Document.status == status)
    if file_type:
        stmt = stmt.where(Document.file_type == file_type)
    if q:
        stmt = stmt.where(Document.filename.ilike(f"%{q}%"))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    docs = db.scalars(stmt.order_by(Document.created_at.desc()).limit(limit).offset(offset)).all()
    counts = invoice_counts(db, [d.id for d in docs])
    return Page(total=total or 0, items=[doc_out(db, d, counts=counts) for d in docs])


def _get(db: Session, doc_id: str) -> Document:
    doc = db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(404, "Document not found")
    return doc


@router.get("/{doc_id}", response_model=DocumentDetail)
def get_document(doc_id: str, db: Session = Depends(get_db)):
    doc = db.scalars(
        select(Document).where(Document.id == doc_id)
        .options(selectinload(Document.invoices).selectinload(Invoice.issues), selectinload(Document.events), selectinload(Document.jobs))
    ).first()
    if doc is None:
        raise HTTPException(404, "Document not found")
    return doc_out(db, doc, DocumentDetail)


@router.get("/{doc_id}/status", response_model=DocumentStatus)
def document_status(doc_id: str, db: Session = Depends(get_db)):
    doc = _get(db, doc_id)
    progress = 1.0 if doc.status in ("completed", "needs_review") else (
        doc.pages_processed / doc.page_count if doc.page_count else 0.0)
    return DocumentStatus(id=doc.id, status=doc.status, page_count=doc.page_count, pages_processed=doc.pages_processed,
                          progress=round(progress, 3), error=doc.error, processing_ms=doc.processing_ms)


@router.get("/{doc_id}/pages", response_model=list[PageOut])
def document_pages(doc_id: str, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500), db: Session = Depends(get_db)):
    _get(db, doc_id)
    from ..models import DocumentPage

    return db.scalars(select(DocumentPage).where(DocumentPage.document_id == doc_id)
                      .order_by(DocumentPage.page_number).offset(offset).limit(limit)).all()


@router.get("/{doc_id}/file")
def download_file(doc_id: str, db: Session = Depends(get_db)):
    doc = _get(db, doc_id)
    path = Path(doc.stored_path)
    root = get_settings().storage_dir.resolve()
    if not path.resolve().is_relative_to(root) or not path.exists():
        raise HTTPException(404, "File not available")
    return FileResponse(path, media_type=doc.mime_type or "application/octet-stream", filename=doc.filename)


@router.post("/{doc_id}/reprocess", response_model=DocumentOut, status_code=202)
def reprocess(doc_id: str, db: Session = Depends(get_db)):
    doc = _get(db, doc_id)
    if doc.status in ("queued", "processing"):
        raise HTTPException(409, "Document is already queued or processing")
    queue.enqueue(db, doc, reason="manual reprocess")
    db.commit()
    return doc_out(db, doc)


@router.delete("/{doc_id}", status_code=204)
def delete_document(doc_id: str, db: Session = Depends(get_db)):
    doc = _get(db, doc_id)
    running = db.scalar(select(func.count(Job.id)).where(Job.document_id == doc_id, Job.status == "running"))
    if doc.status == "processing" or running:
        raise HTTPException(409, "Document is being processed; try again when it has finished")
    path = Path(doc.stored_path)
    db.delete(doc)
    db.commit()
    path.unlink(missing_ok=True)


jobs_router = APIRouter(prefix="/api/jobs", tags=["jobs"])


@jobs_router.post("/reprocess-failed")
def reprocess_failed(db: Session = Depends(get_db)):
    docs = db.scalars(select(Document).where(Document.status == "failed")).all()
    for d in docs:
        queue.enqueue(db, d, reason="bulk retry of failed jobs")
    db.commit()
    return {"requeued": len(docs), "document_ids": [d.id for d in docs]}


@jobs_router.get("")
def list_jobs(status: str | None = None, limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db)):
    stmt = select(Job).order_by(Job.created_at.desc()).limit(limit)
    if status:
        stmt = stmt.where(Job.status == status)
    return [{"id": j.id, "document_id": j.document_id, "status": j.status, "attempts": j.attempts,
             "error": j.error, "created_at": j.created_at, "finished_at": j.finished_at} for j in db.scalars(stmt)]
