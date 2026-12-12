from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd


class ProcessingError(Exception):
    """A permanent failure (corrupted, encrypted or unsupported file). Retrying will not help."""


@dataclass
class PageText:
    number: int
    label: str
    method: str  # text | ocr | sheet | failed
    text: str
    confidence: float | None = None


@dataclass
class SheetTable:
    name: str
    frame: pd.DataFrame | None  # with normalised header, None when no header row was recognised
    header_row: int | None = None


@dataclass
class ExtractedContent:
    pages: list[PageText] = field(default_factory=list)
    tables: list[SheetTable] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    page_count: int = 0

    @property
    def text(self) -> str:
        return "\n\n".join(p.text for p in self.pages if p.text)
