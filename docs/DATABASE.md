# Database schema

Defined in `backend/app/models.py` (SQLAlchemy). The same schema runs on PostgreSQL (Docker) and SQLite (local runs, tests).

```mermaid
erDiagram
    documents ||--o{ document_pages : "has"
    documents ||--o{ invoices : "yields"
    documents ||--o{ processing_events : "history"
    documents ||--o{ jobs : "queued as"
    documents ||--o{ search_chunks : "indexed as"
    invoices ||--o{ validation_issues : "flagged with"
    invoices ||--o{ corrections : "audit trail"

    documents {
        string id PK "uuid hex"
        string filename "sanitised original name"
        string stored_path "uuid-named file on disk"
        string file_type "pdf | image | xlsx | xls | csv"
        string mime_type
        int size_bytes
        string sha256 "exact-duplicate detection"
        string status "queued | processing | completed | needs_review | failed"
        text error
        int page_count
        int pages_processed "live progress"
        int ocr_pages
        json warnings "per-page / per-sheet problems"
        int processing_ms
        datetime created_at
        datetime updated_at
    }
    document_pages {
        int id PK
        string document_id FK
        int page_number
        string label "page 3 | image 1 | sheet: Invoices"
        string method "text | ocr | sheet | failed"
        float ocr_confidence
        text text "extracted text (keyword search)"
    }
    invoices {
        string id PK
        string document_id FK
        string source_ref "pages 4-5 | Invoices!3"
        string invoice_number
        string invoice_number_norm "uppercase alphanumerics, for matching"
        string invoice_date "ISO yyyy-mm-dd"
        string supplier_name
        string customer_name
        float subtotal
        float tax
        float total
        string currency "ISO 4217"
        json line_items "description, quantity, unit_price, amount, confidence"
        json confidence "per field, 0..1"
        string extraction_method "rules | hybrid | spreadsheet"
        string status "validated | needs_review | approved | rejected"
        bool corrected
        datetime created_at
        datetime updated_at
    }
    validation_issues {
        int id PK
        string invoice_id FK
        string code "MISSING_FIELD, TOTAL_MISMATCH, ..."
        string severity "error | warning | info"
        string field
        text message
        string related_invoice_id "duplicate / cross-source peer"
        datetime created_at
    }
    corrections {
        int id PK
        string invoice_id FK
        string field
        json old_value
        json new_value
        datetime created_at
    }
    processing_events {
        int id PK
        string document_id FK
        string stage "queue | load | extract | validate | index | job"
        string status "ok | warning | error"
        text message
        int duration_ms
        datetime created_at
    }
    jobs {
        string id PK
        string document_id FK
        string status "queued | running | done | failed"
        int attempts
        int max_attempts
        text error
        string worker_id "host:pid:thread"
        datetime locked_at "stale-lock recovery"
        datetime created_at
        datetime finished_at
    }
    search_chunks {
        int id PK
        string document_id FK
        string invoice_id
        string kind "invoice | page"
        text text
        bytes embedding "float32 x 384"
    }
```

## Indexes

| Table | Indexed columns | Used by |
|---|---|---|
| documents | status, file_type, sha256, created_at | document list filters, duplicate files |
| invoices | invoice_number, invoice_number_norm, invoice_date, supplier_name, total, status, document_id | review queue filters, duplicate and cross-source matching |
| validation_issues | invoice_id, code | issue filter, counts |
| jobs | (status, created_at), document_id | job claiming |
| document_pages, processing_events, search_chunks | document_id | detail views, re-indexing |

## Notes

- Deleting a document cascades to its pages, invoices, issues, corrections, events, jobs and search chunks, and removes the stored file.
- Reprocessing clears a document's pages, invoices and chunks before the pipeline runs again; its history and job rows are kept.
- On PostgreSQL the `search_chunks.embedding` column can become a pgvector `vector(384)` with an HNSW index without changing the API.
