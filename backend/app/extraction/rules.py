"""Deterministic invoice extractor (labels + layout heuristics).

It runs on every document: on its own when no LLM is configured, and as the cross-check for
LLM output otherwise. A field that is not found is returned as None with confidence 0; nothing
is computed or guessed (a missing total is never derived from subtotal + tax).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .normalize import (
    DATE_RE,
    date_is_ambiguous,
    detect_currency,
    find_amounts,
    infer_dayfirst,
    parse_amount,
    parse_date,
)

FIELDS = ["invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency"]


@dataclass
class Extraction:
    fields: dict = field(default_factory=lambda: {f: None for f in FIELDS})
    confidence: dict = field(default_factory=lambda: {f: 0.0 for f in FIELDS})
    line_items: list = field(default_factory=list)
    method: str = "rules"
    notes: list = field(default_factory=list)

    def set(self, name: str, value, conf: float):
        if value is None or value == "":
            return
        self.fields[name] = value
        self.confidence[name] = round(conf, 2)


COMPANY_SUFFIX = re.compile(r"\b(?:ltd|limited|inc|llc|llp|plc|corp|corporation|co|company|gmbh|ag|sa|bv|pvt|group|systems|services|solutions|works|logistics|supplies?|parts)\.?$", re.I)
SEG_SPLIT = re.compile(r"\s{3,}|\t|\s\|\s")

INV_NO_SAME_LINE = [
    (re.compile(r"\binvoice\s*(?:no\.?|number|num\.?|#|id|ref(?:erence)?)\s*[:#.\-]?\s*#?\s*([A-Za-z0-9][A-Za-z0-9\-_/.]*)", re.I), 0.95),
    (re.compile(r"\b(?:inv|bill|receipt|document)\s*(?:no\.?|number|#)\s*[:#.\-]?\s*([A-Za-z0-9][A-Za-z0-9\-_/.]*)", re.I), 0.9),
    (re.compile(r"\binv\s*#\s*([A-Za-z0-9\-_/.]+)", re.I), 0.9),
]
INV_NO_LABEL_ONLY = re.compile(r"^\s*(?:invoice|inv|bill|receipt)\s*(?:no\.?|number|num\.?|#|id)\s*[:#.]?\s*$", re.I)
INV_NO_LOOSE = re.compile(r"\b(?:tax\s+)?invoice\s*[:#]?\s+([A-Z]{0,6}[-/]?\d[A-Z0-9\-/]{2,})\b")

SUPPLIER_LABELS = re.compile(r"^\s*(?:from|supplier|vendor|seller|sold\s+by|issued\s+by|billed\s+from|company)\s*(?:name)?\s*[:\-]?\s*(.*)$", re.I)
CUSTOMER_LABELS = re.compile(r"^\s*(?:bill(?:ed)?\s+to|invoice\s+to|sold\s+to|customer|client|buyer)\s*(?:name)?\s*[:\-]?\s*(.*)$", re.I)
DATE_LABELS = re.compile(r"(?<!due\s)(?<!due)\b(?:invoice\s*date|date\s*of\s*issue|issue\s*date|issued\s*(?:on)?|bill\s*date|dated|date)\b\s*[:\-]?", re.I)

SUBTOTAL_RE = re.compile(r"^\s*(?:sub\s*-?\s*total|net\s*(?:amount|total)|amount\s+before\s+tax|taxable\s+amount)\b", re.I)
TAX_RE = re.compile(r"^\s*(?:total\s+)?(?:vat|gst|hst|sales\s*tax|tax)\b(?!\s*(?:invoice|id\b|no\b|number|reg|registration|code))", re.I)
TOTAL_RES = [  # highest priority first
    re.compile(r"\b(?:grand\s*total|total\s*amount\s*due|amount\s*due|balance\s*due|total\s*due|amount\s*payable|total\s*payable)\b", re.I),
    re.compile(r"\b(?:invoice\s*total|total\s*amount|total\s*\(?incl)", re.I),
    re.compile(r"^\s*total\b(?!\s*(?:tax|vat|gst|qty|quantity|items?\b|discount))", re.I),
]

ITEM_HEADER = re.compile(r"\b(?:description|item|product|service|particulars)\b", re.I)
ITEM_HEADER_NUM = re.compile(r"\b(?:qty|quantity|amount|price|rate|total|units?)\b", re.I)
NUM = r"[$€£¥₹৳]?\s?-?\d{1,3}(?:[,.\s]\d{3})*(?:[.,]\d{1,2})?|[$€£¥₹৳]?\s?-?\d+(?:[.,]\d{1,2})?"
ITEM_4 = re.compile(rf"^(?P<desc>.*?[A-Za-z].*?)\s+(?P<qty>\d+(?:[.,]\d+)?)\s*(?:x\s+)?(?:pcs|units|hrs|h)?\s+(?P<unit>{NUM})\s+(?P<amt>{NUM})\s*$", re.I)
ITEM_3 = re.compile(rf"^(?P<desc>.*?[A-Za-z].*?)\s+(?P<qty>\d+(?:[.,]\d+)?)\s+(?P<amt>{NUM})\s*$", re.I)
ITEM_2 = re.compile(rf"^(?P<desc>.*?[A-Za-z].*?)\s{{3,}}(?P<amt>{NUM})\s*$", re.I)
SKIP_LINE = re.compile(r"\b(?:sub\s*-?total|total|tax|vat|gst|balance|amount\s+due|discount|shipping|paid|payment|thank)\b", re.I)


def _segments(line: str) -> list[str]:
    return [s.strip() for s in SEG_SPLIT.split(line) if s.strip()]


def _has_digit(s: str) -> bool:
    return bool(re.search(r"\d", s))


def _clean_name(s: str) -> str | None:
    s = re.split(r"\s{3,}", s.strip())[0]
    s = re.sub(r"^[\s:#\-]+|[\s,:;\-]+$", "", s)
    if not s or len(s) < 2 or not re.search(r"[A-Za-z]{2}", s):
        return None
    if re.match(r"^(?:invoice|date|due|address|phone|tel|email|tax|vat|page|ship)\b", s, re.I):
        return None
    for rx in (SUPPLIER_LABELS, CUSTOMER_LABELS):
        m = rx.match(s)
        if m and not m.group(1).strip():
            return None  # the "value" is itself a label
    return s[:255]


def extract_invoice_number(lines: list[str]) -> tuple[str | None, float]:
    for i, line in enumerate(lines):
        for rx, conf in INV_NO_SAME_LINE:
            for m in rx.finditer(line):
                cand = m.group(1).rstrip(".:,;")
                if _has_digit(cand) and len(cand) >= 3:
                    return cand, conf
        if INV_NO_LABEL_ONLY.match(line) and i + 1 < len(lines):
            tok = _segments(lines[i + 1])
            if tok and _has_digit(tok[0]) and " " not in tok[0]:
                return tok[0].rstrip(".:,;"), 0.8
    # label in one column, value directly below in the same column
    for i, line in enumerate(lines[:-1]):
        segs = _segments(line)
        for j, seg in enumerate(segs):
            if INV_NO_LABEL_ONLY.match(seg):
                below = _segments(lines[i + 1])
                if j < len(below) and _has_digit(below[j]) and " " not in below[j]:
                    return below[j], 0.8
    for line in lines[:15]:
        m = INV_NO_LOOSE.search(line)
        if m:
            return m.group(1), 0.65
    return None, 0.0


def _is_label(seg: str) -> bool:
    return bool(SUPPLIER_LABELS.match(seg) and not SUPPLIER_LABELS.match(seg).group(1)) or bool(
        CUSTOMER_LABELS.match(seg) and not CUSTOMER_LABELS.match(seg).group(1)) or bool(
        re.match(r"^\s*(?:invoice|date|ship\s+to|address|page)\b", seg, re.I))


def _value_after_label(lines: list[str], i: int, rx: re.Pattern) -> str | None:
    """Value on the same line after the label, else the same column on the next lines."""
    line = lines[i]
    segs = _segments(line)
    for j, seg in enumerate(segs):
        m = rx.match(seg)
        if not m:
            continue
        inline = _clean_name(m.group(1)) if m.group(1) else None
        if inline:
            return inline
        if j + 1 < len(segs) and not _is_label(segs[j + 1]):  # "Supplier   Acme Ltd" (form / sheet layout)
            nxt = _clean_name(segs[j + 1])
            if nxt:
                return nxt
        for k in range(i + 1, min(i + 3, len(lines))):
            below = _segments(lines[k])
            if not below:
                continue
            cand = below[j] if j < len(below) else (below[0] if len(segs) == 1 else None)
            name = _clean_name(cand) if cand else None
            if name:
                return name
        return None
    return None


def extract_party(lines: list[str], rx: re.Pattern) -> tuple[str | None, float]:
    for i, line in enumerate(lines):
        if any(rx.match(seg) for seg in _segments(line)):
            v = _value_after_label(lines, i, rx)
            if v:
                return v, 0.85
    return None, 0.0


def guess_supplier_from_header(lines: list[str]) -> tuple[str | None, float]:
    """Top-of-page company name (typical for receipts): first line that is not a heading or label."""
    for line in lines[:6]:
        first = _segments(line)[0] if _segments(line) else ""
        if re.match(r"^\s*(?:tax\s+)?(?:invoice|receipt|bill|statement|page)\b", first, re.I):
            continue
        if CUSTOMER_LABELS.match(first) or SUPPLIER_LABELS.match(first):
            break
        name = _clean_name(first)
        if name and not _has_digit(name) and len(name) <= 80:
            # a legal-entity suffix makes a header line a much stronger supplier candidate
            return name, 0.75 if COMPANY_SUFFIX.search(name) else 0.55
    return None, 0.0


def extract_date(lines: list[str]) -> tuple[str | None, float]:
    order = infer_dayfirst("\n".join(lines))  # e.g. a due date of 04/17/2026 settles how 03/06/2026 is read

    def read(raw: str) -> tuple[str | None, bool]:
        ambiguous = date_is_ambiguous(raw)
        return parse_date(raw, dayfirst=order if ambiguous else None), ambiguous and order is None

    for i, line in enumerate(lines):
        if re.search(r"\bdue\b", line, re.I) and not re.search(r"invoice\s*date", line, re.I):
            # only use a due-date line when it also carries an explicit invoice-date label
            continue
        lm = DATE_LABELS.search(line)
        if not lm:
            continue
        rest = line[lm.end():]
        dm = DATE_RE.search(rest)
        if not dm and i + 1 < len(lines):
            segs = _segments(line)
            col = next((j for j, s in enumerate(segs) if DATE_LABELS.search(s)), 0)
            below = _segments(lines[i + 1])
            cand = below[col] if col < len(below) else lines[i + 1]
            dm = DATE_RE.search(cand)
        if dm:
            iso, unsure = read(dm.group(0))
            if iso:
                return iso, 0.65 if unsure else 0.92
    for line in lines:
        if re.search(r"\bdue\b", line, re.I):
            continue
        dm = DATE_RE.search(line)
        if dm and (iso := read(dm.group(0))[0]):
            return iso, 0.5
    return None, 0.0


def _last_amount(line: str, allow_percent: bool = False) -> float | None:
    cands = find_amounts(line)
    for tok in reversed(cands):
        idx = line.rfind(tok)
        after = line[idx + len(tok): idx + len(tok) + 2]
        if not allow_percent and after.strip().startswith("%"):
            continue
        val = parse_amount(tok)
        if val is not None:
            return val
    return None


def _amount_for(lines: list[str], rx: re.Pattern) -> tuple[float | None, int]:
    """Amount next to a label. The last labelled occurrence wins (summary blocks sit at the bottom)."""
    found: tuple[float | None, int] = (None, -1)
    for i, line in enumerate(lines):
        segs = _segments(line)
        for j, seg in enumerate(segs):
            m = rx.search(seg)
            if not m:
                continue
            val = _last_amount("   ".join(segs[j + 1:])) if len(segs) > j + 1 else None
            if val is None:
                val = _last_amount(re.sub(r"\(?\d+(?:\.\d+)?\s*%\)?", "", seg[m.end():]))
            if val is None and i + 1 < len(lines):
                nxt = _segments(lines[i + 1])
                if len(nxt) == 1 and find_amounts(nxt[0]) and not re.search(r"[A-Za-z]{4}", nxt[0]):
                    val = _last_amount(nxt[0])
            if val is not None:
                found = (val, i)
            break
    return found


def extract_totals(lines: list[str]) -> dict:
    out: dict = {}
    sub, _ = _amount_for(lines, SUBTOTAL_RE)
    if sub is not None:
        out["subtotal"] = (sub, 0.9)
    tax, _ = _amount_for(lines, TAX_RE)
    if tax is not None:
        out["tax"] = (tax, 0.85)
    for prio, rx in enumerate(TOTAL_RES):
        val, _ = _amount_for(lines, rx)
        if val is not None:
            out["total"] = (val, 0.92 - prio * 0.05)
            break
    return out


def _num(tok: str | None) -> float | None:
    return parse_amount(tok) if tok else None


def extract_line_items(lines: list[str]) -> list[dict]:
    start = None
    for i, line in enumerate(lines):
        if ITEM_HEADER.search(line) and ITEM_HEADER_NUM.search(line) and len(_segments(line)) >= 2:
            start = i + 1
            break
    region = lines[start:] if start is not None else lines
    items: list[dict] = []
    for line in region:
        if start is not None and (SUBTOTAL_RE.match(line) or any(rx.search(line) for rx in TOTAL_RES[:2]) or re.match(r"^\s*total\b", line, re.I)):
            break
        if SKIP_LINE.search(line) and start is None:
            continue
        m = ITEM_4.match(line)
        if m:
            qty, unit, amt = _num(m["qty"]), _num(m["unit"]), _num(m["amt"])
            consistent = qty is not None and unit is not None and amt is not None and abs(qty * unit - amt) <= max(0.02, abs(amt) * 0.005)
            if start is None and not consistent:
                continue
            items.append({"description": m["desc"].strip(" -:|"), "quantity": qty, "unit_price": unit, "amount": amt,
                          "confidence": 0.9 if consistent else 0.6})
            continue
        if start is None:
            continue
        m = ITEM_3.match(line)
        if m:
            items.append({"description": m["desc"].strip(" -:|"), "quantity": _num(m["qty"]), "unit_price": None,
                          "amount": _num(m["amt"]), "confidence": 0.6})
            continue
        m = ITEM_2.match(line)
        if m and not SKIP_LINE.search(line):
            items.append({"description": m["desc"].strip(" -:|"), "quantity": None, "unit_price": None,
                          "amount": _num(m["amt"]), "confidence": 0.55})
            continue
        if items and line.strip() and not find_amounts(line) and len(line) < 80:
            items[-1]["description"] = f"{items[-1]['description']} {line.strip()}"  # wrapped description
    return items


def rule_extract(text: str) -> Extraction:
    lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
    ex = Extraction()
    ex.set("invoice_number", *extract_invoice_number(lines))
    ex.set("invoice_date", *extract_date(lines))
    sup, c = extract_party(lines, SUPPLIER_LABELS)
    if not sup:
        sup, c = guess_supplier_from_header(lines)
    ex.set("supplier_name", sup, c)
    ex.set("customer_name", *extract_party(lines, CUSTOMER_LABELS))
    for k, (v, c) in extract_totals(lines).items():
        ex.set(k, v, c)
    ex.set("currency", *detect_currency(text))
    ex.line_items = extract_line_items(lines)
    return ex
