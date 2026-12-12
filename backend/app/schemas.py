from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LineItem(BaseModel):
    description: str = Field(max_length=1000)
    quantity: float | None = None
    unit_price: float | None = None
    amount: float | None = None
    confidence: float | None = None


class IssueOut(ORM):
    id: int
    code: str
    severity: str
    field: str | None
    message: str
    related_invoice_id: str | None


class CorrectionOut(ORM):
    id: int
    field: str
    old_value: Any
    new_value: Any
    created_at: datetime


class InvoiceOut(ORM):
    id: str
    document_id: str
    source_ref: str
    invoice_number: str | None
    invoice_date: str | None
    supplier_name: str | None
    customer_name: str | None
    subtotal: float | None
    tax: float | None
    total: float | None
    currency: str | None
    line_items: list[dict]
    confidence: dict
    extraction_method: str
    status: str
    corrected: bool
    issues: list[IssueOut] = []
    updated_at: datetime


class InvoiceListItem(ORM):
    id: str
    document_id: str
    source_ref: str
    invoice_number: str | None
    invoice_date: str | None
    supplier_name: str | None
    customer_name: str | None
    total: float | None
    currency: str | None
    status: str
    corrected: bool
    extraction_method: str
    issue_count: int = 0
    filename: str | None = None


class EventOut(ORM):
    id: int
    stage: str
    status: str
    message: str
    duration_ms: int | None
    created_at: datetime


class JobOut(ORM):
    id: str
    status: str
    attempts: int
    max_attempts: int
    error: str | None
    created_at: datetime
    finished_at: datetime | None


class DocumentOut(ORM):
    id: str
    filename: str
    file_type: str
    mime_type: str
    size_bytes: int
    sha256: str
    status: str
    error: str | None
    page_count: int
    pages_processed: int
    ocr_pages: int
    warnings: list[str]
    processing_ms: int | None
    created_at: datetime
    updated_at: datetime
    invoice_count: int = 0
    review_count: int = 0


class DocumentDetail(DocumentOut):
    invoices: list[InvoiceOut] = []
    events: list[EventOut] = []
    jobs: list[JobOut] = []


class DocumentStatus(BaseModel):
    id: str
    status: str
    page_count: int
    pages_processed: int
    progress: float
    error: str | None
    processing_ms: int | None


class PageOut(ORM):
    page_number: int
    label: str
    method: str
    ocr_confidence: float | None
    text: str


class UploadResult(BaseModel):
    accepted: list[DocumentOut]
    rejected: list[dict]


class InvoicePatch(BaseModel):
    invoice_number: str | None = Field(default=None, max_length=100)
    invoice_date: str | None = None
    supplier_name: str | None = Field(default=None, max_length=255)
    customer_name: str | None = Field(default=None, max_length=255)
    subtotal: float | None = None
    tax: float | None = None
    total: float | None = None
    currency: str | None = Field(default=None, max_length=3)
    line_items: list[LineItem] | None = None

    @field_validator("invoice_date")
    @classmethod
    def _iso(cls, v):
        if v in (None, ""):
            return v
        from datetime import date

        date.fromisoformat(v)
        return v

    @field_validator("currency")
    @classmethod
    def _ccy(cls, v):
        return v.upper() if v else v


class SearchHit(BaseModel):
    document_id: str
    invoice_id: str | None
    kind: str
    snippet: str
    score: float
    filename: str | None = None
    invoice_number: str | None = None
    supplier_name: str | None = None
    total: float | None = None
    currency: str | None = None
    status: str | None = None


class SearchResponse(BaseModel):
    query: str
    mode: Literal["keyword", "semantic", "hybrid"]
    took_ms: int
    results: list[SearchHit]


class Page(BaseModel):
    total: int
    items: list[Any]
