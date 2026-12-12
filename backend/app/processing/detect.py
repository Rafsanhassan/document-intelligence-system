"""File type detection from extension + magic bytes."""
from __future__ import annotations

import zipfile
from pathlib import Path

ALLOWED_EXTENSIONS = {
    ".pdf": "pdf",
    ".jpg": "image",
    ".jpeg": "image",
    ".png": "image",
    ".tif": "image",
    ".tiff": "image",
    ".xlsx": "xlsx",
    ".xls": "xls",
    ".csv": "csv",
}

MIME_TYPES = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".csv": "text/csv",
}


def type_from_extension(filename: str) -> str | None:
    return ALLOWED_EXTENSIONS.get(Path(filename).suffix.lower())


def sniff(head: bytes) -> str | None:
    """Return the file type implied by the first bytes, or None when unknown."""
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n") or head.startswith(b"\xff\xd8\xff"):
        return "image"
    if head.startswith(b"II*\x00") or head.startswith(b"MM\x00*"):
        return "image"
    if head.startswith(b"PK\x03\x04"):
        return "xlsx"
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "xls"
    if head and b"\x00" not in head[:4096]:
        return "csv"
    return None


def check_content(path: Path, declared: str) -> str | None:
    """Return an error message when the file content does not match its declared type."""
    with open(path, "rb") as fh:
        head = fh.read(8192)
    if not head:
        return "File is empty"
    actual = sniff(head)
    if declared == "pdf" and b"%PDF" in head[:1024]:  # some PDFs carry junk before the header
        return None
    if actual != declared:
        return f"File content does not match its .{path.suffix.lstrip('.').lower()} extension (corrupted or mislabelled file)"
    if declared == "xlsx":
        try:
            with zipfile.ZipFile(path) as zf:
                names = set(zf.namelist())
                if "xl/workbook.xml" not in names:
                    return "ZIP archive is not an Excel workbook"
                if sum(i.file_size for i in zf.infolist()) > 1_000_000_000:
                    return "Workbook expands to more than 1 GB (rejected as a possible zip bomb)"
        except zipfile.BadZipFile:
            return "Corrupted XLSX file (bad ZIP structure)"
    return None
