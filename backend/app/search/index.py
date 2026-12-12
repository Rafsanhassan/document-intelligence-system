"""Search: keyword filtering (SQL) + semantic search (embeddings) + hybrid ranking (reciprocal rank fusion).

Vectors are stored in the search_chunks table and scored with a NumPy matrix product held in
memory and refreshed when chunks change. This is exact search and handles a few hundred thousand
chunks on one machine; for more, the same table maps onto pgvector (HNSW index) without API changes.
"""
from __future__ import annotations

import threading

import numpy as np
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from ..models import Document, DocumentPage, Invoice, SearchChunk
from .embeddings import DIM, embed

_cache_lock = threading.Lock()
_cache: dict = {"key": None, "ids": None, "matrix": None, "meta": None}

PAGE_CHUNK_CHARS = 800


def invoice_summary(inv: Invoice) -> str:
    items = "; ".join(str(i.get("description", "")) for i in (inv.line_items or [])[:30])
    parts = [
        f"Invoice {inv.invoice_number or ''}",
        f"from {inv.supplier_name}" if inv.supplier_name else "",
        f"to {inv.customer_name}" if inv.customer_name else "",
        f"dated {inv.invoice_date}" if inv.invoice_date else "",
        f"total {inv.total} {inv.currency or ''}" if inv.total is not None else "",
        f"items: {items}" if items else "",
    ]
    return " ".join(p for p in parts if p).strip()


def index_document(db: Session, doc: Document) -> int:
    db.execute(delete(SearchChunk).where(SearchChunk.document_id == doc.id))
    rows: list[tuple[str | None, str, str]] = []
    for inv in doc.invoices:
        rows.append((inv.id, "invoice", invoice_summary(inv)))
    # Invoice summaries (parties, dates, totals, item descriptions) carry the meaning of invoice pages, and every
    # page stays keyword-searchable through SQL. Raw page text is embedded only when no invoice was found, because
    # long chunks dominate CPU embedding time (~65 ms per 800-character chunk, ~1 ms per summary).
    for p in ([] if doc.invoices else doc.pages):
        text = (p.text or "").strip()
        if len(text) > 20:
            rows.append((None, "page", f"{doc.filename} {p.label}: {text[:PAGE_CHUNK_CHARS]}"))
    if not rows:
        return 0
    vecs = embed([r[2] for r in rows])
    for (inv_id, kind, text), v in zip(rows, vecs):
        db.add(SearchChunk(document_id=doc.id, invoice_id=inv_id, kind=kind, text=text[:4000],
                           embedding=v.astype(np.float32).tobytes()))
    return len(rows)


def _load_matrix(db: Session):
    key = db.execute(select(func.count(SearchChunk.id), func.max(SearchChunk.id))).one()
    with _cache_lock:
        if _cache["key"] == tuple(key) and _cache["matrix"] is not None:
            return _cache["matrix"], _cache["meta"]
    rows = db.execute(select(SearchChunk.id, SearchChunk.document_id, SearchChunk.invoice_id, SearchChunk.kind,
                             SearchChunk.text, SearchChunk.embedding)).all()
    if rows:
        matrix = np.vstack([np.frombuffer(r.embedding, dtype=np.float32) for r in rows])
    else:
        matrix = np.zeros((0, DIM), dtype=np.float32)
    meta = [(r.id, r.document_id, r.invoice_id, r.kind, r.text) for r in rows]
    with _cache_lock:
        _cache.update(key=tuple(key), matrix=matrix, meta=meta)
    return matrix, meta


def semantic_search(db: Session, query: str, limit: int = 20) -> list[dict]:
    matrix, meta = _load_matrix(db)
    if not len(meta):
        return []
    q = embed([query])[0]
    if matrix.shape[1] != q.shape[0]:
        return []
    scores = matrix @ q
    order = np.argsort(-scores)
    seen: set[tuple] = set()
    out = []
    for idx in order:
        _, doc_id, inv_id, kind, text = meta[idx]
        key = (doc_id, inv_id)
        if key in seen:
            continue
        seen.add(key)
        out.append({"document_id": doc_id, "invoice_id": inv_id, "kind": kind, "snippet": text[:300],
                    "score": round(float(scores[idx]), 4)})
        if len(out) >= limit:
            break
    return out


def keyword_search(db: Session, query: str, limit: int = 20) -> list[dict]:
    like = f"%{query}%"
    out: list[dict] = []
    invs = db.scalars(
        select(Invoice).where(or_(
            Invoice.invoice_number.ilike(like), Invoice.supplier_name.ilike(like), Invoice.customer_name.ilike(like),
            Invoice.currency.ilike(like), Invoice.invoice_date.ilike(like),
        )).limit(limit)
    ).all()
    for inv in invs:
        out.append({"document_id": inv.document_id, "invoice_id": inv.id, "kind": "invoice",
                    "snippet": invoice_summary(inv)[:300], "score": 1.0})
    if len(out) < limit:
        pages = db.execute(
            select(DocumentPage.document_id, DocumentPage.label, DocumentPage.text)
            .where(DocumentPage.text.ilike(like)).limit(limit - len(out))
        ).all()
        for doc_id, label, text in pages:
            pos = text.lower().find(query.lower())
            start = max(pos - 100, 0)
            out.append({"document_id": doc_id, "invoice_id": None, "kind": "page",
                        "snippet": f"{label}: ...{text[start:start + 250]}...", "score": 0.5})
    if len(out) < limit:
        docs = db.scalars(select(Document).where(Document.filename.ilike(like)).limit(limit - len(out))).all()
        for d in docs:
            out.append({"document_id": d.id, "invoice_id": None, "kind": "document", "snippet": d.filename, "score": 0.4})
    return out


def hybrid_search(db: Session, query: str, limit: int = 20) -> list[dict]:
    """Reciprocal rank fusion of keyword and semantic results."""
    k = 60
    fused: dict[tuple, dict] = {}
    for results in (keyword_search(db, query, limit * 2), semantic_search(db, query, limit * 2)):
        for rank, r in enumerate(results):
            key = (r["document_id"], r["invoice_id"])
            entry = fused.setdefault(key, {**r, "score": 0.0})
            entry["score"] += 1.0 / (k + rank + 1)
    ranked = sorted(fused.values(), key=lambda r: -r["score"])[:limit]
    for r in ranked:
        r["score"] = round(r["score"], 5)
    return ranked
