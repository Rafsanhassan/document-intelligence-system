"""The processing pipeline for one document: load -> segment -> extract -> validate -> index."""
from __future__ import annotations

import logging
import time
from pathlib import Path

from sqlalchemy import delete
from sqlalchemy.orm import Session

from ..extraction.normalize import norm_invoice_number
from ..extraction.rules import Extraction
from ..extraction.segment import segment_pages
from ..extraction.service import extract_invoice
from ..extraction.spreadsheet_mapper import map_tables
from ..models import Document, DocumentPage, Invoice, ProcessingEvent, SearchChunk
from ..processing import ProcessingError, load_document
from ..search.index import index_document
from ..validation import validate_invoice

log = logging.getLogger(__name__)


class Stage:
    def __init__(self, db: Session, doc: Document, name: str):
        self.db, self.doc, self.name = db, doc, name

    def __enter__(self):
        self.t0 = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc, tb):
        ms = int((time.perf_counter() - self.t0) * 1000)
        status = "error" if exc else "ok"
        msg = str(exc)[:1000] if exc else getattr(self, "message", "")
        self.db.add(ProcessingEvent(document_id=self.doc.id, stage=self.name, status=status, message=msg, duration_ms=ms))
        self.db.commit()
        return False


def _reset(db: Session, doc: Document) -> None:
    db.execute(delete(SearchChunk).where(SearchChunk.document_id == doc.id))
    doc.invoices.clear()
    doc.pages.clear()
    doc.warnings = []
    doc.pages_processed = 0
    doc.ocr_pages = 0
    db.flush()


def _store_invoice(db: Session, doc: Document, ex: Extraction, ref: str) -> Invoice:
    f = ex.fields
    inv = Invoice(
        document=doc,
        source_ref=ref,
        invoice_number=f["invoice_number"],
        invoice_number_norm=norm_invoice_number(f["invoice_number"]),
        invoice_date=f["invoice_date"],
        supplier_name=f["supplier_name"],
        customer_name=f["customer_name"],
        subtotal=f["subtotal"],
        tax=f["tax"],
        total=f["total"],
        currency=f["currency"],
        line_items=ex.line_items,
        confidence=ex.confidence,
        extraction_method=ex.method,
    )
    db.add(inv)
    return inv


def process_document(db: Session, doc_id: str) -> Document:
    doc = db.get(Document, doc_id)
    if doc is None:
        raise ProcessingError(f"Document {doc_id} not found")
    t_start = time.perf_counter()
    doc.status = "processing"
    doc.error = None
    _reset(db, doc)
    db.commit()

    last_commit = [time.perf_counter()]

    def progress(done: int, total: int):
        doc.pages_processed = done
        doc.page_count = total
        if time.perf_counter() - last_commit[0] > 1.0 or done == total:  # keep the UI progress bar live
            db.commit()
            last_commit[0] = time.perf_counter()

    with Stage(db, doc, "load") as st:
        content = load_document(Path(doc.stored_path), doc.file_type, progress)
        doc.page_count = content.page_count
        doc.pages_processed = content.page_count
        for p in content.pages:
            doc.pages.append(DocumentPage(page_number=p.number, label=p.label, method=p.method,
                                          ocr_confidence=p.confidence, text=p.text))
        doc.ocr_pages = sum(1 for p in content.pages if p.method == "ocr")
        doc.warnings = list(content.warnings)
        st.message = f"{len(content.pages)} pages/sheets, {doc.ocr_pages} via OCR, {len(content.warnings)} warnings"

    with Stage(db, doc, "extract") as st:
        records: list[tuple[Extraction, str]] = []
        if doc.file_type in ("xlsx", "xls", "csv"):
            records = map_tables(content.tables)
            if not records:  # form-style sheet: treat each sheet as text
                for p in content.pages:
                    if p.text.strip():
                        records.append((extract_invoice(p.text), p.label))
        else:
            for seg in segment_pages([(p.number, p.text) for p in content.pages]):
                records.append((extract_invoice(seg.text), seg.ref))
        for ex, ref in records:
            _store_invoice(db, doc, ex, ref)
            for note in ex.notes:
                doc.warnings = [*doc.warnings, f"{ref}: {note}"]
        db.flush()
        st.message = f"{len(records)} invoice record(s) via {', '.join(sorted({ex.method for ex, _ in records})) or 'n/a'}"

    with Stage(db, doc, "validate") as st:
        n_review = 0
        for inv in doc.invoices:
            validate_invoice(db, inv)
            n_review += inv.status == "needs_review"
        st.message = f"{n_review} of {len(doc.invoices)} need review"

    with Stage(db, doc, "index") as st:
        st.message = f"{index_document(db, doc)} search chunks"

    if not doc.invoices:
        doc.warnings = [*doc.warnings, "No invoice data was found in this document"]
    needs_review = not doc.invoices or any(i.status == "needs_review" for i in doc.invoices)
    doc.status = "needs_review" if needs_review else "completed"
    doc.processing_ms = int((time.perf_counter() - t_start) * 1000)
    db.commit()
    return doc
