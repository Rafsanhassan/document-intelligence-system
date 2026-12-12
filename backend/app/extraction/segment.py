"""Split a multi-page document into invoices.

Large PDFs often hold many invoices back to back. A page starts a new invoice when it carries an
invoice number different from the current group's, or a "Page 1 of N" marker; pages with neither
are continuation pages of the current invoice.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .normalize import norm_invoice_number
from .rules import extract_invoice_number

PAGE_ONE = re.compile(r"\bpage\s*1\s*(?:of|/)\s*\d+", re.I)


@dataclass
class Segment:
    pages: list[int]
    text: str

    @property
    def ref(self) -> str:
        if len(self.pages) == 1:
            return f"page {self.pages[0]}"
        return f"pages {self.pages[0]}-{self.pages[-1]}"


def segment_pages(pages: list[tuple[int, str]]) -> list[Segment]:
    segments: list[Segment] = []
    current_no: str | None = None
    for number, text in pages:
        if not text.strip():
            if segments:
                segments[-1].pages.append(number)
            continue
        lines = [ln for ln in text.splitlines() if ln.strip()]
        inv, conf = extract_invoice_number(lines[:40])
        inv_norm = norm_invoice_number(inv) if conf >= 0.8 else None
        starts_new = (
            not segments
            or (inv_norm is not None and current_no is not None and inv_norm != current_no)
            or (PAGE_ONE.search(text) is not None and len(segments[-1].pages) > 0 and current_no is not None and inv_norm != current_no)
            or (inv_norm is not None and current_no is None and _looks_complete(segments[-1].text))
        )
        if starts_new:
            segments.append(Segment([number], text))
            current_no = inv_norm
        else:
            segments[-1].pages.append(number)
            segments[-1].text += "\n" + text
            current_no = current_no or inv_norm
    return segments


def _looks_complete(text: str) -> bool:
    return bool(re.search(r"\b(?:grand\s*total|amount\s*due|total\s*due|balance\s*due)\b", text, re.I))
