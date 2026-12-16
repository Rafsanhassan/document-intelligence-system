# Evaluation report

Measured on 2026-12-16T09:22:42+00:00 (Windows-11-10.0.26300-SP0, 12 logical CPUs, Python 3.13.7).
Extractor: **rules only**. Every number below was produced by `python scripts/evaluate.py`; nothing is estimated.

## Dataset

A labelled dataset produced by `scripts/generate_dataset.py` (seed 42): 59 files and 402 labelled invoices across digital PDFs (3 layouts), scanned PDFs, PNG/JPG/TIFF photos at light, medium and heavy degradation (blur, noise, rotation, JPEG artefacts), a 10-invoice PDF with multi-page invoices, XLSX (register + line-item sheets, and a form layout), XLS (one row per line item), a semicolon CSV with decimal commas, a held-out layout, a 300-page bulk PDF, a 20-page scanned bulk PDF, plus 4 corrupted files. Labels are the values printed on each document; defects were injected on purpose (wrong totals, a missing date, a resubmitted duplicate, register entries that conflict with the PDF) to measure validation.

The documents are synthetic, so these numbers describe these layouts and degradation levels. Real supplier documents vary more.

## Headline metrics

| Metric | Value |
|---|---|
| Document success rate (valid files processed) | 100.0% |
| Document failure rate (valid files) | 0.0% |
| Corrupted files failed cleanly with a reason | 4/4 |
| Invoices found (incl. splitting multi-invoice PDFs) | 100.0% |
| Field-level extraction accuracy (8 header fields) | 98.88% |
| Invoices with all 8 fields correct | 97.01% |
| Absent values correctly left null (no invented values) | 100.0% |
| Line items precision | 99.21% |
| Line items recall | 99.06% |
| Injected defects caught by validation | 100.0% |
| Clean invoices sent to review (false-alarm rate) | 10.18% |
| Processing time per file, mean (ms) | 1950 |
| Processing time per file, median (ms) | 489 |
| Processing time per file, p95 (ms) | 2806 |
| Bulk digital PDF | 300 pages in 8.1 s |
| Bulk digital PDF throughput (pages/s, one worker) | 37.1 |
| Scanned PDF OCR time (s/page, one worker) | 2.06 |

## Accuracy by field

| Field | Accuracy |
|---|---|
| invoice_number | 97.01% |
| invoice_date | 100.0% |
| supplier_name | 100.0% |
| customer_name | 100.0% |
| subtotal | 97.01% |
| tax | 100.0% |
| total | 97.01% |
| currency | 100.0% |

## Accuracy by source type

| Source | Field accuracy | Mean processing time (ms) |
|---|---|---|
| bulk_pdf | 100.0% | 8087 |
| bulk_scanned_pdf | 100.0% | 41166 |
| digital_pdf | 100.0% | 32 |
| heldout_layout_digital | 62.5% | 28 |
| heldout_layout_scanned | 62.5% | 2222 |
| image_heavy | 100.0% | 2037 |
| image_light | 100.0% | 2209 |
| image_medium | 100.0% | 2052 |
| multi_invoice_pdf | 100.0% | 489 |
| scanned_pdf | 100.0% | 2514 |
| spreadsheet_csv | 100.0% | 114 |
| spreadsheet_xls | 100.0% | 96 |
| spreadsheet_xlsx | 100.0% | 321 |
| spreadsheet_xlsx_form | 100.0% | 33 |

### Seen layouts vs a held-out layout

The rule extractor was written against the three generated layouts, so their near-100% scores show that the pipeline (OCR, segmentation, parsing, validation) works end to end, not that the rules generalise. The `heldout_layout_*` rows use a fourth layout that was added after the rules were written and was not used to tune them (labels such as "Reference", "Issued", "Seller"/"Buyer", "Amount excl. VAT", "To pay"). On it the rule extractor scores 62.5%: it finds the parties, date and currency, and leaves invoice number, subtotal and total empty (null) rather than guessing, so every one of those invoices goes to the review queue with `MISSING_FIELD` errors. Unseen layouts like this are what the Gemini path is for; the run with Gemini is in [EVALUATION_GEMINI.md](EVALUATION_GEMINI.md).

## Search

| Mode | Queries | Hit in top 5 | Mean latency (ms) |
|---|---|---|---|
| keyword | 30 | 100.0% | 7.5 |
| semantic | 30 | 100.0% | 13.5 |
| hybrid | 30 | 100.0% | 15.9 |

Keyword queries use the invoice number; semantic and hybrid queries use a description such as "<supplier> invoice for <customer>" (a hit is the right invoice or the right supplier in the top 5).

## Sample extraction errors

Up to 8 per field, to show where the extractor goes wrong.

**invoice_number**

- `heldout/heldout_382.pdf`: expected `NW/2026/0382`, got `None`
- `heldout/heldout_383.pdf`: expected `A52681`, got `None`
- `heldout/heldout_384.pdf`: expected `INV-2026384`, got `None`
- `heldout/heldout_385.pdf`: expected `NW/2026/0385`, got `None`
- `heldout/heldout_386.pdf`: expected `A52702`, got `None`
- `heldout/heldout_387.pdf`: expected `INV-2026387`, got `None`
- `heldout/heldout_388.pdf`: expected `NW/2026/0388`, got `None`
- `heldout/heldout_389.pdf`: expected `A52723`, got `None`

**subtotal**

- `heldout/heldout_382.pdf`: expected `10074.51`, got `None`
- `heldout/heldout_383.pdf`: expected `16915.13`, got `None`
- `heldout/heldout_384.pdf`: expected `7942.82`, got `None`
- `heldout/heldout_385.pdf`: expected `4589.08`, got `None`
- `heldout/heldout_386.pdf`: expected `608.76`, got `None`
- `heldout/heldout_387.pdf`: expected `177.6`, got `None`
- `heldout/heldout_388.pdf`: expected `6076.8`, got `None`
- `heldout/heldout_389.pdf`: expected `35693.65`, got `None`

**total**

- `heldout/heldout_382.pdf`: expected `11585.69`, got `None`
- `heldout/heldout_383.pdf`: expected `17760.89`, got `None`
- `heldout/heldout_384.pdf`: expected `8737.1`, got `None`
- `heldout/heldout_385.pdf`: expected `5047.99`, got `None`
- `heldout/heldout_386.pdf`: expected `669.64`, got `None`
- `heldout/heldout_387.pdf`: expected `213.12`, got `None`
- `heldout/heldout_388.pdf`: expected `6380.64`, got `None`
- `heldout/heldout_389.pdf`: expected `42832.38`, got `None`

## Per-file results

| File | Status | Pages (OCR) | Invoices found / expected | Time (ms) |
|---|---|---|---|---|
| digital_pdf/invoice_001.pdf | completed | 1 (0) | 1 / 1 | 54 |
| digital_pdf/invoice_002.pdf | completed | 1 (0) | 1 / 1 | 32 |
| digital_pdf/invoice_003.pdf | completed | 1 (0) | 1 / 1 | 34 |
| digital_pdf/invoice_004.pdf | needs_review | 1 (0) | 1 / 1 | 33 |
| digital_pdf/invoice_005.pdf | completed | 1 (0) | 1 / 1 | 29 |
| digital_pdf/invoice_006.pdf | completed | 1 (0) | 1 / 1 | 29 |
| digital_pdf/invoice_007.pdf | completed | 1 (0) | 1 / 1 | 30 |
| digital_pdf/invoice_008.pdf | needs_review | 1 (0) | 1 / 1 | 27 |
| digital_pdf/invoice_009.pdf | needs_review | 1 (0) | 1 / 1 | 33 |
| digital_pdf/invoice_010.pdf | completed | 1 (0) | 1 / 1 | 28 |
| digital_pdf/invoice_011.pdf | completed | 1 (0) | 1 / 1 | 30 |
| digital_pdf/invoice_012.pdf | needs_review | 1 (0) | 1 / 1 | 30 |
| digital_pdf/invoice_013.pdf | completed | 1 (0) | 1 / 1 | 27 |
| digital_pdf/invoice_014.pdf | completed | 1 (0) | 1 / 1 | 32 |
| digital_pdf/invoice_015.pdf | completed | 1 (0) | 1 / 1 | 29 |
| scanned_pdf/scan_016.pdf | completed | 1 (1) | 1 / 1 | 2888 |
| scanned_pdf/scan_017.pdf | completed | 1 (1) | 1 / 1 | 2137 |
| scanned_pdf/scan_018.pdf | needs_review | 1 (1) | 1 / 1 | 2806 |
| scanned_pdf/scan_019.pdf | completed | 1 (1) | 1 / 1 | 2536 |
| scanned_pdf/scan_020.pdf | completed | 1 (1) | 1 / 1 | 2538 |
| scanned_pdf/scan_021.pdf | completed | 1 (1) | 1 / 1 | 2441 |
| scanned_pdf/scan_022.pdf | needs_review | 1 (1) | 1 / 1 | 2512 |
| scanned_pdf/scan_023.pdf | completed | 1 (1) | 1 / 1 | 2257 |
| image/photo_024_light.png | completed | 1 (1) | 1 / 1 | 2056 |
| image/photo_025_medium.jpg | completed | 1 (1) | 1 / 1 | 2053 |
| image/photo_026_heavy.tiff | completed | 1 (1) | 1 / 1 | 2039 |
| image/photo_027_light.png | completed | 1 (1) | 1 / 1 | 2274 |
| image/photo_028_medium.jpg | needs_review | 1 (1) | 1 / 1 | 2155 |
| image/photo_029_heavy.tiff | needs_review | 1 (1) | 1 / 1 | 2076 |
| image/photo_030_light.png | completed | 1 (1) | 1 / 1 | 2207 |
| image/photo_031_medium.jpg | completed | 1 (1) | 1 / 1 | 1878 |
| image/photo_032_heavy.tiff | completed | 1 (1) | 1 / 1 | 1997 |
| image/photo_033_medium.png | completed | 1 (1) | 1 / 1 | 1958 |
| image/photo_034_medium.jpg | needs_review | 1 (1) | 1 / 1 | 2188 |
| image/photo_035_medium.tiff | completed | 1 (1) | 1 / 1 | 2078 |
| image/resubmitted_copy.png | needs_review | 1 (1) | 1 / 1 | 2299 |
| multi_invoice/batch_10_invoices.pdf | completed | 11 (0) | 10 / 10 | 489 |
| spreadsheet/ap_register.xlsx | needs_review | 3 (0) | 8 / 8 | 321 |
| spreadsheet/vendor_lines.xls | completed | 1 (0) | 5 / 5 | 96 |
| spreadsheet/erp_export.csv | needs_review | 1 (0) | 10 / 10 | 114 |
| spreadsheet/invoice_form.xlsx | completed | 1 (0) | 1 / 1 | 33 |
| corrupted/truncated.pdf | failed | 0 (0) | 0 / 0 | None |
| corrupted/garbage.png | failed | 0 (0) | 0 / 0 | None |
| corrupted/not_really.xlsx | failed | 0 (0) | 0 / 0 | None |
| corrupted/broken.xls | failed | 0 (0) | 0 / 0 | None |
| bulk/bulk_300_pages.pdf | needs_review | 300 (0) | 300 / 300 | 8087 |
| bulk/bulk_scanned_20_pages.pdf | needs_review | 20 (20) | 20 / 20 | 41166 |
| heldout/heldout_382.pdf | needs_review | 1 (0) | 1 / 1 | 28 |
| heldout/heldout_383.pdf | needs_review | 1 (0) | 1 / 1 | 28 |
| heldout/heldout_384.pdf | needs_review | 1 (0) | 1 / 1 | 28 |
| heldout/heldout_385.pdf | needs_review | 1 (0) | 1 / 1 | 29 |
| heldout/heldout_386.pdf | needs_review | 1 (0) | 1 / 1 | 26 |
| heldout/heldout_387.pdf | needs_review | 1 (0) | 1 / 1 | 26 |
| heldout/heldout_388.pdf | needs_review | 1 (0) | 1 / 1 | 29 |
| heldout/heldout_389.pdf | needs_review | 1 (0) | 1 / 1 | 29 |
| heldout/heldout_scan_390.png | needs_review | 1 (1) | 1 / 1 | 2117 |
| heldout/heldout_scan_391.png | needs_review | 1 (1) | 1 / 1 | 2092 |
| heldout/heldout_scan_392.png | needs_review | 1 (1) | 1 / 1 | 2316 |
| heldout/heldout_scan_393.png | needs_review | 1 (1) | 1 / 1 | 2363 |
