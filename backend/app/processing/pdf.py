"""PDF text extraction. Digital pages use the embedded text layer; scanned pages are rendered and OCR'd.

Pages are streamed one at a time so a 1,000-page file never sits in memory as images, and a broken
page is recorded and skipped instead of failing the whole document.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

import pymupdf as fitz
import numpy as np

from .layout import build_lines
from .ocr import ocr_image
from .types import ExtractedContent, PageText, ProcessingError

ProgressFn = Callable[[int, int], None]


def process_pdf(path: Path, *, min_chars: int = 25, dpi: int = 200, retry_below: float = 0.85,
                max_pages: int = 5000, on_progress: ProgressFn | None = None) -> ExtractedContent:
    try:
        doc = fitz.open(path)
    except Exception as exc:  # fitz raises several types for broken files
        raise ProcessingError(f"Corrupted or unreadable PDF: {exc}") from exc
    with doc:
        if doc.needs_pass:
            raise ProcessingError("PDF is password-protected")
        total = doc.page_count
        if total == 0:
            raise ProcessingError("PDF has no pages")
        if total > max_pages:
            raise ProcessingError(f"PDF has {total} pages; the limit is {max_pages}")
        out = ExtractedContent(page_count=total)
        for i in range(total):
            n = i + 1
            try:
                page = doc.load_page(i)
                words = [(w[0], w[1], w[2], w[3], w[4]) for w in page.get_text("words")]
                text = build_lines(words)
                if len(text.strip()) >= min_chars:
                    out.pages.append(PageText(n, f"page {n}", "text", text))
                else:
                    pix = page.get_pixmap(dpi=dpi, colorspace=fitz.csRGB, alpha=False)
                    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
                    ocr_text, conf = ocr_image(img, retry_below)
                    merged = ocr_text if len(ocr_text) >= len(text) else text
                    out.pages.append(PageText(n, f"page {n}", "ocr", merged, conf))
                    if conf and conf < 0.6:
                        out.warnings.append(f"Page {n}: low OCR confidence ({conf:.2f})")
            except Exception as exc:
                out.pages.append(PageText(n, f"page {n}", "failed", ""))
                out.warnings.append(f"Page {n} could not be read: {exc}")
            if on_progress:
                on_progress(n, total)
        if all(p.method == "failed" for p in out.pages):
            raise ProcessingError("No page of the PDF could be read")
        return out
