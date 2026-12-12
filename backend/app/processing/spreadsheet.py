"""Spreadsheet parsing for XLSX / XLS / CSV, every sheet, with header-row detection."""
from __future__ import annotations

import csv
import io
import re
from pathlib import Path

import pandas as pd

from .types import ExtractedContent, PageText, ProcessingError, SheetTable

# canonical column -> accepted header spellings (normalised: lowercase, alnum + single spaces)
HEADER_SYNONYMS: dict[str, list[str]] = {
    "invoice_number": ["invoice number", "invoice no", "invoice num", "invoice id", "invoice", "inv no", "inv number",
                       "invoice ref", "bill no", "bill number", "document number", "doc no"],
    "invoice_date": ["invoice date", "date", "issue date", "bill date", "document date", "date of issue"],
    "supplier_name": ["supplier", "supplier name", "vendor", "vendor name", "seller", "from", "issuer"],
    "customer_name": ["customer", "customer name", "client", "client name", "buyer", "bill to", "billed to", "sold to"],
    "subtotal": ["subtotal", "sub total", "net amount", "net", "net total", "amount before tax"],
    "tax": ["tax", "vat", "gst", "tax amount", "vat amount", "sales tax", "tax total"],
    "total": ["total", "grand total", "total amount", "amount due", "invoice total", "gross amount", "gross total", "total due"],
    "currency": ["currency", "ccy", "currency code", "cur"],
    "description": ["description", "item", "item description", "product", "service", "details", "line description"],
    "quantity": ["qty", "quantity", "units", "qty."],
    "unit_price": ["unit price", "price", "rate", "unit cost", "price per unit"],
    "amount": ["amount", "line total", "line amount", "extended price", "ext price", "line value"],
}
_LOOKUP = {syn: canon for canon, syns in HEADER_SYNONYMS.items() for syn in syns}


def norm_header(value: object) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", str(value).lower())).strip()


def canonical(value: object) -> str | None:
    return _LOOKUP.get(norm_header(value))


def _read_csv(path: Path) -> dict[str, pd.DataFrame]:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover - latin-1 always decodes
        raise ProcessingError("CSV encoding not recognised")
    try:
        dialect = csv.Sniffer().sniff(text[:20000], delimiters=",;\t|")
        sep = dialect.delimiter
    except csv.Error:
        sep = ","
    try:
        df = pd.read_csv(io.StringIO(text), sep=sep, header=None, dtype=str, keep_default_na=False,
                         engine="python", on_bad_lines="warn")
    except Exception as exc:
        raise ProcessingError(f"Corrupted or unreadable CSV: {exc}") from exc
    return {"csv": df}


def _read_excel(path: Path, engine: str) -> dict[str, pd.DataFrame]:
    try:
        return pd.read_excel(path, sheet_name=None, header=None, dtype=object, engine=engine)
    except Exception as exc:
        raise ProcessingError(f"Corrupted or unreadable {path.suffix.lstrip('.').upper()} file: {exc}") from exc


def _find_header(df: pd.DataFrame) -> int | None:
    for i in range(min(len(df), 15)):
        hits = {canonical(v) for v in df.iloc[i].tolist() if str(v).strip() and str(v) != "nan"}
        hits.discard(None)
        if len(hits) >= 2:
            return i
    return None


def _cell(v: object) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        if pd.isna(v):
            return ""
        return f"{v:.2f}" if not v.is_integer() else str(int(v))
    if hasattr(v, "strftime"):
        try:
            return v.strftime("%Y-%m-%d")
        except ValueError:
            return str(v)
    s = str(v).strip()
    return "" if s.lower() in ("nan", "nat", "none") else s


def _sheet_text(df: pd.DataFrame) -> str:
    lines = []
    for row in df.itertuples(index=False):
        cells = [_cell(v) for v in row]
        while cells and not cells[-1]:
            cells.pop()
        if any(cells):
            lines.append("   ".join(c for c in cells))
    return "\n".join(lines)


def process_spreadsheet(path: Path, kind: str) -> ExtractedContent:
    if kind == "csv":
        sheets = _read_csv(path)
    elif kind == "xlsx":
        sheets = _read_excel(path, "openpyxl")
    elif kind == "xls":
        sheets = _read_excel(path, "xlrd")
    else:  # pragma: no cover
        raise ProcessingError(f"Unsupported spreadsheet type {kind}")

    out = ExtractedContent(page_count=len(sheets))
    for idx, (name, df) in enumerate(sheets.items(), start=1):
        df = df.dropna(how="all").dropna(axis=1, how="all")
        if df.empty:
            out.warnings.append(f"Sheet '{name}' is empty")
            out.pages.append(PageText(idx, f"sheet: {name}", "sheet", ""))
            continue
        out.pages.append(PageText(idx, f"sheet: {name}", "sheet", _sheet_text(df)))
        header = _find_header(df)
        if header is None:
            out.tables.append(SheetTable(str(name), None))
            continue
        cols = []
        seen: set[str] = set()
        for v in df.iloc[header].tolist():
            c = canonical(v) or f"x_{norm_header(v) or 'col'}"
            while c in seen:
                c += "_"
            seen.add(c)
            cols.append(c)
        body = df.iloc[header + 1:].copy()
        body.columns = cols
        body = body.reset_index(drop=True)
        body.index = body.index + header + 2  # 1-based spreadsheet row numbers
        out.tables.append(SheetTable(str(name), body, header))
    if not any(p.text for p in out.pages):
        raise ProcessingError("Spreadsheet contains no data")
    return out
