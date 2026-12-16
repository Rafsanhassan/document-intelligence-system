"""Validation rules for extracted invoices.

Rules (code, severity):
  MISSING_FIELD          error for invoice_number / total, warning for the other fields
  INVALID_NUMBER         error  negative amounts, tax larger than total
  INVALID_DATE           error  date in the future or unparseable
  LINE_ITEM_MATH         warning quantity x unit price != line amount
  SUBTOTAL_MISMATCH      error  sum of line amounts != subtotal (or != total when no subtotal and no tax)
  TOTAL_MISMATCH         error  subtotal + tax != total
  LOW_CONFIDENCE         warning a field was extracted with low confidence
  DUPLICATE_INVOICE      warning the same invoice appears in another document of the same kind
  CROSS_SOURCE_MISMATCH  error  the same invoice number in another source carries different values
  CROSS_VERIFIED         info   the same invoice matches another source (e.g. PDF vs Excel register)
Any error or warning puts the invoice into the manual review queue. A reviewer can approve an invoice as it is;
the approval holds until validation finds a problem the reviewer has not seen. A rejected invoice (for example the extra
copy of a duplicate) stays rejected until it is reopened, and other invoices are no longer compared with it.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..extraction.normalize import norm_text
from ..models import Document, Invoice, ValidationIssue

REQUIRED_ERROR = ("invoice_number", "total")
REQUIRED_WARN = ("invoice_date", "supplier_name", "customer_name", "currency")
COMPARE_FIELDS = ("invoice_date", "subtotal", "tax", "total", "currency", "customer_name")
DOC_KINDS = {"pdf": "document", "image": "document", "xlsx": "spreadsheet", "xls": "spreadsheet", "csv": "spreadsheet"}


@dataclass
class Issue:
    code: str
    severity: str
    message: str
    field: str | None = None
    related_invoice_id: str | None = None


def _close(a: float, b: float, tol: float) -> bool:
    return abs(a - b) <= tol + 1e-6


def check_record(inv: Invoice, low_conf: float | None = None, tol: float | None = None) -> list[Issue]:
    s = get_settings()
    low_conf = s.low_confidence_threshold if low_conf is None else low_conf
    tol = s.amount_tolerance if tol is None else tol
    issues: list[Issue] = []

    for f in REQUIRED_ERROR:
        if getattr(inv, f) in (None, ""):
            issues.append(Issue("MISSING_FIELD", "error", f"{f.replace('_', ' ').capitalize()} is missing", f))
    for f in REQUIRED_WARN:
        if getattr(inv, f) in (None, ""):
            issues.append(Issue("MISSING_FIELD", "warning", f"{f.replace('_', ' ').capitalize()} is missing", f))
    if inv.subtotal is None and inv.tax is None and not inv.line_items:
        issues.append(Issue("MISSING_FIELD", "warning", "No subtotal, tax or line items to verify the total against", "subtotal"))

    for f in ("subtotal", "tax", "total"):
        v = getattr(inv, f)
        if v is not None and v < 0:
            issues.append(Issue("INVALID_NUMBER", "error", f"{f.capitalize()} is negative ({v:.2f})", f))
    if inv.tax is not None and inv.total is not None and inv.total > 0 and inv.tax > inv.total:
        issues.append(Issue("INVALID_NUMBER", "error", f"Tax ({inv.tax:.2f}) is larger than the total ({inv.total:.2f})", "tax"))

    if inv.invoice_date:
        try:
            d = date.fromisoformat(inv.invoice_date)
            if d > date.today() + timedelta(days=1):
                issues.append(Issue("INVALID_DATE", "error", f"Invoice date {inv.invoice_date} is in the future", "invoice_date"))
        except ValueError:
            issues.append(Issue("INVALID_DATE", "error", f"Invoice date {inv.invoice_date!r} is not a valid date", "invoice_date"))

    items = inv.line_items or []
    for idx, it in enumerate(items, start=1):
        q, u, a = it.get("quantity"), it.get("unit_price"), it.get("amount")
        if q is not None and u is not None and a is not None and not _close(q * u, a, max(tol, abs(q) * 0.005)):  # the printed unit price is rounded to cents
            issues.append(Issue("LINE_ITEM_MATH", "warning",
                                f"Line {idx} ({it.get('description', '')[:40]}): {q} x {u:.2f} = {q * u:.2f}, but the amount is {a:.2f}", "line_items"))
        if a is not None and a < 0 and "discount" not in str(it.get("description", "")).lower():
            issues.append(Issue("INVALID_NUMBER", "warning", f"Line {idx} has a negative amount ({a:.2f})", "line_items"))
    amounts = [it.get("amount") for it in items]
    if items and all(a is not None for a in amounts):
        s_items = round(sum(amounts), 2)
        if inv.subtotal is not None:
            if not _close(s_items, inv.subtotal, max(tol, len(items) * 0.005)):
                issues.append(Issue("SUBTOTAL_MISMATCH", "error",
                                    f"Line items add up to {s_items:.2f}, but the subtotal is {inv.subtotal:.2f}", "subtotal"))
        elif inv.tax is None and inv.total is not None and not _close(s_items, inv.total, max(tol, len(items) * 0.005)):
            issues.append(Issue("SUBTOTAL_MISMATCH", "error",
                                f"Line items add up to {s_items:.2f}, but the total is {inv.total:.2f}", "total"))
    if inv.subtotal is not None and inv.tax is not None and inv.total is not None:
        expected = round(inv.subtotal + inv.tax, 2)
        if not _close(expected, inv.total, tol):
            issues.append(Issue("TOTAL_MISMATCH", "error",
                                f"Subtotal {inv.subtotal:.2f} + tax {inv.tax:.2f} = {expected:.2f}, but the total is {inv.total:.2f}", "total"))
    elif inv.subtotal is not None and inv.tax is None and inv.total is not None and not _close(inv.subtotal, inv.total, tol):
        issues.append(Issue("TOTAL_MISMATCH", "warning",
                            f"Subtotal {inv.subtotal:.2f} differs from total {inv.total:.2f} and no tax amount was found", "tax"))

    for f, c in (inv.confidence or {}).items():
        if getattr(inv, f, None) is not None and c is not None and c < low_conf and not inv.corrected:
            issues.append(Issue("LOW_CONFIDENCE", "warning", f"{f.replace('_', ' ').capitalize()} was read with low confidence ({c:.2f})", f))
    return issues


def _same(field: str, a, b, tol: float) -> bool:
    if a is None or b is None:
        return True  # nothing to compare
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return _close(float(a), float(b), tol)
    return norm_text(str(a)) == norm_text(str(b))


def check_against_others(db: Session, inv: Invoice) -> list[Issue]:
    """Duplicate detection and cross-source verification (PDF vs PDF, PDF vs spreadsheet)."""
    if not inv.invoice_number_norm:
        return []
    tol = get_settings().amount_tolerance
    my_kind = DOC_KINDS.get(inv.document.file_type if inv.document else "", "document")
    rows = db.execute(
        select(Invoice, Document.file_type, Document.filename, Document.sha256)
        .join(Document, Invoice.document_id == Document.id)
        .where(Invoice.invoice_number_norm == inv.invoice_number_norm, Invoice.id != inv.id, Invoice.status != "rejected")
    ).all()
    issues: list[Issue] = []
    for other, ftype, fname, sha in rows:
        if inv.supplier_name and other.supplier_name and norm_text(inv.supplier_name) != norm_text(other.supplier_name):
            continue  # same number from a different supplier is a different invoice
        where = f"'{fname}' ({other.source_ref})" if other.source_ref else f"'{fname}'"
        diffs = [f for f in COMPARE_FIELDS if not _same(f, getattr(inv, f), getattr(other, f), tol)]
        if diffs:
            detail = "; ".join(f"{f}: {getattr(inv, f)!r} vs {getattr(other, f)!r}" for f in diffs)
            issues.append(Issue("CROSS_SOURCE_MISMATCH", "error",
                                f"Invoice {inv.invoice_number} also appears in {where} with different values: {detail}",
                                diffs[0], other.id))
            continue
        other_kind = DOC_KINDS.get(ftype, "document")
        same_file = inv.document is not None and sha == inv.document.sha256
        if other.document_id == inv.document_id or same_file or other_kind == my_kind == "document":
            issues.append(Issue("DUPLICATE_INVOICE", "warning",
                                f"Invoice {inv.invoice_number} is a possible duplicate of the one in {where}",
                                "invoice_number", other.id))
        else:
            issues.append(Issue("CROSS_VERIFIED", "info",
                                f"Invoice {inv.invoice_number} matches the record in {where}", None, other.id))
    return issues


def validate_invoice(db: Session, inv: Invoice, *, cascade: bool = True) -> list[Issue]:
    issues = check_record(inv) + check_against_others(db, inv)
    seen = {(i.code, i.field, i.message, i.related_invoice_id) for i in inv.issues}
    nothing_new = all(i.severity == "info" or (i.code, i.field, i.message, i.related_invoice_id) in seen for i in issues)
    inv.issues.clear()
    for i in issues:
        inv.issues.append(ValidationIssue(code=i.code, severity=i.severity, field=i.field, message=i.message,
                                          related_invoice_id=i.related_invoice_id))
    if inv.status == "rejected":
        pass  # a reviewer's decision; only reopening or correcting it changes this
    elif not any(i.severity in ("error", "warning") for i in issues):
        inv.status = "validated"
    elif not (inv.status == "approved" and nothing_new):
        inv.status = "needs_review"
    if cascade and inv.invoice_number_norm:
        peers = db.scalars(select(Invoice).where(Invoice.invoice_number_norm == inv.invoice_number_norm, Invoice.id != inv.id)).all()
        for p in peers:
            validate_invoice(db, p, cascade=False)
            if p.document_id != inv.document_id:
                refresh_document_status(p.document)
    return issues


def refresh_document_status(doc: Document) -> None:
    """Keep a finished document's status in line with its invoices after they are re-validated."""
    if doc is not None and doc.status in ("completed", "needs_review") and doc.invoices:
        doc.status = "needs_review" if any(i.status == "needs_review" for i in doc.invoices) else "completed"
