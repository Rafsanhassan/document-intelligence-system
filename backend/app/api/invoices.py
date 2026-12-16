from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from ..db import get_db
from ..extraction.normalize import norm_invoice_number
from ..models import Correction, Document, Invoice, ValidationIssue
from ..schemas import CorrectionOut, InvoiceListItem, InvoiceOut, InvoicePatch, Page, SearchHit, SearchResponse
from ..search.index import hybrid_search, index_document, keyword_search, semantic_search
from ..validation import validate_invoice
from ..validation.rules import refresh_document_status

router = APIRouter(prefix="/api/invoices", tags=["invoices"])


@router.get("", response_model=Page)
def list_invoices(
    q: str | None = Query(None, max_length=200, description="keyword: number, supplier or customer contains"),
    status: str | None = Query(None, description="validated | needs_review | approved | rejected"),
    supplier: str | None = Query(None, max_length=200),
    customer: str | None = Query(None, max_length=200),
    currency: str | None = Query(None, max_length=3),
    issue_code: str | None = Query(None, max_length=40),
    date_from: str | None = None,
    date_to: str | None = None,
    min_total: float | None = None,
    max_total: float | None = None,
    document_id: str | None = None,
    sort: str = Query("-updated_at", pattern="^-?(updated_at|invoice_date|total|invoice_number|supplier_name)$"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    stmt = select(Invoice, Document.filename).join(Document, Document.id == Invoice.document_id)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Invoice.invoice_number.ilike(like), Invoice.supplier_name.ilike(like),
                              Invoice.customer_name.ilike(like), Document.filename.ilike(like)))
    if status:
        stmt = stmt.where(Invoice.status == status)
    if supplier:
        stmt = stmt.where(Invoice.supplier_name.ilike(f"%{supplier}%"))
    if customer:
        stmt = stmt.where(Invoice.customer_name.ilike(f"%{customer}%"))
    if currency:
        stmt = stmt.where(Invoice.currency == currency.upper())
    if date_from:
        stmt = stmt.where(Invoice.invoice_date >= date_from)
    if date_to:
        stmt = stmt.where(Invoice.invoice_date <= date_to)
    if min_total is not None:
        stmt = stmt.where(Invoice.total >= min_total)
    if max_total is not None:
        stmt = stmt.where(Invoice.total <= max_total)
    if document_id:
        stmt = stmt.where(Invoice.document_id == document_id)
    if issue_code:
        stmt = stmt.where(Invoice.id.in_(select(ValidationIssue.invoice_id).where(ValidationIssue.code == issue_code)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    col = getattr(Invoice, sort.lstrip("-"))
    stmt = stmt.order_by(col.desc() if sort.startswith("-") else col.asc()).limit(limit).offset(offset)
    rows = db.execute(stmt).all()
    ids = [r[0].id for r in rows]
    counts = dict(db.execute(
        select(ValidationIssue.invoice_id, func.count()).where(ValidationIssue.invoice_id.in_(ids),
                                                               ValidationIssue.severity != "info")
        .group_by(ValidationIssue.invoice_id)).all()) if ids else {}
    items = []
    for inv, fname in rows:
        item = InvoiceListItem.model_validate(inv)
        item.issue_count = counts.get(inv.id, 0)
        item.filename = fname
        items.append(item)
    return Page(total=total or 0, items=items)


def _get(db: Session, inv_id: str) -> Invoice:
    inv = db.scalars(select(Invoice).where(Invoice.id == inv_id).options(selectinload(Invoice.issues))).first()
    if inv is None:
        raise HTTPException(404, "Invoice not found")
    return inv


@router.get("/{inv_id}", response_model=InvoiceOut)
def get_invoice(inv_id: str, db: Session = Depends(get_db)):
    return _get(db, inv_id)


@router.patch("/{inv_id}", response_model=InvoiceOut)
def correct_invoice(inv_id: str, patch: InvoicePatch, db: Session = Depends(get_db)):
    """Manual correction: changed fields are written to the audit trail, confidence set to 1.0, and the invoice re-validated."""
    inv = _get(db, inv_id)
    changes = patch.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(400, "No fields to update")
    conf = dict(inv.confidence or {})
    for field, new in changes.items():
        if field == "line_items":
            new = [{**it, "confidence": 1.0} for it in new] if new is not None else []
        elif isinstance(new, str):
            new = new.strip() or None
        old = getattr(inv, field)
        if old == new:
            continue
        db.add(Correction(invoice_id=inv.id, field=field, old_value=old, new_value=new))
        setattr(inv, field, new)
        if field != "line_items":
            conf[field] = 1.0
        if field == "invoice_number":
            inv.invoice_number_norm = norm_invoice_number(new)
    inv.confidence = conf
    inv.corrected = True
    if inv.status in ("approved", "rejected"):
        inv.status = "needs_review"  # the decision was about the old values
    db.flush()
    validate_invoice(db, inv)
    doc = inv.document
    if doc.status in ("completed", "needs_review"):
        doc.status = "needs_review" if any(i.status == "needs_review" for i in doc.invoices) else "completed"
    index_document(db, doc)
    db.commit()
    db.refresh(inv)
    return inv


def _set_review_status(db: Session, inv: Invoice, new: str) -> Invoice:
    db.add(Correction(invoice_id=inv.id, field="status", old_value=inv.status, new_value=new))
    inv.status = new
    db.flush()
    validate_invoice(db, inv)  # also refreshes the invoices it is compared with
    refresh_document_status(inv.document)
    db.commit()
    db.refresh(inv)
    return inv


@router.post("/{inv_id}/approve", response_model=InvoiceOut)
def approve(inv_id: str, db: Session = Depends(get_db)):
    """A reviewer checked the flagged invoice and accepts it as it is. The issues stay on record."""
    inv = _get(db, inv_id)
    if inv.status != "needs_review":
        raise HTTPException(409, "Only an invoice that needs review can be approved")
    return _set_review_status(db, inv, "approved")


@router.post("/{inv_id}/reject", response_model=InvoiceOut)
def reject(inv_id: str, db: Session = Depends(get_db)):
    """A reviewer decided the invoice must not be used, for example the extra copy of a duplicate. It stays on record."""
    inv = _get(db, inv_id)
    if inv.status != "needs_review":
        raise HTTPException(409, "Only an invoice that needs review can be rejected")
    return _set_review_status(db, inv, "rejected")


@router.post("/{inv_id}/reopen", response_model=InvoiceOut)
def reopen(inv_id: str, db: Session = Depends(get_db)):
    """Undo an approval or rejection and put the invoice back in the review queue."""
    inv = _get(db, inv_id)
    if inv.status not in ("approved", "rejected"):
        raise HTTPException(409, "Only an approved or rejected invoice can be reopened")
    return _set_review_status(db, inv, "needs_review")


@router.post("/{inv_id}/revalidate", response_model=InvoiceOut)
def revalidate(inv_id: str, db: Session = Depends(get_db)):
    inv = _get(db, inv_id)
    validate_invoice(db, inv)
    db.commit()
    db.refresh(inv)
    return inv


@router.get("/{inv_id}/corrections", response_model=list[CorrectionOut])
def corrections(inv_id: str, db: Session = Depends(get_db)):
    return _get(db, inv_id).corrections


search_router = APIRouter(prefix="/api/search", tags=["search"])


@search_router.get("", response_model=SearchResponse)
def search(q: str = Query(..., min_length=1, max_length=500),
           mode: str = Query("hybrid", pattern="^(keyword|semantic|hybrid)$"),
           limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db)):
    t0 = time.perf_counter()
    fn = {"keyword": keyword_search, "semantic": semantic_search, "hybrid": hybrid_search}[mode]
    raw = fn(db, q, limit)
    doc_ids = {r["document_id"] for r in raw}
    inv_ids = {r["invoice_id"] for r in raw if r["invoice_id"]}
    names = dict(db.execute(select(Document.id, Document.filename).where(Document.id.in_(doc_ids))).all()) if doc_ids else {}
    invs = {i.id: i for i in db.scalars(select(Invoice).where(Invoice.id.in_(inv_ids)))} if inv_ids else {}
    hits = []
    for r in raw:
        h = SearchHit(**r, filename=names.get(r["document_id"]))
        if (inv := invs.get(r["invoice_id"])) is not None:
            h.invoice_number, h.supplier_name, h.total, h.currency, h.status = (
                inv.invoice_number, inv.supplier_name, inv.total, inv.currency, inv.status)
        hits.append(h)
    return SearchResponse(query=q, mode=mode, took_ms=int((time.perf_counter() - t0) * 1000), results=hits)
