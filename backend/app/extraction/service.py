"""Extraction entry point: rules + (optional) LLM, merged with a grounding check.

Every LLM value is checked against the source text. A value that cannot be found there (a likely
hallucination) is dropped: the rule-based value is used if there is one, otherwise the field
stays null and gets confidence 0, so validation flags it for review.
"""
from __future__ import annotations

import logging
import re

from ..config import get_settings
from .llm import LLMError, gemini_extract
from .normalize import all_dates, infer_dayfirst, is_day_month_swap, norm_text, normalize_currency, parse_amount, parse_date
from .rules import FIELDS, Extraction, rule_extract

log = logging.getLogger(__name__)
NUMERIC = ("subtotal", "tax", "total")


def _amount_variants(v: float) -> set[str]:
    out = {f"{v:.2f}", f"{v:,.2f}", f"{v:.2f}".replace(".", ","), f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")}
    if float(v).is_integer():
        out |= {f"{int(v)}", f"{int(v):,}"}
    out.add(f"{v:,.2f}".replace(",", " "))  # 1 234.56
    out.add(f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", " "))  # 1 234,56
    return out


def grounded(field: str, value, text: str, _cache: dict | None = None) -> bool:
    if value is None:
        return True
    if field in NUMERIC or field in ("quantity", "unit_price", "amount"):
        v = parse_amount(value)
        if v is None:
            return False
        flat = re.sub(r"[\u00a0\u202f]", " ", text)
        # whole-number match only: "2" must not be grounded by "2025" or "12.50"
        return any(re.search(rf"(?<![\d.,]){re.escape(var)}(?![\d]|[.,]\d)", flat) for var in _amount_variants(abs(v)))
    if field == "invoice_date":
        iso = parse_date(value)
        dates = _cache.setdefault("dates", all_dates(text)) if _cache is not None else all_dates(text)
        return iso is not None and iso in dates
    if field == "currency":
        code = normalize_currency(value)
        if not code:
            return False
        if code in text:
            return True
        from .normalize import SYMBOLS

        return any(sym in text for sym, c in SYMBOLS.items() if c == code)
    if field == "invoice_number":
        val = str(value).strip().upper()
        if not val:
            return False
        if re.search(rf"(?<![A-Z0-9]){re.escape(val)}(?![A-Z0-9])", text.upper()):
            return True
        # tolerate OCR spacing inside the number ("INV - 1001"), but only for numbers long enough to be distinctive
        norm = re.sub(r"[^A-Z0-9]", "", val)
        return len(norm) >= 5 and norm in re.sub(r"[^A-Z0-9]", "", text.upper())
    # names: every significant token must appear in the text
    hay = f" {norm_text(text)} "
    tokens = [t for t in norm_text(str(value)).split() if len(t) > 1]
    if not tokens:
        return False
    hits = sum(1 for t in tokens if f" {t} " in hay)
    return hits / len(tokens) >= 0.8


def _coerce(field: str, value):
    if value is None:
        return None
    if field in NUMERIC:
        return parse_amount(value)
    if field == "invoice_date":
        return parse_date(value)
    if field == "currency":
        return normalize_currency(value)
    s = str(value).strip()
    return s or None


def merge(rules: Extraction, llm: dict, text: str) -> Extraction:
    out = Extraction(method="hybrid")
    conf_in = llm.get("confidence") or {}
    cache: dict = {}
    for f in FIELDS:
        lv = _coerce(f, llm.get(f))
        rv = rules.fields.get(f)
        rc = rules.confidence.get(f, 0.0)
        try:
            lc = min(max(float(conf_in.get(f, 0.8) or 0.0), 0.0), 1.0)
        except (TypeError, ValueError):
            lc = 0.6
        if f == "invoice_date" and is_day_month_swap(lv, rv):
            # same printed date read two ways: follow the document's own order (or DATE_ORDER), never the model's guess
            known = infer_dayfirst(text) is not None
            out.set(f, rv, rc if known else 0.5)
            if not known:
                out.notes.append(f"invoice_date: day/month order is ambiguous ({rv} or {lv})")
        elif lv is not None and grounded(f, lv, text, cache):
            agree = rv is not None and (abs(lv - rv) < 0.005 if f in NUMERIC else norm_text(str(lv)) == norm_text(str(rv)))
            out.set(f, lv, min(0.99, max(lc, rc) + 0.05) if agree else min(lc, 0.9))
        elif lv is not None:
            out.notes.append(f"{f}: model value {lv!r} not found in the document text; discarded")
            if rv is not None:
                out.set(f, rv, rc * 0.8)
        elif rv is not None:
            # model says absent, rules found something: keep it but lower confidence so it gets reviewed
            out.set(f, rv, min(rc, 0.55))

    items = []
    for it in llm.get("line_items") or []:
        amt = parse_amount(it.get("amount"))
        if amt is not None and not grounded("amount", amt, text):
            continue
        desc = (it.get("description") or "").strip()
        if not desc:
            continue
        qty, unit = parse_amount(it.get("quantity")), parse_amount(it.get("unit_price"))
        ok = qty is not None and unit is not None and amt is not None and abs(qty * unit - amt) <= max(0.02, abs(amt) * 0.005)
        items.append({"description": desc, "quantity": qty, "unit_price": unit, "amount": amt, "confidence": 0.9 if ok else 0.7})
    out.line_items = _best_items(items, rules.line_items, out.fields)
    return out


def _best_items(llm_items: list[dict], rule_items: list[dict], fields: dict) -> list[dict]:
    """Prefer the item list that adds up to the printed subtotal (or total); the model's list wins ties."""
    target = fields.get("subtotal") if fields.get("subtotal") is not None else fields.get("total")

    def score(items: list[dict]) -> tuple:
        amounts = [i.get("amount") for i in items]
        complete = bool(items) and all(a is not None for a in amounts)
        adds_up = complete and target is not None and abs(sum(amounts) - target) <= max(0.02, abs(target) * 0.001)
        return adds_up, complete, sum(a is not None for a in amounts)

    return rule_items if score(rule_items) > score(llm_items) else llm_items


def extract_invoice(text: str) -> Extraction:
    s = get_settings()
    rules = rule_extract(text)
    if not s.use_llm or not text.strip():
        return rules
    try:
        llm = gemini_extract(text)
    except LLMError as exc:
        log.warning("LLM extraction failed, using rules: %s", exc)
        rules.notes.append(f"LLM unavailable ({exc}); rule-based extraction used")
        return rules
    return merge(rules, llm, text)
