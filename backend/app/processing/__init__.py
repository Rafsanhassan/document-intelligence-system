"""Turn an uploaded file into text pages (and tables for spreadsheets)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

from ..config import get_settings
from .detect import check_content
from .images import process_image
from .pdf import process_pdf
from .spreadsheet import process_spreadsheet
from .types import ExtractedContent, ProcessingError

__all__ = ["load_document", "ExtractedContent", "ProcessingError"]


_PATH_RE = re.compile(r"""(['"])(?:[A-Za-z]:)?[^'"]*[\\/][^'"]*\1""")


def scrub_paths(message: str) -> str:
    """Remove server file-system paths from messages that reach API clients."""
    return _PATH_RE.sub("'<file>'", message)


def load_document(path: Path, file_type: str, on_progress: Callable[[int, int], None] | None = None) -> ExtractedContent:
    try:
        content = _load(path, file_type, on_progress)
    except ProcessingError as exc:
        raise ProcessingError(scrub_paths(str(exc))) from exc
    content.warnings = [scrub_paths(w) for w in content.warnings]
    return content


def _load(path: Path, file_type: str, on_progress: Callable[[int, int], None] | None) -> ExtractedContent:
    s = get_settings()
    problem = check_content(path, file_type)
    if problem:
        raise ProcessingError(problem)
    if file_type == "pdf":
        return process_pdf(path, min_chars=s.pdf_text_min_chars, dpi=s.ocr_dpi, retry_below=s.ocr_retry_confidence,
                           max_pages=s.max_pdf_pages, on_progress=on_progress)
    if file_type == "image":
        return process_image(path, retry_below=s.ocr_retry_confidence, on_progress=on_progress)
    if file_type in ("xlsx", "xls", "csv"):
        return process_spreadsheet(path, file_type)
    raise ProcessingError(f"Unsupported file type: {file_type}")
