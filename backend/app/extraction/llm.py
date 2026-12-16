"""Gemini-based extractor, called over REST with a JSON response schema."""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections import deque

import httpx

from ..config import get_settings

log = logging.getLogger(__name__)

API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

SYSTEM_PROMPT = """You extract invoice data from document text produced by PDF parsing or OCR.

Rules:
- Return only values that are written in the text. If a field is absent, illegible or you are unsure, return null.
- Never calculate or infer a missing value (for example, do not compute a total from subtotal + tax).
- invoice_number: copy exactly as printed (keep prefixes, dashes and slashes).
- invoice_date: the issue date (not the due date), formatted YYYY-MM-DD. If day/month order is ambiguous, prefer the order used elsewhere in the document and lower the confidence.
- supplier_name: the party issuing the invoice. customer_name: the party billed (Bill To / Customer).
- subtotal, tax, total: plain numbers without symbols or thousands separators. tax is the total tax amount, not the rate.
- currency: ISO 4217 code only when a code or unambiguous symbol appears in the text; otherwise null.
- line_items: one entry per billed row, with description, quantity, unit_price and amount as printed (null where a column is missing).
- confidence: a number from 0 to 1 per field reflecting how clearly the value appears in the text.
"""

_NUM = {"type": "NUMBER", "nullable": True}
_STR = {"type": "STRING", "nullable": True}
FIELD_NAMES = ["invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency"]

RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "invoice_number": _STR,
        "invoice_date": _STR,
        "supplier_name": _STR,
        "customer_name": _STR,
        "subtotal": _NUM,
        "tax": _NUM,
        "total": _NUM,
        "currency": _STR,
        "line_items": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {"description": _STR, "quantity": _NUM, "unit_price": _NUM, "amount": _NUM},
                "required": ["description", "quantity", "unit_price", "amount"],
            },
        },
        "confidence": {"type": "OBJECT", "properties": {f: {"type": "NUMBER"} for f in FIELD_NAMES}},
    },
    "required": FIELD_NAMES + ["line_items", "confidence"],
}


class LLMError(Exception):
    pass


class LLMPermanentError(LLMError):
    """Retrying will not help (bad request, invalid key, unknown model, daily quota used up)."""


CALL_MS: deque = deque(maxlen=10_000)  # duration of successful calls, read by the evaluator
_slot_lock = threading.Lock()
_next_slot = 0.0


def _wait_for_slot(rpm: int) -> None:
    """Space requests evenly so parallel workers in this process stay under the per-minute quota."""
    global _next_slot
    if rpm <= 0:
        return
    with _slot_lock:
        start = max(time.monotonic(), _next_slot)
        _next_slot = start + 60.0 / rpm
    delay = start - time.monotonic()
    if delay > 0:
        time.sleep(delay)


def _retry_after(body: str) -> float | None:
    m = re.search(r"retry in ([\d.]+)s", body)
    return min(float(m.group(1)) + 0.5, 60.0) if m else None


def gemini_extract(text: str, client: httpx.Client | None = None) -> dict:
    s = get_settings()
    if not s.gemini_api_key:
        raise LLMError("GEMINI_API_KEY is not set")
    body = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": "Document text:\n\n" + text[: s.llm_max_chars]}]}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": RESPONSE_SCHEMA,
        },
    }
    headers = {"x-goog-api-key": s.gemini_api_key, "Content-Type": "application/json"}
    own = client is None
    client = client or httpx.Client(timeout=s.llm_timeout_s)
    try:
        last_err: Exception | None = None
        for attempt in range(4):
            wait = min(2 ** attempt, 8)
            _wait_for_slot(s.gemini_rpm)
            t0 = time.perf_counter()
            try:
                r = client.post(API_URL.format(model=s.gemini_model), headers=headers, json=body)
                if r.status_code == 429:
                    if "PerDay" in r.text:
                        raise LLMPermanentError("Gemini daily quota used up")
                    wait = _retry_after(r.text) or wait
                if r.status_code in (429, 500, 502, 503, 504):
                    raise LLMError(f"Gemini HTTP {r.status_code}")
                if r.status_code >= 400:
                    raise LLMPermanentError(f"Gemini HTTP {r.status_code}: {r.text[:300]}")
                data = r.json()
                parts = data["candidates"][0]["content"]["parts"]
                result = json.loads("".join(p.get("text", "") for p in parts))
                CALL_MS.append((time.perf_counter() - t0) * 1000)
                return result
            except LLMPermanentError:
                raise
            except LLMError as exc:
                last_err = exc
            except (httpx.HTTPError, KeyError, IndexError, json.JSONDecodeError) as exc:
                last_err = exc
            if attempt < 3:
                time.sleep(wait)
        raise LLMError(f"Gemini request failed after retries: {last_err}")
    finally:
        if own:
            client.close()
