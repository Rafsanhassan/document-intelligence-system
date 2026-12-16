# Evaluation report

Measured on 2026-12-16T09:27:18+00:00 (Windows-11-10.0.26300-SP0, 12 logical CPUs, Python 3.13.7).
Extractor: **gemini + rules**. Every number below was produced by `python scripts/evaluate.py`; nothing is estimated.

## Dataset

A labelled dataset produced by `scripts/generate_dataset.py` (seed 42): 57 files and 82 labelled invoices across digital PDFs (3 layouts), scanned PDFs, PNG/JPG/TIFF photos at light, medium and heavy degradation (blur, noise, rotation, JPEG artefacts), a 10-invoice PDF with multi-page invoices, XLSX (register + line-item sheets, and a form layout), XLS (one row per line item), a semicolon CSV with decimal commas, and a held-out layout, plus 4 corrupted files. Labels are the values printed on each document; defects were injected on purpose (wrong totals, a missing date, a resubmitted duplicate, register entries that conflict with the PDF) to measure validation.

The documents are synthetic, so these numbers describe these layouts and degradation levels. Real supplier documents vary more.

## Headline metrics

| Metric | Value |
|---|---|
| Model | gemini-3.5-flash-lite |
| Invoices by extraction method (hybrid = Gemini + rules; rules = Gemini unavailable) | 59 hybrid, 23 spreadsheet |
| Gemini response time, median (ms) | 1898 |
| Document success rate (valid files processed) | 100.0% |
| Document failure rate (valid files) | 0.0% |
| Corrupted files failed cleanly with a reason | 4/4 |
| Invoices found (incl. splitting multi-invoice PDFs) | 100.0% |
| Field-level extraction accuracy (8 header fields) | 100.0% |
| Invoices with all 8 fields correct | 100.0% |
| Absent values correctly left null (no invented values) | 100.0% |
| Line items precision | 99.0% |
| Line items recall | 98.03% |
| Injected defects caught by validation | 100.0% |
| Clean invoices sent to review (false-alarm rate) | 12.33% |
| Processing time per file, mean (ms) | 5031 |
| Processing time per file, median (ms) | 4293 |
| Processing time per file, p95 (ms) | 6668 |

## Accuracy by field

| Field | Accuracy |
|---|---|
| invoice_number | 100.0% |
| invoice_date | 100.0% |
| supplier_name | 100.0% |
| customer_name | 100.0% |
| subtotal | 100.0% |
| tax | 100.0% |
| total | 100.0% |
| currency | 100.0% |

## Accuracy by source type

| Source | Field accuracy | Mean processing time (ms) |
|---|---|---|
| digital_pdf | 100.0% | 4392 |
| heldout_layout_digital | 100.0% | 4831 |
| heldout_layout_scanned | 100.0% | 4880 |
| image_heavy | 100.0% | 4191 |
| image_light | 100.0% | 4163 |
| image_medium | 100.0% | 5288 |
| multi_invoice_pdf | 100.0% | 43792 |
| scanned_pdf | 100.0% | 4287 |
| spreadsheet_csv | 100.0% | 122 |
| spreadsheet_xls | 100.0% | 113 |
| spreadsheet_xlsx | 100.0% | 399 |
| spreadsheet_xlsx_form | 100.0% | 2908 |

### How to read these numbers

Processing times include waiting for the Gemini requests-per-minute quota, so they do not measure speed. The two bulk PDFs (320 invoices) are left out to stay within the free-tier quota.

**Held-out layout.** Gemini read the unfamiliar layout correctly in the first run on this dataset (2026-12-16), before any change was made in response to its output. The rule extractor alone scores 62.5% on it.

**Improvements made after the first run.** That run scored 98.93% on header fields (91.46% of invoices fully correct) and 87.13% / 86.84% on line-item precision / recall. Its errors led to two changes: the day/month order of an ambiguous date now comes from the document or the `DATE_ORDER` setting instead of the model, and of the two line-item lists the one that adds up to the printed subtotal is kept. Because the same dataset was used to find and to confirm these changes, the gain on the familiar layouts is an optimistic estimate.

**Ambiguous dates.** This dataset prints numeric dates month first, which matches the default `DATE_ORDER=MDY`. For day-first documents set `DATE_ORDER=DMY`.

## Search

| Mode | Queries | Hit in top 5 | Mean latency (ms) |
|---|---|---|---|
| keyword | 25 | 100.0% | 5.6 |
| semantic | 25 | 100.0% | 12.5 |
| hybrid | 25 | 100.0% | 13.6 |

Keyword queries use the invoice number; semantic and hybrid queries use a description such as "<supplier> invoice for <customer>" (a hit is the right invoice or the right supplier in the top 5).

## Sample extraction errors

No header-field errors in this run.

## Per-file results

| File | Status | Pages (OCR) | Invoices found / expected | Time (ms) |
|---|---|---|---|---|
| digital_pdf/invoice_001.pdf | completed | 1 (0) | 1 / 1 | 3721 |
| digital_pdf/invoice_002.pdf | completed | 1 (0) | 1 / 1 | 6668 |
| digital_pdf/invoice_003.pdf | completed | 1 (0) | 1 / 1 | 5466 |
| digital_pdf/invoice_004.pdf | needs_review | 1 (0) | 1 / 1 | 3015 |
| digital_pdf/invoice_005.pdf | completed | 1 (0) | 1 / 1 | 4143 |
| digital_pdf/invoice_006.pdf | completed | 1 (0) | 1 / 1 | 4830 |
| digital_pdf/invoice_007.pdf | needs_review | 1 (0) | 1 / 1 | 4139 |
| digital_pdf/invoice_008.pdf | needs_review | 1 (0) | 1 / 1 | 4045 |
| digital_pdf/invoice_009.pdf | completed | 1 (0) | 1 / 1 | 3961 |
| digital_pdf/invoice_010.pdf | needs_review | 1 (0) | 1 / 1 | 4513 |
| digital_pdf/invoice_011.pdf | completed | 1 (0) | 1 / 1 | 5216 |
| digital_pdf/invoice_012.pdf | completed | 1 (0) | 1 / 1 | 3237 |
| digital_pdf/invoice_013.pdf | completed | 1 (0) | 1 / 1 | 4401 |
| digital_pdf/invoice_014.pdf | completed | 1 (0) | 1 / 1 | 4325 |
| digital_pdf/invoice_015.pdf | completed | 1 (0) | 1 / 1 | 4205 |
| scanned_pdf/scan_016.pdf | completed | 1 (1) | 1 / 1 | 4318 |
| scanned_pdf/scan_017.pdf | completed | 1 (1) | 1 / 1 | 4029 |
| scanned_pdf/scan_018.pdf | needs_review | 1 (1) | 1 / 1 | 4574 |
| scanned_pdf/scan_019.pdf | completed | 1 (1) | 1 / 1 | 4106 |
| scanned_pdf/scan_020.pdf | completed | 1 (1) | 1 / 1 | 4755 |
| scanned_pdf/scan_021.pdf | completed | 1 (1) | 1 / 1 | 4419 |
| scanned_pdf/scan_022.pdf | needs_review | 1 (1) | 1 / 1 | 4466 |
| scanned_pdf/scan_023.pdf | completed | 1 (1) | 1 / 1 | 3627 |
| image/photo_024_light.png | needs_review | 1 (1) | 1 / 1 | 4078 |
| image/photo_025_medium.jpg | completed | 1 (1) | 1 / 1 | 5876 |
| image/photo_026_heavy.tiff | completed | 1 (1) | 1 / 1 | 4130 |
| image/photo_027_light.png | needs_review | 1 (1) | 1 / 1 | 4448 |
| image/photo_028_medium.jpg | completed | 1 (1) | 1 / 1 | 8271 |
| image/photo_029_heavy.tiff | needs_review | 1 (1) | 1 / 1 | 4436 |
| image/photo_030_light.png | needs_review | 1 (1) | 1 / 1 | 4293 |
| image/photo_031_medium.jpg | completed | 1 (1) | 1 / 1 | 3881 |
| image/photo_032_heavy.tiff | completed | 1 (1) | 1 / 1 | 4007 |
| image/photo_033_medium.png | needs_review | 1 (1) | 1 / 1 | 4537 |
| image/photo_034_medium.jpg | completed | 1 (1) | 1 / 1 | 4986 |
| image/photo_035_medium.tiff | completed | 1 (1) | 1 / 1 | 4174 |
| image/resubmitted_copy.png | needs_review | 1 (1) | 1 / 1 | 3833 |
| multi_invoice/batch_10_invoices.pdf | needs_review | 11 (0) | 10 / 10 | 43792 |
| spreadsheet/ap_register.xlsx | needs_review | 3 (0) | 8 / 8 | 399 |
| spreadsheet/vendor_lines.xls | completed | 1 (0) | 5 / 5 | 113 |
| spreadsheet/erp_export.csv | needs_review | 1 (0) | 10 / 10 | 122 |
| spreadsheet/invoice_form.xlsx | completed | 1 (0) | 1 / 1 | 2908 |
| corrupted/truncated.pdf | failed | 0 (0) | 0 / 0 | None |
| corrupted/garbage.png | failed | 0 (0) | 0 / 0 | None |
| corrupted/not_really.xlsx | failed | 0 (0) | 0 / 0 | None |
| corrupted/broken.xls | failed | 0 (0) | 0 / 0 | None |
| heldout/heldout_382.pdf | completed | 1 (0) | 1 / 1 | 4093 |
| heldout/heldout_383.pdf | completed | 1 (0) | 1 / 1 | 4518 |
| heldout/heldout_384.pdf | completed | 1 (0) | 1 / 1 | 4124 |
| heldout/heldout_385.pdf | completed | 1 (0) | 1 / 1 | 4165 |
| heldout/heldout_386.pdf | completed | 1 (0) | 1 / 1 | 5234 |
| heldout/heldout_387.pdf | completed | 1 (0) | 1 / 1 | 2924 |
| heldout/heldout_388.pdf | completed | 1 (0) | 1 / 1 | 5319 |
| heldout/heldout_389.pdf | completed | 1 (0) | 1 / 1 | 8268 |
| heldout/heldout_scan_390.png | completed | 1 (1) | 1 / 1 | 4308 |
| heldout/heldout_scan_391.png | completed | 1 (1) | 1 / 1 | 5374 |
| heldout/heldout_scan_392.png | completed | 1 (1) | 1 / 1 | 5651 |
| heldout/heldout_scan_393.png | completed | 1 (1) | 1 / 1 | 4188 |
