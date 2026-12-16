"""REST API end to end: upload -> background job -> results, corrections, search, retries, security."""
import pytest

from app.worker.runner import drain

from .factories import INVOICE_LINES, pdf_bytes, register_xlsx


def upload(client, *files):
    r = client.post("/api/documents", files=[("files", f) for f in files])
    assert r.status_code == 202, r.text
    return r.json()


def test_health(client):
    assert client.get("/api/health").json()["status"] == "ok"


def test_upload_process_and_read_results(client):
    body = upload(client, ("a.pdf", pdf_bytes([INVOICE_LINES]), "application/pdf"),
                  ("notes.txt", b"hello", "text/plain"))
    assert len(body["accepted"]) == 1
    assert body["rejected"][0]["filename"] == "notes.txt"
    doc_id = body["accepted"][0]["id"]
    assert client.get(f"/api/documents/{doc_id}/status").json()["status"] == "queued"

    assert drain() == 1
    st = client.get(f"/api/documents/{doc_id}/status").json()
    assert st["status"] == "completed" and st["progress"] == 1.0

    doc = client.get(f"/api/documents/{doc_id}").json()
    assert doc["invoice_count"] == 1
    inv = doc["invoices"][0]
    assert inv["invoice_number"] == "INV-1001" and inv["total"] == 770.0 and inv["status"] == "validated"
    assert [e["stage"] for e in doc["events"]][-4:] == ["load", "extract", "validate", "index"]

    pages = client.get(f"/api/documents/{doc_id}/pages").json()
    assert pages[0]["method"] == "text" and "INV-1001" in pages[0]["text"]
    assert client.get(f"/api/documents/{doc_id}/file").content.startswith(b"%PDF")
    assert client.get("/api/documents").json()["total"] == 1


def test_manual_correction_is_audited_and_revalidated(client):
    lines = [ln.replace("USD 770.00", "USD 790.00") for ln in INVOICE_LINES]
    doc_id = upload(client, ("bad.pdf", pdf_bytes([lines]), "application/pdf"))["accepted"][0]["id"]
    drain()
    inv = client.get(f"/api/documents/{doc_id}").json()["invoices"][0]
    assert inv["status"] == "needs_review"
    assert "TOTAL_MISMATCH" in {i["code"] for i in inv["issues"]}
    review = client.get("/api/invoices", params={"status": "needs_review", "issue_code": "TOTAL_MISMATCH"}).json()
    assert review["total"] == 1

    r = client.patch(f"/api/invoices/{inv['id']}", json={"total": 770.0})
    assert r.status_code == 200
    fixed = r.json()
    assert fixed["total"] == 770.0 and fixed["status"] == "validated" and fixed["corrected"]
    assert fixed["confidence"]["total"] == 1.0
    hist = client.get(f"/api/invoices/{inv['id']}/corrections").json()
    assert hist[0]["field"] == "total" and hist[0]["old_value"] == 790.0
    assert client.get(f"/api/documents/{doc_id}/status").json()["status"] == "completed"


def test_correction_input_is_validated(client):
    doc_id = upload(client, ("a.pdf", pdf_bytes([INVOICE_LINES]), "application/pdf"))["accepted"][0]["id"]
    drain()
    inv_id = client.get(f"/api/documents/{doc_id}").json()["invoices"][0]["id"]
    assert client.patch(f"/api/invoices/{inv_id}", json={"invoice_date": "15/03/2026"}).status_code == 422
    assert client.patch(f"/api/invoices/{inv_id}", json={}).status_code == 400


def test_spreadsheet_upload_cross_verifies_pdf(client, tmp):
    upload(client, ("a.pdf", pdf_bytes([INVOICE_LINES]), "application/pdf"))
    xlsx = register_xlsx(tmp / "reg.xlsx").read_bytes()
    upload(client, ("reg.xlsx", xlsx, "application/octet-stream"))
    drain()
    invs = client.get("/api/invoices", params={"q": "INV-1001"}).json()["items"]
    assert len(invs) == 2
    detail = client.get(f"/api/invoices/{invs[0]['id']}").json()
    assert "CROSS_VERIFIED" in {i["code"] for i in detail["issues"]}


def test_failed_job_and_reprocess(client):
    doc_id = upload(client, ("broken.pdf", b"%PDF-1.4\n" + b"\x00\x01garbage" * 100, "application/pdf"))["accepted"][0]["id"]
    drain()
    doc = client.get(f"/api/documents/{doc_id}").json()
    assert doc["status"] == "failed" and "PDF" in doc["error"]
    assert doc["jobs"][0]["attempts"] == 1  # corrupted files are not retried pointlessly
    r = client.post("/api/jobs/reprocess-failed").json()
    assert r["requeued"] == 1
    assert client.get(f"/api/documents/{doc_id}/status").json()["status"] == "queued"
    assert client.post(f"/api/documents/{doc_id}/reprocess").status_code == 409  # already queued


def test_transient_errors_are_retried(client, monkeypatch):
    doc_id = upload(client, ("a.pdf", pdf_bytes([INVOICE_LINES]), "application/pdf"))["accepted"][0]["id"]
    calls = {"n": 0}
    import app.worker.runner as runner

    real = runner.process_document

    def flaky(db, did):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("temporary database hiccup")
        return real(db, did)

    monkeypatch.setattr(runner, "process_document", flaky)
    drain()
    doc = client.get(f"/api/documents/{doc_id}").json()
    assert doc["status"] == "completed"
    assert doc["jobs"][0]["attempts"] == 2


@pytest.mark.parametrize("mode", ["keyword", "semantic", "hybrid"])
def test_search(client, mode):
    upload(client, ("a.pdf", pdf_bytes([INVOICE_LINES]), "application/pdf"))
    drain()
    q = "INV-1001" if mode == "keyword" else "network switch consulting Northwind"
    r = client.get("/api/search", params={"q": q, "mode": mode}).json()
    assert r["results"], r
    assert r["results"][0]["invoice_number"] == "INV-1001"


def test_filters(client):
    upload(client, ("a.pdf", pdf_bytes([INVOICE_LINES]), "application/pdf"))
    drain()
    assert client.get("/api/invoices", params={"min_total": 700, "currency": "usd"}).json()["total"] == 1
    assert client.get("/api/invoices", params={"min_total": 800}).json()["total"] == 0
    assert client.get("/api/invoices", params={"date_from": "2026-03-01", "date_to": "2026-03-31"}).json()["total"] == 1
    assert client.get("/api/invoices", params={"supplier": "northwind"}).json()["total"] == 1
    assert client.get("/api/invoices", params={"sort": "drop table"}).status_code == 422


def test_filename_is_sanitised_and_stored_safely(client, settings):
    body = upload(client, ("../../etc/passwd.pdf", pdf_bytes([INVOICE_LINES]), "application/pdf"))
    doc = body["accepted"][0]
    assert doc["filename"] == "passwd.pdf"
    stored = list(settings.storage_dir.glob(f"{doc['id']}*"))
    assert len(stored) == 1


def test_upload_size_limit(client, monkeypatch, settings):
    monkeypatch.setattr(settings, "max_upload_mb", 0)
    body = upload(client, ("a.pdf", pdf_bytes([INVOICE_LINES]), "application/pdf"))
    assert not body["accepted"] and "exceeds" in body["rejected"][0]["reason"]


def test_api_key_required_when_configured(client, monkeypatch, settings):
    monkeypatch.setattr(settings, "api_key", "s3cret")
    assert client.get("/api/documents").status_code == 401
    assert client.get("/api/documents", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/api/documents", headers={"X-API-Key": "s3cret"}).status_code == 200
    assert client.get("/api/health").status_code == 200


def test_security_headers_and_404(client):
    r = client.get("/api/documents/doesnotexist")
    assert r.status_code == 404
    assert r.headers["x-content-type-options"] == "nosniff"


def test_delete_document(client, settings):
    doc_id = upload(client, ("a.pdf", pdf_bytes([INVOICE_LINES]), "application/pdf"))["accepted"][0]["id"]
    drain()
    assert client.delete(f"/api/documents/{doc_id}").status_code == 204
    assert client.get(f"/api/documents/{doc_id}").status_code == 404
    assert not list(settings.storage_dir.glob(f"{doc_id}*"))


def test_upload_limit_is_per_client_behind_the_proxy(monkeypatch, settings):
    from types import SimpleNamespace

    from fastapi import HTTPException

    from app.security import RateLimiter

    def req(ip):
        return SimpleNamespace(client=SimpleNamespace(host="nginx"), headers={"x-real-ip": ip})

    monkeypatch.setattr(settings, "trust_proxy_headers", True)
    limit = RateLimiter(limit=1)
    limit(req("10.0.0.1"))
    limit(req("10.0.0.2"))
    with pytest.raises(HTTPException):
        limit(req("10.0.0.1"))
    monkeypatch.setattr(settings, "trust_proxy_headers", False)  # header ignored unless explicitly trusted
    limit = RateLimiter(limit=1)
    limit(req("10.0.0.1"))
    with pytest.raises(HTTPException):
        limit(req("10.0.0.2"))


def _duplicate_pair(client):
    upload(client, ("a.pdf", pdf_bytes([INVOICE_LINES]), "application/pdf"))
    doc_id = upload(client, ("b.pdf", pdf_bytes([INVOICE_LINES + ["Thank you"]]), "application/pdf"))["accepted"][0]["id"]
    drain()
    inv = client.get(f"/api/documents/{doc_id}").json()["invoices"][0]
    assert inv["status"] == "needs_review" and "DUPLICATE_INVOICE" in {i["code"] for i in inv["issues"]}
    return doc_id, inv["id"]


def test_reviewer_can_approve_and_reopen(client):
    doc_id, inv_id = _duplicate_pair(client)
    approved = client.post(f"/api/invoices/{inv_id}/approve").json()
    assert approved["status"] == "approved" and approved["issues"]  # the reasons stay on record
    assert client.get(f"/api/documents/{doc_id}/status").json()["status"] == "completed"
    assert client.get("/api/invoices", params={"status": "approved"}).json()["total"] == 1
    hist = client.get(f"/api/invoices/{inv_id}/corrections").json()
    assert (hist[0]["field"], hist[0]["old_value"], hist[0]["new_value"]) == ("status", "needs_review", "approved")
    assert client.post(f"/api/invoices/{inv_id}/approve").status_code == 409

    assert client.post(f"/api/invoices/{inv_id}/revalidate").json()["status"] == "approved"
    assert client.post(f"/api/invoices/{inv_id}/reopen").json()["status"] == "needs_review"
    assert client.get(f"/api/documents/{doc_id}/status").json()["status"] == "needs_review"
    assert client.post(f"/api/invoices/{inv_id}/reopen").status_code == 409


def test_approval_ends_when_something_new_is_found(client):
    _, inv_id = _duplicate_pair(client)
    client.post(f"/api/invoices/{inv_id}/approve")
    upload(client, ("c.pdf", pdf_bytes([INVOICE_LINES + ["Copy"]]), "application/pdf"))  # one more duplicate
    drain()
    assert client.get(f"/api/invoices/{inv_id}").json()["status"] == "needs_review"

    client.post(f"/api/invoices/{inv_id}/approve")
    assert client.patch(f"/api/invoices/{inv_id}", json={"customer_name": "Someone Else"}).json()["status"] == "needs_review"


def test_a_valid_invoice_cannot_be_approved(client):
    doc_id = upload(client, ("a.pdf", pdf_bytes([INVOICE_LINES]), "application/pdf"))["accepted"][0]["id"]
    drain()
    inv_id = client.get(f"/api/documents/{doc_id}").json()["invoices"][0]["id"]
    assert client.post(f"/api/invoices/{inv_id}/approve").status_code == 409


def test_rejecting_the_extra_copy_clears_the_original(client):
    doc_id, copy_id = _duplicate_pair(client)
    original = next(i for i in client.get("/api/invoices").json()["items"] if i["id"] != copy_id)
    assert original["status"] == "needs_review"

    assert client.post(f"/api/invoices/{copy_id}/reject").json()["status"] == "rejected"
    assert client.get(f"/api/invoices/{original['id']}").json()["status"] == "validated"
    assert client.get("/api/invoices", params={"status": "needs_review"}).json()["total"] == 0
    assert client.get(f"/api/documents/{doc_id}/status").json()["status"] == "completed"
    assert client.get(f"/api/invoices/{copy_id}/corrections").json()[0]["new_value"] == "rejected"
    assert client.post(f"/api/invoices/{copy_id}/revalidate").json()["status"] == "rejected"
    assert client.post(f"/api/invoices/{original['id']}/reject").status_code == 409  # a valid invoice

    assert client.post(f"/api/invoices/{copy_id}/reopen").json()["status"] == "needs_review"
    assert client.get(f"/api/invoices/{original['id']}").json()["status"] == "needs_review"
