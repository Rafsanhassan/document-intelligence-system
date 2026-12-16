# Walkthrough script (about 6 minutes)

A step-by-step demo of the working application, in the order used for the recorded walkthrough. Every file used is in `data/samples/`.

## 0. Start (30 s)

```bash
docker compose up -d
```

Open http://localhost:8080. This runs PostgreSQL, the API, two worker containers and the web UI, with Gemini enabled through `GEMINI_API_KEY` in `.env`. Show `http://localhost:8000/docs` briefly: the REST API with upload, status, results, search, corrections and reprocessing endpoints.

## 1. Upload many formats at once (1 min)

On **Upload**, drag in all of `data/samples/`: digital PDFs, a scanned PDF, a JPG, a heavily degraded TIFF, a PNG resubmission, the 10-invoice PDF, an XLSX register, an XLS, a CSV, an XLSX form, a corrupted PDF and a PDF in an unfamiliar layout.

Point out: the upload progress bar, then each file's live processing status and page progress (work runs in background workers, so the UI never blocks). With the free Gemini tier the full set takes about two and a half minutes, so continue with the files that finish first.

## 2. Documents and processing history (1 min)

On **Documents**:
- `truncated.pdf` is **Failed** with a clear reason; nothing else was affected.
- `batch_10_invoices.pdf` produced 10 invoices from 11 pages (one invoice spans two pages).
- The scanned files show their OCR page count.

Open `photo_026_heavy.tiff`: the processing history (load, extract, validate, index with timings), the OCR text with its confidence, and the extracted invoice.

## 3. Validation and the review queue (1 min)

On **Review queue**: the stats tiles and issues by type. Filter by issue type:
- `TOTAL_MISMATCH` (`invoice_004.pdf`: subtotal + tax does not equal the printed total).
- `DUPLICATE_INVOICE` (`resubmitted_copy.png` is a photo of `invoice_001.pdf`).
- `CROSS_SOURCE_MISMATCH` (a spreadsheet record that disagrees with the PDF).

Then open `heldout_382.pdf`, a layout the rules were not written for. The rules alone leave its number, subtotal and total empty; with Gemini all fields are read and checked against the document text.

## 4. Inspect and correct (1 min)

Open the `invoice_004.pdf` invoice: confidence badge per field, the highlighted total, and the issue message with the arithmetic. Change the total to the correct value and save. The invoice is re-validated (status becomes **Validated**) and the change appears in the review history.

Then open `resubmitted_copy.png`, which is flagged as a duplicate. Press **Open original file** to compare it with `invoice_001.pdf`, then **Reject**: the extra copy leaves the review queue, the decision is recorded, and the original no longer needs review. **Approve as correct** is for a flagged invoice whose values are right.

## 5. Spreadsheet cross-verification (30 s)

Open an invoice from `ap_register.xlsx` whose number also appears in a PDF: it shows a `CROSS_VERIFIED` note linking to the PDF record (PDF to Excel verification). A register line whose total differs from the PDF shows `CROSS_SOURCE_MISMATCH` listing the conflicting fields.

## 6. Search (30 s)

On **Search**:
- keyword: an invoice number, such as `NW/2026/0004`
- semantic: `catering services for a hospitality company` (finds invoices by meaning, not exact words)
- hybrid: a supplier name

## 7. Reprocess failed jobs (15 s)

On **Documents**, click **Retry all failed**: the corrupted file is re-queued, fails again with the same reason, and its job history shows each attempt.

## 8. Tests and evaluation (30 s)

```bash
cd backend && pytest -q                 # automated tests
python scripts/evaluate.py              # labelled-dataset evaluation -> docs/EVALUATION.md
```

Show `docs/EVALUATION.md` and `docs/EVALUATION_GEMINI.md`: measured field accuracy, processing time, success and failure rates, and the held-out layout at 62.5% with rules against 100% with Gemini.
