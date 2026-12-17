# Document Intelligence System

Upload invoices and financial documents (PDF, scanned PDF, JPG, PNG, TIFF, XLSX, XLS, CSV). The system extracts the text (OCR where needed), pulls out structured invoice data, validates it, cross-checks it against other documents (PDF to PDF and PDF to Excel), and makes everything searchable through a REST API and a React web interface.

- **Processing:** digital and scanned PDFs (multi-page, 1,000+ pages, many invoices per file), images with clean-up for poor quality, every sheet of XLSX/XLS/CSV, and clean failure on corrupted files.
- **Extraction:** invoice number, date, supplier, customer, subtotal, tax, total, currency and line items as JSON, with a confidence per field. A rule-based extractor always runs; Gemini is added when an API key is set, and every value Gemini returns must be found in the document text, so no values are invented.
- **Validation:** missing fields, invalid numbers and dates, line-item and total arithmetic, duplicates, and conflicts between sources. Anything doubtful goes to a manual review queue.
- **API:** uploads, processing status and progress, results, keyword filters, semantic and hybrid search, manual corrections with an audit trail, and reprocessing of failed jobs. Long work runs in background workers.
- **Frontend:** multi-file upload with live progress, document browser, processing history, invoice editor, review queue and search.
- **Testing:** 97 automated tests plus an evaluation over a labelled dataset of 402 invoices, with measured accuracy and timings.

| Document | Contents |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Architecture diagram, processing flow, design decisions, security, scaling |
| [docs/DATABASE.md](docs/DATABASE.md) | Database schema (ER diagram) and indexes |
| [docs/EVALUATION.md](docs/EVALUATION.md) | Evaluation report, rule-based extractor |
| [docs/EVALUATION_GEMINI.md](docs/EVALUATION_GEMINI.md) | Evaluation report, rules + Gemini |
| [docs/TEST_RESULTS.md](docs/TEST_RESULTS.md) | Automated test results |
| [docs/AI_DISCLOSURE.md](docs/AI_DISCLOSURE.md) | AI prompts and disclosure of AI-assisted development |
| [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md) | Demo script for the application walkthrough |

## Architecture at a glance

```mermaid
flowchart LR
    UI[React UI] -->|REST| API[FastAPI]
    API -->|files| FS[(Storage)]
    API -->|documents, jobs| DB[(PostgreSQL / SQLite)]
    W[Workers] -->|claim jobs| DB
    W --> L[Load: PyMuPDF · RapidOCR · pandas]
    L --> S[Split into invoices]
    S --> E[Extract: rules + Gemini, grounded]
    E --> V[Validate + cross-check]
    V --> I[Index: embeddings]
    I --> DB
```

Details and the reasoning behind each choice are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Quick start (local)

Requirements: Python 3.12+ and Node 20+. Nothing else is needed: OCR runs on ONNX Runtime (no Tesseract install), and SQLite is used unless `DATABASE_URL` points at PostgreSQL. The OCR and embedding models (about 100 MB) download on first use.

```bash
# backend
python -m venv .venv
.venv/Scripts/activate            # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r backend/requirements-dev.txt
cp .env.example .env              # optional: add GEMINI_API_KEY
cd backend
uvicorn app.main:app --port 8000  # API + embedded background workers
```

```bash
# frontend (second terminal)
cd frontend
npm install
npm run dev                       # http://localhost:5173 (proxies /api to :8000)
```

Open http://localhost:5173 and upload the files in `data/samples/`. The API documentation is at http://localhost:8000/docs.

### Enable Gemini extraction

Put your key in `.env`:

```
GEMINI_API_KEY=your-key
GEMINI_MODEL=gemini-3.5-flash-lite
GEMINI_RPM=15
```

With a key set, `EXTRACTOR=auto` runs the rule extractor and Gemini on every invoice and merges the results through the grounding check. Without a key, the rule extractor runs alone. If Gemini is unavailable (quota or network), that invoice falls back to rules and a warning is recorded.

The free tier allows 15 requests per minute for this model. Requests are spaced to stay under `GEMINI_RPM`, which applies to each process, so with two worker containers set it to 7. Text extracted from each PDF or image invoice is sent to the Gemini API; spreadsheets are mapped locally. Set `EXTRACTOR=rules` to keep everything on the machine.

## Run with Docker (PostgreSQL, separate workers)

```bash
cp .env.example .env              # set POSTGRES_PASSWORD, optionally GEMINI_API_KEY and API_KEY
docker compose up --build
```

- Web UI: http://localhost:8080
- API: http://localhost:8000 (bound to localhost; `/docs` has the interactive documentation)
- Database: `localhost:5433`, database and user `docintel`, password from `POSTGRES_PASSWORD` (for pgAdmin or psql)

Services: `db` (PostgreSQL 16), `api` (FastAPI), `worker` (2 replicas × 2 threads; scale with `docker compose up --scale worker=6`) and `web` (nginx serving the built UI and proxying `/api`). The OCR and embedding models are baked into the image at build time.

## Configuration

All settings are environment variables (see [.env.example](.env.example)).

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | empty | Enables Gemini extraction |
| `GEMINI_MODEL` / `GEMINI_RPM` | `gemini-3.5-flash-lite` / 15 | Model, and requests per minute per process (0 = unlimited) |
| `EXTRACTOR` | `auto` | `auto`, `rules` or `llm` |
| `DATE_ORDER` | `MDY` | How to read a date such as 03/06/2026 when nothing else in the document settles it: `MDY` or `DMY` |
| `TRUST_PROXY_HEADERS` | false (true in Docker) | Read the client address from `X-Real-IP` for the upload rate limit; enable only behind your own proxy |
| `DATABASE_URL` | SQLite in `data/` | e.g. `postgresql+psycopg://user:pass@host/db` |
| `API_KEY` | empty | When set, all `/api` routes except health need the `X-API-Key` header (set `VITE_API_KEY` for the UI) |
| `MAX_UPLOAD_MB` | 200 | Per-file upload limit |
| `EMBEDDED_WORKER` / `WORKER_THREADS` | true / 2 | Workers inside the API process; set false and run `python -m app.worker` to scale separately |
| `EMBEDDING_PROVIDER` | `fastembed` | `fastembed` (bge-small) or `hash` (no model download) |
| `CORS_ORIGINS` | localhost:5173 | Allowed browser origins |

## REST API

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/documents` | Upload one or more files (`files` multipart field). Returns accepted documents and rejected files with reasons. Processing is queued. |
| GET | `/api/documents` | List documents (`status`, `file_type`, `q`, `limit`, `offset`) |
| GET | `/api/documents/{id}` | Document with invoices, validation issues, processing history and jobs |
| GET | `/api/documents/{id}/status` | Status and page progress |
| GET | `/api/documents/{id}/pages` | Extracted text per page or sheet (method, OCR confidence) |
| GET | `/api/documents/{id}/file` | Original file |
| POST | `/api/documents/{id}/reprocess` | Re-run the pipeline |
| DELETE | `/api/documents/{id}` | Delete the document, its data and the stored file |
| POST | `/api/jobs/reprocess-failed` | Re-queue every failed document |
| GET | `/api/jobs` | Job list (`status`) |
| GET | `/api/invoices` | Keyword filtering: `q`, `status`, `supplier`, `customer`, `currency`, `issue_code`, `date_from`, `date_to`, `min_total`, `max_total`, `document_id`, `sort`, paging |
| GET | `/api/invoices/{id}` | Structured invoice JSON with issues |
| PATCH | `/api/invoices/{id}` | Manual correction of any field or the line items; audited, then re-validated |
| POST | `/api/invoices/{id}/approve` | Accept a flagged invoice as it is |
| POST | `/api/invoices/{id}/reject` | Mark a flagged invoice as not to be used |
| POST | `/api/invoices/{id}/reopen` | Undo an approval or rejection |
| GET | `/api/invoices/{id}/corrections` | Review history: corrections, approvals, rejections and reopenings |
| POST | `/api/invoices/{id}/revalidate` | Run validation again |
| GET | `/api/search` | `q`, `mode` = `keyword`, `semantic` or `hybrid` |
| GET | `/api/stats` | Counts by status and issue type, queue depth, average processing time |
| GET | `/api/health` | Liveness and active extractor |

Example: extracted invoice JSON

```json
{
  "invoice_number": "NW/2026/0004",
  "invoice_date": "2026-09-18",
  "supplier_name": "Atlas Industrial Parts",
  "customer_name": "Harbor Construction LLC",
  "subtotal": 2833.93, "tax": 283.39, "total": 3142.32, "currency": "EUR",
  "line_items": [{"description": "USB-C docking station", "quantity": 12, "unit_price": 99.33, "amount": 1191.96, "confidence": 0.9}],
  "confidence": {"invoice_number": 0.95, "invoice_date": 0.92, "total": 0.92},
  "extraction_method": "rules",
  "status": "needs_review",
  "issues": [{"code": "TOTAL_MISMATCH", "severity": "error", "field": "total",
              "message": "Subtotal 2833.93 + tax 283.39 = 3117.32, but the total is 3142.32"}]
}
```

## Validation rules

| Code | Severity | Rule |
|---|---|---|
| `MISSING_FIELD` | error (number, total) / warning (others) | A required field was not found |
| `INVALID_NUMBER` | error | Negative amount, or tax larger than the total |
| `INVALID_DATE` | error | Unparseable date or a date in the future |
| `LINE_ITEM_MATH` | warning | quantity × unit price ≠ line amount |
| `SUBTOTAL_MISMATCH` | error | Sum of line items ≠ subtotal |
| `TOTAL_MISMATCH` | error | subtotal + tax ≠ total |
| `LOW_CONFIDENCE` | warning | A field was read with confidence below 0.6 |
| `DUPLICATE_INVOICE` | warning | The same invoice (same supplier and number) appears in another document |
| `CROSS_SOURCE_MISMATCH` | error | The same invoice in another source (PDF or spreadsheet) has different values |
| `CROSS_VERIFIED` | info | The invoice matches its record in another source |

Any error or warning sends the invoice to the review queue. Amounts are compared with a 0.02 tolerance for rounding, slightly more where a printed unit price or several lines are themselves rounded.

A reviewer compares a flagged invoice with the original file and corrects the values, which runs the checks again, approves it as it is, or rejects it (for example the extra copy of a duplicate, which also clears the warning on the original). Every decision is recorded in the review history and can be undone. An approval ends by itself if a later check finds something new.

## Tests and evaluation

```bash
cd backend
pytest -q                                   # 97 tests
python scripts/generate_dataset.py          # labelled dataset -> data/eval (deterministic, seed 42)
python scripts/evaluate.py                  # -> docs/EVALUATION.md + docs/eval_results.json
python scripts/evaluate.py --extractor llm --skip-bulk --name GEMINI  # with Gemini -> docs/EVALUATION_GEMINI.md
```

The tests cover document processing, OCR (including degraded images, multi-frame TIFF and encrypted PDFs), spreadsheet parsing, extraction (rules, segmentation, spreadsheet mapping, Gemini calls against a mocked HTTP transport, grounding), every validation rule, the API end to end, the job queue (exclusive claiming under concurrency, heartbeats, retries, stale-lock recovery) and failure scenarios.

### Measured results

One worker thread on a 12-core Windows laptop. Full reports: [rules only](docs/EVALUATION.md) and [rules + Gemini](docs/EVALUATION_GEMINI.md). The Gemini run leaves out the two bulk PDFs (320 invoices) to stay within the free-tier quota.

| Metric | Rules only | Rules + Gemini |
|---|---|---|
| Files / labelled invoices | 59 / 402 | 57 / 82 |
| Document success rate (valid files) | 100% | 100% |
| Corrupted files failed cleanly with a reason | 4 / 4 | 4 / 4 |
| Field accuracy, all invoices | 98.88% | 100% |
| **Field accuracy on a held-out layout** (not used for tuning) | **62.5%** | **100%** |
| Absent values left null (no invented values) | 100% | 100% |
| Line items precision / recall | 99.21% / 99.06% | 99.0% / 98.03% |
| Injected defects caught by validation | 100% | 100% |
| Clean invoices sent to review (false alarms) | 10.18% | 12.33% |
| Processing time per file, median / p95 | 0.48 s / 2.55 s | 5.88 s / 13.67 s (includes quota waits and retries) |

Throughput without Gemini: a 300-page digital PDF in 8.1 s (37.1 pages/s), scanned pages at 2.18 s each. Search finds a relevant invoice in the top 5 for every test query in all three modes.

Gemini was temporarily unavailable for 2 of the 59 PDF and image invoices in this run. The rule extractor handled them, as designed.

How far to trust these figures: the dataset is synthetic (fixed seed, reproducible), so real supplier documents will vary more. The first Gemini run scored 98.93% on fields and 87% on line items; its errors led to two fixes that were then confirmed on the same dataset, so the Gemini figures on the familiar layouts are optimistic. The held-out layout was already at 100% in that first run.

## Project structure

```
backend/
  app/
    main.py              FastAPI app, middleware, health and stats
    config.py            settings (environment variables)
    models.py, db.py     SQLAlchemy schema and sessions
    api/                 documents, jobs, invoices, search routes
    processing/          file detection, PDF, OCR, images, spreadsheets, layout rebuild
    extraction/          rules, Gemini client, grounding/merge, segmentation, spreadsheet mapping
    validation/          validation rules, duplicates, cross-source checks
    search/              embeddings, keyword / semantic / hybrid search
    worker/              job queue, pipeline, worker pool (python -m app.worker)
  tests/                 pytest suite
  scripts/               dataset generator, evaluator
frontend/                React + Vite + TypeScript UI, nginx Dockerfile
data/samples/            demo files covering every format and failure case
docs/                    architecture, schema, evaluation, test results, walkthrough
docker-compose.yml       PostgreSQL + API + workers + web
```
