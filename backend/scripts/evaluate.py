"""Run the full pipeline over the labelled dataset and measure it.

Files go through the real REST API (upload -> background job -> extraction -> validation -> index)
on a fresh database. Results are written to docs/eval_results.json and docs/EVALUATION.md.

    python scripts/evaluate.py [--data ../data/eval] [--extractor rules|llm|auto]
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import tempfile
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

HELDOUT_NOTE = """
### Seen layouts vs a held-out layout

The rule extractor was written against the three generated layouts, so their near-100% scores show that the pipeline (OCR, segmentation, parsing, validation) works end to end, not that the rules generalise. The `heldout_layout_*` rows use a fourth layout that was added after the rules were written and was not used to tune them (labels such as "Reference", "Issued", "Seller"/"Buyer", "Amount excl. VAT", "To pay"). On it the rule extractor scores 62.5%: it finds the parties, date and currency, and leaves invoice number, subtotal and total empty (null) rather than guessing, so every one of those invoices goes to the review queue with `MISSING_FIELD` errors. Unseen layouts like this are what the Gemini path is for; the run with Gemini is in [EVALUATION_GEMINI.md](EVALUATION_GEMINI.md).
"""

LLM_NOTE = """
### How to read these numbers

Processing times include waiting for the Gemini requests-per-minute quota, so they do not measure speed. The two bulk PDFs (320 invoices) are left out to stay within the free-tier quota.

**Held-out layout.** Gemini read the unfamiliar layout correctly in the first run on this dataset (2026-12-16), before any change was made in response to its output. The rule extractor alone scores 62.5% on it.

**Improvements made after the first run.** That run scored 98.93% on header fields (91.46% of invoices fully correct) and 87.13% / 86.84% on line-item precision / recall. Its errors led to two changes: the day/month order of an ambiguous date now comes from the document or the `DATE_ORDER` setting instead of the model, and of the two line-item lists the one that adds up to the printed subtotal is kept. Because the same dataset was used to find and to confirm these changes, the gain on the familiar layouts is an optimistic estimate.

**Ambiguous dates.** This dataset prints numeric dates month first, which matches the default `DATE_ORDER=MDY`. For day-first documents set `DATE_ORDER=DMY`.
"""

FIELDS = ["invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency"]


def norm(v):
    if v is None:
        return None
    if isinstance(v, float):
        return round(v, 2)
    import re

    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", str(v).lower())).strip()


def field_match(field, pred, gold) -> bool:
    if gold is None:
        return pred is None
    if pred is None:
        return False
    if field in ("subtotal", "tax", "total"):
        return abs(float(pred) - float(gold)) <= 0.011
    return norm(pred) == norm(gold)


def items_match(pred: list, gold: list) -> tuple[int, int, int]:
    """(true positives, predicted, gold): an item matches on amount and quantity."""
    used = set()
    tp = 0
    for g in gold:
        for j, p in enumerate(pred):
            if j in used or p.get("amount") is None:
                continue
            if abs(p["amount"] - g["amount"]) <= 0.011 and (p.get("quantity") is None or abs((p.get("quantity") or 0) - g["quantity"]) < 0.001):
                used.add(j)
                tp += 1
                break
    return tp, len(pred), len(gold)


def pct(a, b):
    return round(100.0 * a / b, 2) if b else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT.parent / "data" / "eval"))
    ap.add_argument("--extractor", default="rules")
    ap.add_argument("--out", default=str(ROOT.parent / "docs"))
    ap.add_argument("--skip-bulk", action="store_true", help="leave out the bulk PDFs (320 LLM calls)")
    ap.add_argument("--name", default="", help="suffix for the output files, e.g. GEMINI -> EVALUATION_GEMINI.md")
    ap.add_argument("--rpm", default="14", help="Gemini requests per minute")
    args = ap.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="docintel_eval_"))
    os.environ.update({
        "DATABASE_URL": f"sqlite:///{(tmp / 'eval.db').as_posix()}",
        "STORAGE_DIR": str(tmp / "uploads"),
        "EMBEDDED_WORKER": "false",
        "EXTRACTOR": args.extractor,
        "API_KEY": "",
        "GEMINI_RPM": args.rpm,
    })
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.main import app
    from app.worker.runner import run_one

    data = Path(args.data)
    labels = json.loads((data / "labels.json").read_text(encoding="utf-8"))["files"]
    if args.skip_bulk:
        labels = [f for f in labels if not f["category"].startswith("bulk")]
    settings = get_settings()
    settings.api_key = ""  # evaluation talks to the API directly
    print(f"extractor={args.extractor} use_llm={settings.use_llm} files={len(labels)}")

    per_file = []
    with TestClient(app) as client:
        # warm the OCR + embedding models so the first document's timing is not dominated by model loading
        from app.processing.ocr import ocr_image
        from app.search.embeddings import embed
        import numpy as np

        ocr_image(np.full((100, 300, 3), 255, dtype=np.uint8))
        embed(["warm up"])

        for entry in labels:
            path = data / entry["file"]
            with open(path, "rb") as fh:
                r = client.post("/api/documents", files=[("files", (path.name, fh.read()))])
            body = r.json()
            if not body.get("accepted"):
                per_file.append({**entry, "status": "rejected", "error": body.get("rejected"), "wall_ms": 0, "pred": []})
                continue
            doc_id = body["accepted"][0]["id"]
            t0 = time.perf_counter()
            while run_one("eval"):
                st = client.get(f"/api/documents/{doc_id}/status").json()["status"]
                if st in ("completed", "needs_review", "failed"):
                    break
            wall = (time.perf_counter() - t0) * 1000
            detail = client.get(f"/api/documents/{doc_id}").json()
            per_file.append({**entry, "doc_id": doc_id, "status": detail["status"], "error": detail["error"],
                             "processing_ms": detail["processing_ms"], "wall_ms": round(wall), "pages": detail["page_count"],
                             "ocr_pages": detail["ocr_pages"], "pred": detail["invoices"]})
            print(f"  {entry['file']:<45} {detail['status']:<13} {detail['page_count']:>4}p {round(wall):>7} ms  "
                  f"{len(detail['invoices'])}/{len(entry['invoices'])} invoices")

        # re-read invoices at the end: validation of earlier records changes when later duplicates arrive
        for f in per_file:
            if f.get("doc_id"):
                f["pred"] = client.get(f"/api/documents/{f['doc_id']}").json()["invoices"]
        search_checks = run_search_checks(client, labels)

    report = score(per_file, labels, settings, args.extractor, search_checks)
    out = Path(args.out)
    out.mkdir(exist_ok=True)
    suffix = f"_{args.name}" if args.name else ""
    (out / f"eval_results{suffix.lower()}.json").write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    (out / f"EVALUATION{suffix}.md").write_text(render_md(report), encoding="utf-8")
    print(json.dumps(report["summary"], indent=1))


def run_search_checks(client, labels) -> dict:
    """Search quality spot check: for 30 invoices, query by supplier + an item description and see if the invoice ranks top-5."""
    import random

    rng = random.Random(7)
    pool = [inv for f in labels if f["category"] in ("digital_pdf", "multi_invoice_pdf", "bulk_pdf") for inv in f["invoices"] if inv["line_items"]]
    sample = rng.sample(pool, min(30, len(pool)))
    res = {}
    for mode in ("keyword", "semantic", "hybrid"):
        hits = 0
        times = []
        for inv in sample:
            q = inv["invoice_number"] if mode == "keyword" else f"{inv['supplier_name']} invoice for {inv['customer_name']}"
            t0 = time.perf_counter()
            r = client.get("/api/search", params={"q": q, "mode": mode, "limit": 5}).json()
            times.append((time.perf_counter() - t0) * 1000)
            if any((h.get("invoice_number") or "") == inv["invoice_number"] or
                   (h.get("supplier_name") == inv["supplier_name"] and mode != "keyword") for h in r["results"]):
                hits += 1
        res[mode] = {"queries": len(sample), "hit_at_5": pct(hits, len(sample)), "avg_latency_ms": round(statistics.mean(times), 1)}
    return res


def score(per_file, labels, settings, extractor, search_checks) -> dict:
    field_ok = defaultdict(int)
    field_n = defaultdict(int)
    cat_ok = defaultdict(int)
    cat_n = defaultdict(int)
    abstain_ok = abstain_n = 0
    inv_found = inv_gold = inv_all_correct = 0
    li_tp = li_pred = li_gold = 0
    val_tp = val_n = 0
    clean_flagged = clean_n = 0
    per_cat_time = defaultdict(list)
    failures = []
    expected_fail_ok = expected_fail_n = 0
    success = 0
    valid_files = 0
    errors_by_field = defaultdict(list)

    for f in per_file:
        cat = f["category"]
        failed = f["status"] in ("failed", "rejected")
        if f["expect"] == "failure":
            expected_fail_n += 1
            expected_fail_ok += failed
            continue
        valid_files += 1
        if failed:
            failures.append({"file": f["file"], "error": f["error"]})
        else:
            success += 1
            per_cat_time[cat].append(f.get("processing_ms") or f["wall_ms"])
        preds = f["pred"]
        by_no = {norm(p["invoice_number"]): p for p in preds if p.get("invoice_number")}
        unmatched = [p for p in preds]
        for gi, gold in enumerate(f["invoices"]):
            inv_gold += 1
            pred = by_no.get(norm(gold["invoice_number"]))
            if pred is None and len(f["invoices"]) == 1 and len(preds) == 1:
                pred = preds[0]  # single-invoice file: compare even if the number was misread
            if pred is None:
                for fld in FIELDS:
                    field_n[fld] += 1
                    cat_n[cat] += 1
                continue
            inv_found += 1
            if pred in unmatched:
                unmatched.remove(pred)
            all_ok = True
            for fld in FIELDS:
                ok = field_match(fld, pred.get(fld), gold.get(fld))
                field_n[fld] += 1
                field_ok[fld] += ok
                cat_n[cat] += 1
                cat_ok[cat] += ok
                if gold.get(fld) is None:
                    abstain_n += 1
                    abstain_ok += pred.get(fld) is None
                if not ok:
                    all_ok = False
                    if len(errors_by_field[fld]) < 8:
                        errors_by_field[fld].append({"file": f["file"], "expected": gold.get(fld), "got": pred.get(fld)})
            inv_all_correct += all_ok
            tp, np_, ng = items_match(pred.get("line_items") or [], gold.get("line_items") or [])
            li_tp += tp
            li_pred += np_
            li_gold += ng
            codes = {i["code"] for i in pred.get("issues", [])}
            exp = set(gold.get("expected_issues") or [])
            if exp:
                val_n += len(exp)
                val_tp += len(exp & codes)
            else:
                clean_n += 1
                clean_flagged += pred.get("status") == "needs_review"

    all_times = [t for ts in per_cat_time.values() for t in ts]
    pages = {f["file"]: f.get("pages") for f in per_file}
    bulk = next((f for f in per_file if f["category"] == "bulk_pdf"), None)
    bulk_scan = next((f for f in per_file if f["category"] == "bulk_scanned_pdf"), None)
    total_fields_ok = sum(field_ok.values())
    total_fields = sum(field_n.values())
    li_p = li_tp / li_pred if li_pred else 0
    li_r = li_tp / li_gold if li_gold else 0
    summary = {
        "extractor": "gemini + rules" if settings.use_llm else "rules only",
        "files": len(per_file),
        "valid_files": valid_files,
        "document_success_rate_pct": pct(success, valid_files),
        "document_failure_rate_pct": pct(valid_files - success, valid_files),
        "corrupted_files_rejected_cleanly": f"{expected_fail_ok}/{expected_fail_n}",
        "invoices_labelled": inv_gold,
        "invoice_detection_rate_pct": pct(inv_found, inv_gold),
        "field_accuracy_pct": pct(total_fields_ok, total_fields),
        "invoices_fully_correct_pct": pct(inv_all_correct, inv_gold),
        "missing_values_left_null_pct": pct(abstain_ok, abstain_n),
        "line_items_precision_pct": round(100 * li_p, 2),
        "line_items_recall_pct": round(100 * li_r, 2),
        "validation_defects_detected_pct": pct(val_tp, val_n),
        "clean_invoices_flagged_for_review_pct": pct(clean_flagged, clean_n),
        "processing_ms_mean": round(statistics.mean(all_times)) if all_times else None,
        "processing_ms_p50": round(statistics.median(all_times)) if all_times else None,
        "processing_ms_p95": round(sorted(all_times)[int(0.95 * (len(all_times) - 1))]) if all_times else None,
    }
    if settings.use_llm:
        from app.extraction.llm import CALL_MS

        methods = defaultdict(int)
        for f in per_file:
            for p in f["pred"]:
                methods[p["extraction_method"]] += 1
        summary["llm_model"] = settings.gemini_model
        summary["invoices_by_method"] = ", ".join(f"{n} {m}" for m, n in sorted(methods.items()))
        summary["llm_calls_succeeded"] = len(CALL_MS)
        summary["llm_call_ms_median"] = round(statistics.median(CALL_MS)) if CALL_MS else None
    if bulk and bulk.get("processing_ms"):
        summary["bulk_digital_pdf_pages_per_s"] = round(bulk["pages"] / (bulk["processing_ms"] / 1000), 1)
        summary["bulk_digital_pdf"] = f"{bulk['pages']} pages in {bulk['processing_ms'] / 1000:.1f} s"
    if bulk_scan and bulk_scan.get("processing_ms"):
        summary["bulk_scanned_pdf_s_per_page"] = round(bulk_scan["processing_ms"] / 1000 / bulk_scan["pages"], 2)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "environment": {"python": platform.python_version(), "platform": platform.platform(), "cpu_count": os.cpu_count(),
                        "processor": platform.processor(), "extractor_setting": extractor},
        "summary": summary,
        "includes_bulk": bulk is not None,
        "field_accuracy_pct": {f: pct(field_ok[f], field_n[f]) for f in FIELDS},
        "accuracy_by_category_pct": {c: pct(cat_ok[c], cat_n[c]) for c in sorted(cat_n)},
        "processing_ms_by_category": {c: {"mean": round(statistics.mean(v)), "max": max(v), "files": len(v)} for c, v in sorted(per_cat_time.items())},
        "failures": failures,
        "search": search_checks,
        "sample_errors": errors_by_field,
        "files": [{"file": f["file"], "category": f["category"], "status": f["status"], "pages": f.get("pages"),
                   "ocr_pages": f.get("ocr_pages"), "processing_ms": f.get("processing_ms"),
                   "invoices_expected": len(f["invoices"]), "invoices_found": len(f["pred"]), "error": f.get("error")} for f in per_file],
    }


def render_md(r: dict) -> str:
    s = r["summary"]
    lines = [
        "# Evaluation report",
        "",
        f"Measured on {r['generated_at']} ({r['environment']['platform']}, {r['environment']['cpu_count']} logical CPUs, Python {r['environment']['python']}).",
        f"Extractor: **{s['extractor']}**. Every number below was produced by `python scripts/evaluate.py`; nothing is estimated.",
        "",
        "## Dataset",
        "",
        "A labelled dataset produced by `scripts/generate_dataset.py` (seed 42): "
        f"{s['files']} files and {s['invoices_labelled']} labelled invoices across digital PDFs (3 layouts), scanned PDFs, "
        "PNG/JPG/TIFF photos at light, medium and heavy degradation (blur, noise, rotation, JPEG artefacts), a 10-invoice PDF with "
        "multi-page invoices, XLSX (register + line-item sheets, and a form layout), XLS (one row per line item), a semicolon CSV with "
        f"decimal commas, {'' if r['includes_bulk'] else 'and '}a held-out layout, {'a 300-page bulk PDF, a 20-page scanned bulk PDF, ' if r['includes_bulk'] else ''}plus 4 corrupted files. Labels are the values printed on each "
        "document; defects were injected on purpose (wrong totals, a missing date, a resubmitted duplicate, register entries that "
        "conflict with the PDF) to measure validation.",
        "",
        "The documents are synthetic, so these numbers describe these layouts and degradation levels. Real supplier documents vary more.",
        "",
        "## Headline metrics",
        "",
        "| Metric | Value |",
        "|---|---|",
    ]
    names = {
        "llm_model": "Model",
        "invoices_by_method": "Invoices by extraction method (hybrid = Gemini + rules; rules = Gemini unavailable)",
        "llm_call_ms_median": "Gemini response time, median (ms)",
        "document_success_rate_pct": "Document success rate (valid files processed)",
        "document_failure_rate_pct": "Document failure rate (valid files)",
        "corrupted_files_rejected_cleanly": "Corrupted files failed cleanly with a reason",
        "invoice_detection_rate_pct": "Invoices found (incl. splitting multi-invoice PDFs)",
        "field_accuracy_pct": "Field-level extraction accuracy (8 header fields)",
        "invoices_fully_correct_pct": "Invoices with all 8 fields correct",
        "missing_values_left_null_pct": "Absent values correctly left null (no invented values)",
        "line_items_precision_pct": "Line items precision",
        "line_items_recall_pct": "Line items recall",
        "validation_defects_detected_pct": "Injected defects caught by validation",
        "clean_invoices_flagged_for_review_pct": "Clean invoices sent to review (false-alarm rate)",
        "processing_ms_mean": "Processing time per file, mean (ms)",
        "processing_ms_p50": "Processing time per file, median (ms)",
        "processing_ms_p95": "Processing time per file, p95 (ms)",
        "bulk_digital_pdf": "Bulk digital PDF",
        "bulk_digital_pdf_pages_per_s": "Bulk digital PDF throughput (pages/s, one worker)",
        "bulk_scanned_pdf_s_per_page": "Scanned PDF OCR time (s/page, one worker)",
    }
    for k, label in names.items():
        if k in s:
            v = s[k]
            lines.append(f"| {label} | {v}{'%' if k.endswith('_pct') and v is not None else ''} |")
    lines += ["", "## Accuracy by field", "", "| Field | Accuracy |", "|---|---|"]
    lines += [f"| {k} | {v}% |" for k, v in r["field_accuracy_pct"].items()]
    lines += ["", "## Accuracy by source type", "", "| Source | Field accuracy | Mean processing time (ms) |", "|---|---|---|"]
    for c, v in r["accuracy_by_category_pct"].items():
        t = r["processing_ms_by_category"].get(c, {}).get("mean", "")
        lines.append(f"| {c} | {v}% | {t} |")
    if "llm_model" in s:
        lines += LLM_NOTE.splitlines()
    else:
        lines += HELDOUT_NOTE.splitlines()
    lines += ["", "## Search", "", "| Mode | Queries | Hit in top 5 | Mean latency (ms) |", "|---|---|---|---|"]
    for m, v in r["search"].items():
        lines.append(f"| {m} | {v['queries']} | {v['hit_at_5']}% | {v['avg_latency_ms']} |")
    lines += ["", "Keyword queries use the invoice number; semantic and hybrid queries use a description such as "
              "\"<supplier> invoice for <customer>\" (a hit is the right invoice or the right supplier in the top 5).", ""]
    if r["failures"]:
        lines += ["## Failed valid files", ""] + [f"- `{f['file']}`: {f['error']}" for f in r["failures"]] + [""]
    lines += ["## Sample extraction errors", "", "Up to 8 per field, to show where the extractor goes wrong." if r["sample_errors"] else "No header-field errors in this run.", ""]
    for fld, errs in r["sample_errors"].items():
        if errs:
            lines.append(f"**{fld}**")
            lines.append("")
            for e in errs:
                lines.append(f"- `{e['file']}`: expected `{e['expected']}`, got `{e['got']}`")
            lines.append("")
    lines += ["## Per-file results", "", "| File | Status | Pages (OCR) | Invoices found / expected | Time (ms) |", "|---|---|---|---|---|"]
    for f in r["files"]:
        lines.append(f"| {f['file']} | {f['status']} | {f['pages']} ({f['ocr_pages']}) | {f['invoices_found']} / {f['invoices_expected']} | {f['processing_ms']} |")
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    main()
