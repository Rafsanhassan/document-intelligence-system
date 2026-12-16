# Architecture

## System overview

```mermaid
flowchart LR
    subgraph Client
        UI["React UI (Vite)<br/>upload · documents · review · search"]
    end

    subgraph API["FastAPI service (stateless, N replicas)"]
        R1["/api/documents<br/>upload, status, pages, file, reprocess"]
        R2["/api/invoices<br/>list + filters, detail, corrections"]
        R3["/api/search<br/>keyword · semantic · hybrid"]
        R4["/api/jobs, /api/stats, /api/health"]
        SEC["API key · CORS · security headers<br/>upload limits · type sniffing · rate limit"]
    end

    subgraph Workers["Worker processes (python -m app.worker, N replicas × threads)"]
        Q["Job claimer<br/>(conditional UPDATE, retries, stale-lock recovery)"]
        P["Pipeline: load → segment → extract → validate → index"]
    end

    subgraph Processing
        PDF["PyMuPDF<br/>text layer per page"]
        OCR["RapidOCR (ONNX)<br/>+ OpenCV clean-up"]
        XL["pandas / openpyxl / xlrd<br/>all sheets, header detection"]
        EXT["Rule extractor"]
        LLM["Gemini (JSON schema)"]
        GR["Grounding check<br/>(drop values not in the text)"]
        VAL["Validation rules<br/>math · missing · duplicates · cross-source"]
        EMB["fastembed bge-small<br/>384-d vectors"]
    end

    DB[("PostgreSQL / SQLite<br/>documents · pages · invoices · issues<br/>corrections · events · jobs · search_chunks")]
    FS[("File storage<br/>UUID-named uploads")]

    UI -- HTTPS/JSON --> SEC --> R1 & R2 & R3 & R4
    R1 -- "write file" --> FS
    R1 -- "insert document + job" --> DB
    R2 & R3 & R4 <--> DB
    Q <-- "claim / finish / fail" --> DB
    Q --> P
    P --> PDF & OCR & XL
    PDF -- "scanned page" --> OCR
    P --> EXT --> GR
    P --> LLM --> GR
    GR --> VAL --> DB
    P --> EMB --> DB
    P -- "read file" --> FS
```

## Request and processing flow

```mermaid
sequenceDiagram
    autonumber
    participant U as User (UI)
    participant A as API
    participant D as Database
    participant W as Worker
    U->>A: POST /api/documents (multipart, many files)
    A->>A: sanitise name, check extension, stream to disk with size cap + SHA-256
    A->>D: insert document (queued) + job + history event
    A-->>U: 202 accepted / rejected list
    loop every 1.5 s
        U->>A: GET /api/documents/{id}/status
        A->>D: read status, pages_processed/page_count
        A-->>U: progress
    end
    W->>D: claim job (UPDATE ... WHERE status='queued')
    W->>W: load: magic-byte check, PDF text or OCR per page, sheets
    W->>D: commit progress about once a second
    W->>W: segment pages into invoices, extract (rules, + Gemini if configured), ground
    W->>D: store invoices, validate (incl. other documents), index embeddings
    W->>D: status = completed / needs_review, history events per stage
    alt transient error
        W->>D: job back to queued (attempt < 3)
    else corrupted / encrypted / unsupported file
        W->>D: job failed, document failed + reason (no pointless retries)
    end
    U->>A: PATCH /api/invoices/{id} (manual correction)
    A->>D: audit row per field, confidence = 1.0, re-validate invoice and its peers, re-index
```

## Components

| Concern | Choice | Why |
|---|---|---|
| API | FastAPI (Python) | One language for the API, OCR, spreadsheets and ML; async uploads streamed to disk; OpenAPI docs at `/docs`. |
| Background processing | Job table in the database, claimed by a conditional `UPDATE` | OCR jobs take seconds, not milliseconds, so the database queue's overhead is irrelevant, and it removes a moving part (Redis). It is transactional with the document rows, retries with a cap, recovers jobs whose worker died, and scales by adding worker processes (`docker compose up --scale worker=N`). The four queue functions (`enqueue/claim/finish/fail`) are the seam for swapping in Redis + BullMQ/Celery if throughput ever needs it. |
| Digital PDFs | PyMuPDF word boxes → line rebuilder | Fast (42 pages/s including extraction), keeps column gaps so label/value pairs and table cells survive. |
| Scanned PDFs and images | RapidOCR (PaddleOCR models on ONNX Runtime) | Pure pip install (no system Tesseract), good accuracy on invoices, CPU-friendly. Pages below 25 characters of text layer are rendered at 200 dpi and OCR'd. |
| Poor image quality | Two-pass OCR | When mean confidence is below 0.85, the image is upscaled, denoised, contrast-equalised (CLAHE) and deskewed, then OCR'd again; the better pass is kept. |
| Spreadsheets | pandas + openpyxl / xlrd, CSV sniffing | Every sheet is read; the header row is detected in the first 15 rows from a synonym table; supports invoice-per-row, line-per-row and split header/line sheets merged by invoice number; form-style sheets fall back to text extraction. |
| Large and multi-invoice PDFs | Page streaming + segmentation | Pages are processed one at a time (memory stays flat for 1,000 pages) with live progress. A new invoice starts when a page carries a different invoice number or a "Page 1 of N" marker. A per-page failure is recorded as a warning and the rest of the document continues. |
| Extraction | Rules always, Gemini when a key is set | The rule extractor is deterministic and free. Gemini (`gemini-3.5-flash-lite`, temperature 0, JSON response schema) handles unseen layouts. Requests are spaced to the per-minute quota, a 429 waits for the time the server asks, and an exhausted daily quota falls back to rules at once. |
| No invented values | Grounding check | Each LLM value must appear in the source text (numbers in any common format, dates in any order, names by token overlap). Ungrounded values are dropped; the field falls back to the rule value or stays null with confidence 0, and validation flags it. When a numeric date could be day-first or month-first, the order comes from other dates in the document, then from `DATE_ORDER`, never from the model; a disagreement goes to review. Of the two line-item lists, the one that adds up to the printed subtotal is kept. Nothing is computed (a missing total is never derived from subtotal + tax). |
| Validation | Rule engine over each invoice + the database | Arithmetic, missing fields, invalid numbers and dates, low confidence, duplicates, and cross-source verification: the same invoice number in a PDF and a spreadsheet (or two PDFs) is compared field by field. |
| Search | SQL filters + embeddings + RRF | Keyword filters on indexed columns; semantic search with `BAAI/bge-small-en-v1.5` (fastembed, ONNX, 384-d); hybrid merges both with reciprocal rank fusion. Vectors are stored in `search_chunks` and scored in memory (exact search, fine to a few hundred thousand chunks); the same table maps to pgvector with an HNSW index beyond that. |
| Database | PostgreSQL in Docker, SQLite for local runs and tests | SQLAlchemy models run on both; SQLite uses WAL so the API reads while workers write. |
| Frontend | React + Vite + TypeScript | Upload with progress, live status, review queue with filters, invoice editor, search. Served by nginx in Docker, which also proxies `/api`. |

## Security

- Optional API key (`X-API-Key`, constant-time compare) on every `/api` route except health.
- Uploads: extension allow-list, magic-byte check before parsing (a mislabelled file fails as corrupted), size cap while streaming, files-per-request cap, upload rate limit per client IP (behind nginx, the address nginx reports), file names sanitised and never used as paths (stored as `<uuid>.<ext>` under the storage root; downloads are checked to stay inside it).
- Parsers are hardened: decompression-bomb limit for images, zip-size check for XLSX, page limit for PDFs, encrypted PDFs rejected.
- Only the ORM issues SQL (parameterised); sort fields are allow-listed.
- Security headers (`nosniff`, `DENY` framing, no referrer, strict CSP on API responses); CORS restricted to configured origins; unhandled errors return a generic 500 without stack traces.
- The Gemini key is sent in a header, never in a URL, and is read from the environment.
- Containers run as a non-root user.

## Scaling and reliability

- API replicas are stateless; workers scale horizontally; the database is the only shared state.
- Throughput measured on one worker thread: 42 digital pages/s and about 2 s per scanned page (see EVALUATION.md). OCR dominates, so OCR capacity scales linearly with worker processes and CPU cores.
- Retries: up to 3 attempts for transient errors; permanent errors (corrupted, encrypted, unsupported) fail immediately with the reason; stale `running` jobs are re-queued after 30 minutes; `POST /api/jobs/reprocess-failed` re-queues every failed document.
- Every stage writes a `processing_events` row with duration and outcome, which is the processing history shown in the UI.
