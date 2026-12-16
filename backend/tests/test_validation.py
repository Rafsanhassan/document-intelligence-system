"""Validation rules, including duplicates and cross-source verification."""
from app.db import SessionLocal
from app.models import Document, Invoice
from app.validation import check_record, validate_invoice

GOOD = dict(invoice_number="INV-1", invoice_number_norm="INV1", invoice_date="2026-03-01", supplier_name="Acme Ltd",
            customer_name="Globex Inc", subtotal=100.0, tax=10.0, total=110.0, currency="USD",
            line_items=[{"description": "Widget", "quantity": 2, "unit_price": 50.0, "amount": 100.0}],
            confidence={"total": 0.95}, corrected=False)


def inv(**kw):
    return Invoice(**{**GOOD, **kw})


def codes(i):
    return {x.code for x in check_record(i)}


def test_clean_invoice_has_no_issues():
    assert codes(inv()) == set()


def test_missing_fields():
    issues = check_record(inv(total=None, customer_name=None))
    assert {(i.code, i.severity, i.field) for i in issues} >= {("MISSING_FIELD", "error", "total"),
                                                               ("MISSING_FIELD", "warning", "customer_name")}


def test_total_mismatch():
    assert "TOTAL_MISMATCH" in codes(inv(total=150.0))


def test_subtotal_vs_line_items():
    assert "SUBTOTAL_MISMATCH" in codes(inv(subtotal=90.0, total=100.0))


def test_line_item_math():
    assert "LINE_ITEM_MATH" in codes(inv(line_items=[{"description": "W", "quantity": 3, "unit_price": 50.0, "amount": 100.0}]))


def test_invalid_numbers_and_dates():
    assert "INVALID_NUMBER" in codes(inv(tax=-5.0, total=95.0))
    assert "INVALID_NUMBER" in codes(inv(subtotal=1.0, tax=500.0, total=100.0, line_items=[]))
    assert "INVALID_DATE" in codes(inv(invoice_date="2099-01-01"))


def test_low_confidence_flag_and_correction_clears_it():
    assert "LOW_CONFIDENCE" in codes(inv(confidence={"total": 0.3}))
    assert "LOW_CONFIDENCE" not in codes(inv(confidence={"total": 0.3}, corrected=True))


def test_rounding_tolerance():
    assert codes(inv(total=110.01)) == set()


def test_small_errors_on_large_amounts_are_caught():
    item = {"description": "Switch", "quantity": 13, "unit_price": 392.87, "amount": 5108.31}  # 1.00 too much
    assert "LINE_ITEM_MATH" in codes(inv(subtotal=5108.31, tax=0.0, total=5108.31, line_items=[item]))
    assert "TOTAL_MISMATCH" in codes(inv(subtotal=50000.0, tax=5000.0, total=55010.0, line_items=[]))


def test_rounded_unit_prices_are_accepted():
    item = {"description": "Screws", "quantity": 1000, "unit_price": 0.33, "amount": 333.33}  # really 0.33333 each
    assert codes(inv(subtotal=333.33, tax=0.0, total=333.33, line_items=[item])) == set()


def _store(db, file_type, sha, **kw):
    d = Document(filename=f"f.{file_type}", stored_path="x", file_type=file_type, sha256=sha)
    db.add(d)
    i = inv(**kw)
    i.document = d
    db.add(i)
    db.flush()
    return i


def test_duplicate_and_cross_source_checks():
    db = SessionLocal()
    a = _store(db, "pdf", "a")
    b = _store(db, "image", "b")  # same invoice resubmitted as a photo
    validate_invoice(db, b)
    assert "DUPLICATE_INVOICE" in {x.code for x in b.issues}
    assert b.status == "needs_review"

    c = _store(db, "xlsx", "c")  # same invoice in the AP register, values agree
    validate_invoice(db, c)
    found = {x.code for x in c.issues}
    assert "CROSS_VERIFIED" in found and "CROSS_SOURCE_MISMATCH" not in found

    d = _store(db, "csv", "d", total=999.0, subtotal=989.0, line_items=[])  # register disagrees
    validate_invoice(db, d)
    assert "CROSS_SOURCE_MISMATCH" in {x.code for x in d.issues}
    db.refresh(a)
    assert "CROSS_SOURCE_MISMATCH" in {x.code for x in a.issues}  # peers are re-validated too
    db.close()


def test_same_number_other_supplier_is_not_a_duplicate():
    db = SessionLocal()
    _store(db, "pdf", "a")
    b = _store(db, "pdf", "b", supplier_name="Other Supplier Co")
    validate_invoice(db, b)
    assert not {x.code for x in b.issues} & {"DUPLICATE_INVOICE", "CROSS_SOURCE_MISMATCH"}
    db.close()
