"""Rule-based extraction, segmentation, spreadsheet mapping, LLM merge and grounding."""
import json

import httpx
import pytest

from app.extraction import llm as llm_mod
from app.extraction.normalize import detect_currency, parse_amount, parse_date
from app.extraction.rules import rule_extract
from app.extraction.segment import segment_pages
from app.extraction.service import extract_invoice, grounded, merge
from app.extraction.spreadsheet_mapper import map_tables
from app.processing import load_document

from .factories import INVOICE_LINES, register_xlsx

TEXT = "\n".join(INVOICE_LINES)

TWO_COLUMN = """TAX INVOICE
From:                              Bill To:
Bluepeak Logistics                 Vertex Software GmbH
Invoice #: NW/2026/0042            Date: 05 Feb 2026
Item                               Quantity     Rate        Total
Freight handling                   3            100,00      300,00
Sub Total                          €300,00
VAT 20%                            €60,00
Grand Total                        €360,00
"""


@pytest.mark.parametrize("raw,expected", [
    ("1,234.56", 1234.56), ("1.234,56", 1234.56), ("$ 99", 99.0), ("(12.50)", -12.5), ("EUR 1 200,00", 1200.0),
    ("abc", None), ("", None), (12, 12.0),
])
def test_parse_amount(raw, expected):
    assert parse_amount(raw) == expected


@pytest.mark.parametrize("raw,expected", [
    ("2026-03-15", "2026-03-15"), ("03/15/2026", "2026-03-15"), ("15/03/2026", "2026-03-15"),
    ("5 Feb 2026", "2026-02-05"), ("March 4, 2026", "2026-03-04"), ("not a date", None), ("31/02/2026", None),
])
def test_parse_date(raw, expected):
    assert parse_date(raw) == expected


def test_currency_detection():
    assert detect_currency("Total EUR 10")[0] == "EUR"
    assert detect_currency("Total £10")[0] == "GBP"
    assert detect_currency("Total 10")[0] is None


def test_rules_classic_layout():
    ex = rule_extract(TEXT)
    f = ex.fields
    assert f["invoice_number"] == "INV-1001"
    assert f["invoice_date"] == "2026-03-15"
    assert f["supplier_name"] == "Northwind Components Ltd"
    assert f["customer_name"] == "Orion Manufacturing Inc"
    assert (f["subtotal"], f["tax"], f["total"], f["currency"]) == (700.0, 70.0, 770.0, "USD")
    assert [i["amount"] for i in ex.line_items] == [300.0, 400.0]


def test_rules_two_column_layout_and_eu_numbers():
    f = rule_extract(TWO_COLUMN).fields
    assert f["supplier_name"] == "Bluepeak Logistics"
    assert f["customer_name"] == "Vertex Software GmbH"
    assert f["invoice_number"] == "NW/2026/0042"
    assert f["invoice_date"] == "2026-02-05"
    assert (f["subtotal"], f["tax"], f["total"], f["currency"]) == (300.0, 60.0, 360.0, "EUR")


def test_missing_values_are_not_invented():
    text = "Acme Supplies Ltd\nInvoice No: Q-778\nSubtotal 100.00\nTax 10.00\n"
    ex = rule_extract(text)
    assert ex.fields["total"] is None  # never computed from subtotal + tax
    assert ex.fields["invoice_date"] is None
    assert ex.fields["customer_name"] is None
    assert ex.confidence["total"] == 0.0


def test_due_date_is_not_the_invoice_date():
    ex = rule_extract("Invoice No: A-12\nDue Date: 2026-05-01\nTotal 5.00")
    assert ex.fields["invoice_date"] is None


def test_segmentation_splits_invoices_and_joins_continuations():
    pages = [
        (1, "Invoice No: INV-1\nitems...\nPage 1 of 2"),
        (2, "Invoice No: INV-1 (continued)\nmore items\nTotal 10.00\nPage 2 of 2"),
        (3, "Invoice No: INV-2\nTotal 20.00"),
        (4, "terms and conditions without a number"),
    ]
    segs = segment_pages(pages)
    assert [s.pages for s in segs] == [[1, 2], [3, 4]]
    assert segs[0].ref == "pages 1-2"


def test_spreadsheet_mapper_merges_sheets(tmp):
    content = load_document(register_xlsx(tmp / "r.xlsx"), "xlsx")
    recs = {ex.fields["invoice_number"]: ex for ex, _ in map_tables(content.tables)}
    a = recs["INV-1001"]
    assert a.method == "spreadsheet"
    assert a.fields["total"] == 770.0 and a.fields["currency"] == "USD" and a.fields["invoice_date"] == "2026-03-15"
    assert len(a.line_items) == 2
    assert len(recs["INV-1002"].line_items) == 1


def test_grounding():
    assert grounded("total", 770.0, TEXT)
    assert not grounded("total", 999.0, TEXT)
    assert grounded("invoice_date", "2026-03-15", TEXT)
    assert not grounded("invoice_date", "2026-01-01", TEXT)
    assert grounded("supplier_name", "Northwind Components Ltd.", TEXT)
    assert not grounded("supplier_name", "Totally Different Co", TEXT)
    assert grounded("currency", "USD", TEXT)
    assert not grounded("total", 2, "Invoice date 2025-01-01 Total 12.50")  # no partial-number matches
    assert grounded("total", 12.5, "Invoice date 2025-01-01 Total 12.50")
    assert grounded("amount", 300, "Network switch   2   150.00   300.00")
    assert grounded("total", 1200, "Total EUR 1 200,00")
    assert not grounded("invoice_number", "1", TEXT)
    assert grounded("invoice_number", "inv-1001", TEXT)


def test_merge_keeps_grounded_llm_values_and_drops_hallucinations():
    rules = rule_extract(TEXT)
    llm = {"invoice_number": "INV-1001", "invoice_date": "2026-03-15", "supplier_name": "Northwind Components Ltd",
           "customer_name": "Imaginary Buyer Plc", "subtotal": 700, "tax": 70, "total": 7700, "currency": "USD",
           "line_items": [{"description": "Network switch", "quantity": 2, "unit_price": 150, "amount": 300},
                          {"description": "Ghost item", "quantity": 1, "unit_price": 12345, "amount": 12345}],
           "confidence": {f: 0.9 for f in ["invoice_number", "invoice_date", "supplier_name", "customer_name",
                                           "subtotal", "tax", "total", "currency"]}}
    out = merge(rules, llm, TEXT)
    assert out.method == "hybrid"
    assert out.fields["total"] == 770.0  # hallucinated 7700 dropped, rule value kept
    assert out.fields["customer_name"] == "Orion Manufacturing Inc"
    assert any("not found in the document" in n for n in out.notes)
    assert [i["description"] for i in out.line_items] == ["Network switch", "Consulting hours"]  # no ghost item
    assert out.confidence["invoice_number"] >= 0.9


def test_merge_tolerates_non_numeric_confidence():
    out = merge(rule_extract(TEXT), {"invoice_number": "INV-1001", "line_items": [], "confidence": {"invoice_number": "high"}}, TEXT)
    assert out.fields["invoice_number"] == "INV-1001"


def test_merge_without_rule_fallback_leaves_null():
    text = "Invoice No: Z-1\nTotal 50.00"
    out = merge(rule_extract(text), {"invoice_number": "Z-1", "customer_name": "Made Up Ltd", "total": 50,
                                     "line_items": [], "confidence": {}}, text)
    assert out.fields["customer_name"] is None
    assert out.confidence["customer_name"] == 0.0


def _mock_client(responses):
    calls = iter(responses)

    def handler(request):
        assert request.headers["x-goog-api-key"] == "test-key"
        status, payload = next(calls)
        return httpx.Response(status, json=payload)

    return httpx.Client(transport=httpx.MockTransport(handler))


def _gemini_payload(obj):
    return {"candidates": [{"content": {"parts": [{"text": json.dumps(obj)}]}}]}


def test_gemini_call_retries_then_parses(monkeypatch, settings):
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    monkeypatch.setattr(llm_mod.time, "sleep", lambda s: None)
    client = _mock_client([(429, {}), (200, _gemini_payload({"invoice_number": "INV-1001", "line_items": []}))])
    assert llm_mod.gemini_extract(TEXT, client)["invoice_number"] == "INV-1001"


def test_gemini_client_error_is_not_retried(monkeypatch, settings):
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    client = _mock_client([(400, {"error": "bad request"})])
    with pytest.raises(llm_mod.LLMError):
        llm_mod.gemini_extract(TEXT, client)


def test_llm_failure_falls_back_to_rules(monkeypatch, settings):
    monkeypatch.setattr(settings, "extractor", "llm")

    def boom(_):
        raise llm_mod.LLMError("quota exceeded")

    monkeypatch.setattr("app.extraction.service.gemini_extract", boom)
    ex = extract_invoice(TEXT)
    assert ex.method == "rules"
    assert ex.fields["total"] == 770.0
    assert any("LLM unavailable" in n for n in ex.notes)


def test_daily_quota_is_not_retried(monkeypatch, settings):
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    client = _mock_client([(429, {"error": {"details": [{"quotaId": "GenerateRequestsPerDayPerProject"}]}})])
    with pytest.raises(llm_mod.LLMPermanentError):
        llm_mod.gemini_extract(TEXT, client)


def test_rate_limit_waits_as_long_as_the_server_asks(monkeypatch, settings):
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    monkeypatch.setattr(settings, "gemini_rpm", 0)
    slept = []
    monkeypatch.setattr(llm_mod.time, "sleep", slept.append)
    client = _mock_client([(429, {"error": {"message": "Please retry in 11.25s."}}), (200, _gemini_payload({"total": 5}))])
    assert llm_mod.gemini_extract(TEXT, client) == {"total": 5}
    assert slept == [11.75]


def test_requests_are_spaced_to_the_quota(monkeypatch):
    slept = []
    monkeypatch.setattr(llm_mod, "_next_slot", 0.0)
    monkeypatch.setattr(llm_mod.time, "sleep", slept.append)
    for _ in range(3):
        llm_mod._wait_for_slot(15)
    assert [round(x) for x in slept] == [4, 8]


def test_day_month_order_is_taken_from_the_document(settings, monkeypatch):
    us = "Invoice No: A-12\nInvoice Date: 03/06/2026\nDue Date: 04/17/2026\nTotal 5.00"
    eu = "Invoice No: A-12\nInvoice Date: 03/06/2026\nDue Date: 17/07/2026\nTotal 5.00"
    unknown = "Invoice No: A-12\nInvoice Date: 03/06/2026\nTotal 5.00"
    assert rule_extract(us).fields["invoice_date"] == "2026-03-06"
    assert rule_extract(eu).fields["invoice_date"] == "2026-06-03"
    assert rule_extract(unknown).fields["invoice_date"] == "2026-03-06"
    monkeypatch.setattr(settings, "date_order", "DMY")
    assert rule_extract(unknown).fields["invoice_date"] == "2026-06-03"
    assert parse_date("03/17/2026") == "2026-03-17"


def test_ambiguous_date_disagreement_goes_to_review():
    text = "Invoice No: A-12\nInvoice Date: 03/06/2026\nTotal 5.00"
    out = merge(rule_extract(text), {"invoice_number": "A-12", "invoice_date": "2026-06-03", "total": 5, "line_items": [],
                                     "confidence": {"invoice_date": 1}}, text)
    assert out.fields["invoice_date"] == "2026-03-06"
    assert out.confidence["invoice_date"] < 0.6
    assert any("ambiguous" in n for n in out.notes)


def test_incomplete_llm_items_do_not_replace_items_that_add_up():
    llm = {"subtotal": 700, "total": 770, "confidence": {},
           "line_items": [{"description": "Network switch", "quantity": 2, "unit_price": 150},
                          {"description": "Consulting hours", "quantity": 5, "unit_price": 80, "amount": 400}]}
    assert [i["amount"] for i in merge(rule_extract(TEXT), llm, TEXT).line_items] == [300.0, 400.0]
