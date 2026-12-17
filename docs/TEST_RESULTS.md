# Automated test results

Command: `cd backend && pytest -v` (also saved as JUnit XML in [test-results.xml](test-results.xml)).

Run on 2026-12-17, Windows 11, Python 3.13.7, SQLite, hashing embedder (no model download needed for tests).

**Result: 97 passed in 46.60s**

| Module | Area | Tests |
|---|---|---|
| test_processing | Document processing, OCR, images, spreadsheets, corrupted files | 23 passed |
| test_extraction | Rule extraction, segmentation, spreadsheet mapping, Gemini client (mocked HTTP), grounding, fallback | 35 passed |
| test_validation | Validation rules, duplicates, cross-source verification | 12 passed |
| test_api | REST API end to end, corrections, search, retries, security | 21 passed |
| test_queue | Job queue: claiming, heartbeats, retries, stale locks, concurrency | 6 passed |

## Full list

```
tests/test_api.py::test_a_valid_invoice_cannot_be_approved PASSED
tests/test_api.py::test_api_key_required_when_configured PASSED
tests/test_api.py::test_approval_ends_when_something_new_is_found PASSED
tests/test_api.py::test_correction_input_is_validated PASSED
tests/test_api.py::test_delete_document PASSED
tests/test_api.py::test_failed_job_and_reprocess PASSED
tests/test_api.py::test_filename_is_sanitised_and_stored_safely PASSED
tests/test_api.py::test_filters PASSED
tests/test_api.py::test_health PASSED
tests/test_api.py::test_manual_correction_is_audited_and_revalidated PASSED
tests/test_api.py::test_rejecting_the_extra_copy_clears_the_original PASSED
tests/test_api.py::test_reviewer_can_approve_and_reopen PASSED
tests/test_api.py::test_search[hybrid] PASSED
tests/test_api.py::test_search[keyword] PASSED
tests/test_api.py::test_search[semantic] PASSED
tests/test_api.py::test_security_headers_and_404 PASSED
tests/test_api.py::test_spreadsheet_upload_cross_verifies_pdf PASSED
tests/test_api.py::test_transient_errors_are_retried PASSED
tests/test_api.py::test_upload_limit_is_per_client_behind_the_proxy PASSED
tests/test_api.py::test_upload_process_and_read_results PASSED
tests/test_api.py::test_upload_size_limit PASSED
tests/test_extraction.py::test_ambiguous_date_disagreement_goes_to_review PASSED
tests/test_extraction.py::test_currency_detection PASSED
tests/test_extraction.py::test_daily_quota_is_not_retried PASSED
tests/test_extraction.py::test_day_month_order_is_taken_from_the_document PASSED
tests/test_extraction.py::test_due_date_is_not_the_invoice_date PASSED
tests/test_extraction.py::test_gemini_call_retries_then_parses PASSED
tests/test_extraction.py::test_gemini_client_error_is_not_retried PASSED
tests/test_extraction.py::test_grounding PASSED
tests/test_extraction.py::test_incomplete_llm_items_do_not_replace_items_that_add_up PASSED
tests/test_extraction.py::test_llm_failure_falls_back_to_rules PASSED
tests/test_extraction.py::test_merge_keeps_grounded_llm_values_and_drops_hallucinations PASSED
tests/test_extraction.py::test_merge_tolerates_non_numeric_confidence PASSED
tests/test_extraction.py::test_merge_without_rule_fallback_leaves_null PASSED
tests/test_extraction.py::test_missing_values_are_not_invented PASSED
tests/test_extraction.py::test_parse_amount[$ 99-99.0] PASSED
tests/test_extraction.py::test_parse_amount[(12.50)--12.5] PASSED
tests/test_extraction.py::test_parse_amount[-None] PASSED
tests/test_extraction.py::test_parse_amount[1,234.56-1234.56] PASSED
tests/test_extraction.py::test_parse_amount[1.234,56-1234.56] PASSED
tests/test_extraction.py::test_parse_amount[12-12.0] PASSED
tests/test_extraction.py::test_parse_amount[EUR 1 200,00-1200.0] PASSED
tests/test_extraction.py::test_parse_amount[abc-None] PASSED
tests/test_extraction.py::test_parse_date[03/15/2026-2026-03-15] PASSED
tests/test_extraction.py::test_parse_date[15/03/2026-2026-03-15] PASSED
tests/test_extraction.py::test_parse_date[2026-03-15-2026-03-15] PASSED
tests/test_extraction.py::test_parse_date[31/02/2026-None] PASSED
tests/test_extraction.py::test_parse_date[5 Feb 2026-2026-02-05] PASSED
tests/test_extraction.py::test_parse_date[March 4, 2026-2026-03-04] PASSED
tests/test_extraction.py::test_parse_date[not a date-None] PASSED
tests/test_extraction.py::test_rate_limit_waits_as_long_as_the_server_asks PASSED
tests/test_extraction.py::test_requests_are_spaced_to_the_quota PASSED
tests/test_extraction.py::test_rules_classic_layout PASSED
tests/test_extraction.py::test_rules_two_column_layout_and_eu_numbers PASSED
tests/test_extraction.py::test_segmentation_splits_invoices_and_joins_continuations PASSED
tests/test_extraction.py::test_spreadsheet_mapper_merges_sheets PASSED
tests/test_processing.py::test_corrupted_files_raise_processing_error[bad.pdf-data0-pdf] PASSED
tests/test_processing.py::test_corrupted_files_raise_processing_error[bad.png-data1-image] PASSED
tests/test_processing.py::test_corrupted_files_raise_processing_error[bad.xls-data3-xls] PASSED
tests/test_processing.py::test_corrupted_files_raise_processing_error[bad.xlsx-plain text pretending-xlsx] PASSED
tests/test_processing.py::test_corrupted_files_raise_processing_error[empty.csv--csv] PASSED
tests/test_processing.py::test_corrupted_files_raise_processing_error[mislabelled.pdf-\x89PNG\r\n\x1a\nnot a pdf-pdf] PASSED
tests/test_processing.py::test_csv_semicolon_and_cp1252 PASSED
tests/test_processing.py::test_digital_pdf_uses_text_layer PASSED
tests/test_processing.py::test_encrypted_pdf_rejected PASSED
tests/test_processing.py::test_errors_do_not_leak_server_paths PASSED
tests/test_processing.py::test_image_ocr[jpg-JPEG] PASSED
tests/test_processing.py::test_image_ocr[png-PNG] PASSED
tests/test_processing.py::test_image_ocr[tiff-TIFF] PASSED
tests/test_processing.py::test_layout_keeps_columns_apart PASSED
tests/test_processing.py::test_multiframe_tiff PASSED
tests/test_processing.py::test_multipage_pdf_progress PASSED
tests/test_processing.py::test_poor_quality_image_is_enhanced_and_read PASSED
tests/test_processing.py::test_scanned_pdf_falls_back_to_ocr PASSED
tests/test_processing.py::test_spreadsheet_with_only_empty_sheets PASSED
tests/test_processing.py::test_type_detection PASSED
tests/test_processing.py::test_xls PASSED
tests/test_processing.py::test_xlsx_multiple_sheets_and_header_detection PASSED
tests/test_processing.py::test_zip_that_is_not_a_workbook PASSED
tests/test_queue.py::test_a_job_is_claimed_once PASSED
tests/test_queue.py::test_concurrent_workers_never_double_claim PASSED
tests/test_queue.py::test_permanent_failure_is_not_retried PASSED
tests/test_queue.py::test_recovered_job_cannot_be_finished_by_the_old_worker PASSED
tests/test_queue.py::test_retry_until_max_attempts PASSED
tests/test_queue.py::test_stale_running_job_is_requeued PASSED
tests/test_validation.py::test_clean_invoice_has_no_issues PASSED
tests/test_validation.py::test_duplicate_and_cross_source_checks PASSED
tests/test_validation.py::test_invalid_numbers_and_dates PASSED
tests/test_validation.py::test_line_item_math PASSED
tests/test_validation.py::test_low_confidence_flag_and_correction_clears_it PASSED
tests/test_validation.py::test_missing_fields PASSED
tests/test_validation.py::test_rounded_unit_prices_are_accepted PASSED
tests/test_validation.py::test_rounding_tolerance PASSED
tests/test_validation.py::test_same_number_other_supplier_is_not_a_duplicate PASSED
tests/test_validation.py::test_small_errors_on_large_amounts_are_caught PASSED
tests/test_validation.py::test_subtotal_vs_line_items PASSED
tests/test_validation.py::test_total_mismatch PASSED
```
