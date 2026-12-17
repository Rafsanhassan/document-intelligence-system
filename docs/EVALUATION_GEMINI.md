# Evaluation report

Measured on 2026-12-17T09:59:04+00:00 (Windows-11-10.0.26300-SP0, 12 logical CPUs, Python 3.13.7).
Extractor: **gemini + rules**. Every number below was produced by `python scripts/evaluate.py`; nothing is estimated.

## Dataset

A labelled dataset produced by `scripts/generate_dataset.py` (seed 42): 57 files and 82 labelled invoices across digital PDFs (3 layouts), scanned PDFs, PNG/JPG/TIFF photos at light, medium and heavy degradation (blur, noise, rotation, JPEG artefacts), a 10-invoice PDF with multi-page invoices, XLSX (register + line-item sheets, and a form layout), XLS (one row per line item), a semicolon CSV with decimal commas, and a held-out layout, plus 4 corrupted files. Labels are the values printed on each document; defects were injected on purpose (wrong totals, a missing date, a resubmitted duplicate, register entries that conflict with the PDF) to measure validation.

The documents are synthetic, so these numbers describe these layouts and degradation levels. Real supplier documents vary more.

## Headline metrics

| Metric | Value |
|---|---|
| Model | gemini-3.5-flash-lite |
| Invoices by extraction method (hybrid = Gemini + rules; rules = Gemini unavailable) | 57 hybrid, 2 rules, 23 spreadsheet |
| Gemini response time, median (ms) | 2079 |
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
| Processing time per file, mean (ms) | 8456 |
| Processing time per file, median (ms) | 5880 |
| Processing time per file, p95 (ms) | 13670 |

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
| digital_pdf | 100.0% | 5271 |
| heldout_layout_digital | 100.0% | 6902 |
| heldout_layout_scanned | 100.0% | 10894 |
| image_heavy | 100.0% | 8423 |
| image_light | 100.0% | 8117 |
| image_medium | 100.0% | 7541 |
| multi_invoice_pdf | 100.0% | 84491 |
| scanned_pdf | 100.0% | 9164 |
| spreadsheet_csv | 100.0% | 101 |
| spreadsheet_xls | 100.0% | 92 |
| spreadsheet_xlsx | 100.0% | 523 |
| spreadsheet_xlsx_form | 100.0% | 8792 |

### How to read these numbers

Processing times include waiting for the Gemini requests-per-minute quota, so they do not measure speed. The two bulk PDFs (320 invoices) are left out to stay within the free-tier quota.

**Held-out layout.** Gemini read the unfamiliar layout correctly in the first run on this dataset (2026-12-16), before any change was made in response to its output. The rule extractor alone scores 62.5% on it.

**Improvements made after the first run.** That run scored 98.93% on header fields (91.46% of invoices fully correct) and 87.13% / 86.84% on line-item precision / recall. Its errors led to two changes: the day/month order of an ambiguous date now comes from the document or the `DATE_ORDER` setting instead of the model, and of the two line-item lists the one that adds up to the printed subtotal is kept. Because the same dataset was used to find and to confirm these changes, the gain on the familiar layouts is an optimistic estimate.

**Ambiguous dates.** This dataset prints numeric dates month first, which matches the default `DATE_ORDER=MDY`. For day-first documents set `DATE_ORDER=DMY`.

## Search

| Mode | Queries | Hit in top 5 | Mean latency (ms) |
|---|---|---|---|
| keyword | 25 | 100.0% | 7.6 |
| semantic | 25 | 100.0% | 13.9 |
| hybrid | 25 | 100.0% | 14.0 |

Keyword queries use the invoice number; semantic and hybrid queries use a description such as "<supplier> invoice for <customer>" (a hit is the right invoice or the right supplier in the top 5).

## Sample extraction errors

No header-field errors in this run.

## Per-file results

| File | Status | Pages (OCR) | Invoices found / expected | Time (ms) |
|---|---|---|---|---|
| digital_pdf/invoice_001.pdf | completed | 1 (0) | 1 / 1 | 2524 |
| digital_pdf/invoice_002.pdf | completed | 1 (0) | 1 / 1 | 12598 |
| digital_pdf/invoice_003.pdf | completed | 1 (0) | 1 / 1 | 5781 |
| digital_pdf/invoice_004.pdf | needs_review | 1 (0) | 1 / 1 | 7090 |
| digital_pdf/invoice_005.pdf | completed | 1 (0) | 1 / 1 | 6127 |
| digital_pdf/invoice_006.pdf | completed | 1 (0) | 1 / 1 | 4681 |
| digital_pdf/invoice_007.pdf | needs_review | 1 (0) | 1 / 1 | 4168 |
| digital_pdf/invoice_008.pdf | needs_review | 1 (0) | 1 / 1 | 5463 |
| digital_pdf/invoice_009.pdf | completed | 1 (0) | 1 / 1 | 3835 |
| digital_pdf/invoice_010.pdf | needs_review | 1 (0) | 1 / 1 | 3906 |
| digital_pdf/invoice_011.pdf | completed | 1 (0) | 1 / 1 | 4270 |
| digital_pdf/invoice_012.pdf | completed | 1 (0) | 1 / 1 | 4241 |
| digital_pdf/invoice_013.pdf | completed | 1 (0) | 1 / 1 | 3855 |
| digital_pdf/invoice_014.pdf | completed | 1 (0) | 1 / 1 | 5324 |
| digital_pdf/invoice_015.pdf | completed | 1 (0) | 1 / 1 | 5206 |
| scanned_pdf/scan_016.pdf | completed | 1 (1) | 1 / 1 | 7208 |
| scanned_pdf/scan_017.pdf | completed | 1 (1) | 1 / 1 | 8192 |
| scanned_pdf/scan_018.pdf | needs_review | 1 (1) | 1 / 1 | 4918 |
| scanned_pdf/scan_019.pdf | completed | 1 (1) | 1 / 1 | 8442 |
| scanned_pdf/scan_020.pdf | completed | 1 (1) | 1 / 1 | 4763 |
| scanned_pdf/scan_021.pdf | completed | 1 (1) | 1 / 1 | 19065 |
| scanned_pdf/scan_022.pdf | needs_review | 1 (1) | 1 / 1 | 13670 |
| scanned_pdf/scan_023.pdf | completed | 1 (1) | 1 / 1 | 7056 |
| image/photo_024_light.png | needs_review | 1 (1) | 1 / 1 | 8016 |
| image/photo_025_medium.jpg | completed | 1 (1) | 1 / 1 | 4863 |
| image/photo_026_heavy.tiff | completed | 1 (1) | 1 / 1 | 4474 |
| image/photo_027_light.png | needs_review | 1 (1) | 1 / 1 | 10366 |
| image/photo_028_medium.jpg | completed | 1 (1) | 1 / 1 | 4595 |
| image/photo_029_heavy.tiff | needs_review | 1 (1) | 1 / 1 | 8042 |
| image/photo_030_light.png | needs_review | 1 (1) | 1 / 1 | 9441 |
| image/photo_031_medium.jpg | completed | 1 (1) | 1 / 1 | 6783 |
| image/photo_032_heavy.tiff | completed | 1 (1) | 1 / 1 | 12752 |
| image/photo_033_medium.png | needs_review | 1 (1) | 1 / 1 | 7931 |
| image/photo_034_medium.jpg | completed | 1 (1) | 1 / 1 | 8617 |
| image/photo_035_medium.tiff | completed | 1 (1) | 1 / 1 | 12457 |
| image/resubmitted_copy.png | needs_review | 1 (1) | 1 / 1 | 4646 |
| multi_invoice/batch_10_invoices.pdf | needs_review | 11 (0) | 10 / 10 | 84491 |
| spreadsheet/ap_register.xlsx | needs_review | 3 (0) | 8 / 8 | 523 |
| spreadsheet/vendor_lines.xls | completed | 1 (0) | 5 / 5 | 92 |
| spreadsheet/erp_export.csv | needs_review | 1 (0) | 10 / 10 | 101 |
| spreadsheet/invoice_form.xlsx | completed | 1 (0) | 1 / 1 | 8792 |
| corrupted/truncated.pdf | failed | 0 (0) | 0 / 0 | None |
| corrupted/garbage.png | failed | 0 (0) | 0 / 0 | None |
| corrupted/not_really.xlsx | failed | 0 (0) | 0 / 0 | None |
| corrupted/broken.xls | failed | 0 (0) | 0 / 0 | None |
| heldout/heldout_382.pdf | completed | 1 (0) | 1 / 1 | 5309 |
| heldout/heldout_383.pdf | completed | 1 (0) | 1 / 1 | 1918 |
| heldout/heldout_384.pdf | completed | 1 (0) | 1 / 1 | 13367 |
| heldout/heldout_385.pdf | completed | 1 (0) | 1 / 1 | 5880 |
| heldout/heldout_386.pdf | completed | 1 (0) | 1 / 1 | 9572 |
| heldout/heldout_387.pdf | completed | 1 (0) | 1 / 1 | 1596 |
| heldout/heldout_388.pdf | completed | 1 (0) | 1 / 1 | 4502 |
| heldout/heldout_389.pdf | completed | 1 (0) | 1 / 1 | 13070 |
| heldout/heldout_scan_390.png | completed | 1 (1) | 1 / 1 | 4078 |
| heldout/heldout_scan_391.png | completed | 1 (1) | 1 / 1 | 17342 |
| heldout/heldout_scan_392.png | completed | 1 (1) | 1 / 1 | 13457 |
| heldout/heldout_scan_393.png | completed | 1 (1) | 1 / 1 | 8698 |
