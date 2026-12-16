"""Parsing helpers for amounts, dates, currencies and identifiers."""
from __future__ import annotations

import re
from datetime import date, datetime

from dateutil import parser as dateparser

from ..config import get_settings

CURRENCY_CODES = ["USD", "EUR", "GBP", "JPY", "INR", "BDT", "CAD", "AUD", "CHF", "CNY", "SGD", "AED", "SAR", "NZD",
                  "HKD", "SEK", "NOK", "DKK", "ZAR", "MYR", "PKR", "LKR", "NPR", "THB", "IDR", "PHP", "KRW", "BRL", "MXN"]
SYMBOLS = {"US$": "USD", "C$": "CAD", "CA$": "CAD", "A$": "AUD", "AU$": "AUD", "S$": "SGD", "NZ$": "NZD",
           "€": "EUR", "£": "GBP", "¥": "JPY", "₹": "INR", "৳": "BDT", "Tk": "BDT", "$": "USD"}

AMOUNT_RE = re.compile(
    r"\(?-?\s?(?:[A-Z]{3}\s?)?(?:US\$|[A-Z]{1,2}\$|[$€£¥₹৳])?\s?"
    r"(?:\d{1,3}(?:[,.  ]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)\)?"
)

DATE_PATTERNS = [
    r"\d{4}-\d{1,2}-\d{1,2}",
    r"\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}",
    r"\d{1,2}(?:st|nd|rd|th)?\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?,?\s+\d{4}",
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}",
]
DATE_RE = re.compile("|".join(f"(?:{p})" for p in DATE_PATTERNS), re.IGNORECASE)


def parse_amount(raw: object) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return None if raw != raw else round(float(raw), 2)  # NaN check
    s = str(raw).strip()
    if not s:
        return None
    negative = s.startswith("(") and s.endswith(")") or "-" in s[:3]
    s = re.sub(r"[^\d,.]", "", s.replace(" ", "").replace(" ", ""))
    if not s or not re.search(r"\d", s):
        return None
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):  # 1.234,56
            s = s.replace(".", "").replace(",", ".")
        else:  # 1,234.56
            s = s.replace(",", "")
    elif "," in s:
        head, _, tail = s.rpartition(",")
        s = f"{head.replace(',', '')}.{tail}" if len(tail) in (1, 2) else s.replace(",", "")
    elif s.count(".") > 1:
        head, _, tail = s.rpartition(".")
        s = f"{head.replace('.', '')}.{tail}" if len(tail) in (1, 2) else s.replace(".", "")
    try:
        val = float(s)
    except ValueError:
        return None
    return round(-val if negative else val, 2)


def find_amounts(text: str) -> list[str]:
    out = []
    for m in AMOUNT_RE.finditer(text):
        tok = m.group(0).strip()
        if re.search(r"\d", tok):
            out.append(tok)
    return out


def parse_date(raw: object, dayfirst: bool | None = None) -> str | None:
    """Return ISO yyyy-mm-dd or None. Ambiguous d/m order defaults to the DATE_ORDER setting unless one part is > 12."""
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.date().isoformat()
    if isinstance(raw, date):
        return raw.isoformat()
    s = str(raw).strip()
    if not s:
        return None
    s = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", s)
    if dayfirst is None:
        m = re.match(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-]\d{2,4}$", s)
        dayfirst = bool(m and (int(m.group(1)) > 12 or (int(m.group(2)) <= 12 and get_settings().date_order.upper() == "DMY")))
    try:
        d = dateparser.parse(s, dayfirst=dayfirst, yearfirst=bool(re.match(r"^\d{4}", s)), fuzzy=False)
    except (ValueError, OverflowError, TypeError):
        return None
    if not (1980 <= d.year <= 2100):
        return None
    return d.date().isoformat()


def infer_dayfirst(text: str) -> bool | None:
    """Day/month order used by a document, taken from any numeric date where one part is above 12. None = unknown."""
    votes = set()
    for a, b in re.findall(r"(?<![\d/.\-])(\d{1,2})[/.\-](\d{1,2})[/.\-](?:19|20)\d{2}(?!\d)", text):
        if 12 < int(a) <= 31 and int(b) <= 12:
            votes.add(True)
        elif 12 < int(b) <= 31 and int(a) <= 12:
            votes.add(False)
    return votes.pop() if len(votes) == 1 else None


def is_day_month_swap(a: str | None, b: str | None) -> bool:
    if not a or not b or a == b:
        return False
    (y1, m1, d1), (y2, m2, d2) = a.split("-"), b.split("-")
    return y1 == y2 and m1 == d2 and d1 == m2


def date_is_ambiguous(raw: str) -> bool:
    m = re.match(r"^\s*(\d{1,2})[/.\-](\d{1,2})[/.\-]\d{2,4}", raw)
    return bool(m and int(m.group(1)) <= 12 and int(m.group(2)) <= 12 and m.group(1) != m.group(2))


def all_dates(text: str) -> set[str]:
    out: set[str] = set()
    for m in DATE_RE.finditer(text):
        for df in (False, True):
            iso = parse_date(m.group(0), dayfirst=df)
            if iso:
                out.add(iso)
    return out


def detect_currency(text: str) -> tuple[str | None, float]:
    codes = re.findall(r"\b(" + "|".join(CURRENCY_CODES) + r")\b", text)
    if codes:
        best = max(set(codes), key=codes.count)
        return best, 0.95
    for sym in sorted(SYMBOLS, key=len, reverse=True):
        if sym == "Tk":
            if re.search(r"\bTk\.?\s?\d", text):
                return "BDT", 0.8
            continue
        if sym in text:
            return SYMBOLS[sym], 0.9 if sym != "$" else 0.7
    return None, 0.0


def normalize_currency(value: object) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    if s.upper() in CURRENCY_CODES:
        return s.upper()
    return SYMBOLS.get(s)


def norm_text(s: str | None) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", (s or "").lower())).strip()


def norm_invoice_number(s: str | None) -> str | None:
    if not s:
        return None
    n = re.sub(r"[^A-Z0-9]", "", s.upper())
    return n or None
