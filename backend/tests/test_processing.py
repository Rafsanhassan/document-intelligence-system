"""Document processing: digital PDF, OCR, images, spreadsheets, corrupted inputs."""
import zipfile

import pandas as pd
import pytest
import xlwt

from app.processing import ProcessingError, load_document
from app.processing.detect import check_content, sniff, type_from_extension
from app.processing.layout import build_lines

from .factories import INVOICE_LINES, degraded, pdf_bytes, register_xlsx, scanned_pdf, text_image, write_pdf


def test_type_detection():
    assert type_from_extension("a.PDF") == "pdf"
    assert type_from_extension("scan.tif") == "image"
    assert type_from_extension("evil.exe") is None
    assert sniff(b"%PDF-1.7") == "pdf"
    assert sniff(b"\x89PNG\r\n\x1a\n....") == "image"
    assert sniff(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1") == "xls"


def test_layout_keeps_columns_apart():
    words = [(0, 0, 50, 10, "Total"), (300, 0, 360, 10, "770.00"), (0, 20, 30, 30, "Tax"), (35, 20, 60, 30, "ID")]
    out = build_lines(words).splitlines()
    assert out[0] == "Total   770.00"
    assert out[1] == "Tax ID"


def test_digital_pdf_uses_text_layer(tmp):
    content = load_document(write_pdf(tmp / "a.pdf"), "pdf")
    assert content.page_count == 1
    assert content.pages[0].method == "text"
    assert "INV-1001" in content.text


def test_multipage_pdf_progress(tmp):
    path = write_pdf(tmp / "multi.pdf", [INVOICE_LINES, ["continued page", "more text here for page two"], INVOICE_LINES])
    seen = []
    content = load_document(path, "pdf", lambda d, t: seen.append((d, t)))
    assert content.page_count == 3
    assert seen[-1] == (3, 3)


def test_scanned_pdf_falls_back_to_ocr(tmp):
    content = load_document(scanned_pdf(tmp / "scan.pdf"), "pdf")
    page = content.pages[0]
    assert page.method == "ocr"
    assert page.confidence and page.confidence > 0.8
    assert "INV-1001" in page.text.replace(" ", "")


@pytest.mark.parametrize("ext,fmt", [("png", "PNG"), ("jpg", "JPEG"), ("tiff", "TIFF")])
def test_image_ocr(tmp, ext, fmt):
    path = tmp / f"img.{ext}"
    text_image().save(path, fmt)
    content = load_document(path, "image")
    assert "770.00" in content.text


def test_poor_quality_image_is_enhanced_and_read(tmp):
    path = tmp / "bad.jpg"
    degraded(text_image(scale=1)).save(path, "JPEG", quality=30)
    content = load_document(path, "image")
    assert "1001" in content.text


def test_multiframe_tiff(tmp):
    a, b = text_image(["Invoice No: INV-1", "Total 10.00"]), text_image(["Invoice No: INV-2", "Total 20.00"])
    path = tmp / "two.tiff"
    a.save(path, save_all=True, append_images=[b])
    content = load_document(path, "image")
    assert content.page_count == 2
    assert "INV-2" in content.pages[1].text.replace(" ", "")


def test_xlsx_multiple_sheets_and_header_detection(tmp):
    content = load_document(register_xlsx(tmp / "r.xlsx"), "xlsx")
    assert [t.name for t in content.tables] == ["Invoices", "Lines"]
    inv = content.tables[0]
    assert inv.header_row == 1  # title row + blank row above the header
    assert {"invoice_number", "total", "tax", "supplier_name"} <= set(inv.frame.columns)


def test_xls(tmp):
    wb = xlwt.Workbook()
    ws = wb.add_sheet("S")
    for j, h in enumerate(["Invoice Number", "Total", "Currency"]):
        ws.write(0, j, h)
    ws.write(1, 0, "X-1"); ws.write(1, 1, 12.5); ws.write(1, 2, "USD")
    path = tmp / "a.xls"
    wb.save(str(path))
    content = load_document(path, "xls")
    assert content.tables[0].frame.iloc[0]["total"] == 12.5


def test_csv_semicolon_and_cp1252(tmp):
    path = tmp / "a.csv"
    path.write_bytes("invoice_id;seller;gross_amount\nA-1;Caf\xe9 Ltd;1.234,50\n".encode("cp1252"))
    content = load_document(path, "csv")
    row = content.tables[0].frame.iloc[0]
    assert row["supplier_name"] == "Café Ltd"
    assert row["total"] == "1.234,50"


@pytest.mark.parametrize("name,data,ftype", [
    ("bad.pdf", b"%PDF-1.4\n" + bytes(range(256)) * 4, "pdf"),
    ("bad.png", b"\x89PNG\r\n\x1a\n" + b"\x00garbage" * 50, "image"),
    ("bad.xlsx", b"plain text pretending", "xlsx"),
    ("bad.xls", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x01" * 600, "xls"),
    ("empty.csv", b"", "csv"),
    ("mislabelled.pdf", b"\x89PNG\r\n\x1a\nnot a pdf", "pdf"),
])
def test_corrupted_files_raise_processing_error(tmp, name, data, ftype):
    path = tmp / name
    path.write_bytes(data)
    with pytest.raises(ProcessingError):
        load_document(path, ftype)


def test_zip_that_is_not_a_workbook(tmp):
    path = tmp / "z.xlsx"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("hello.txt", "hi")
    assert "not an Excel workbook" in check_content(path, "xlsx")


def test_encrypted_pdf_rejected(tmp):
    import pymupdf

    doc = pymupdf.open(stream=pdf_bytes([INVOICE_LINES]), filetype="pdf")
    path = tmp / "locked.pdf"
    doc.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="secret")
    with pytest.raises(ProcessingError, match="password"):
        load_document(path, "pdf")


def test_spreadsheet_with_only_empty_sheets(tmp):
    path = tmp / "e.xlsx"
    pd.DataFrame().to_excel(path)
    with pytest.raises(ProcessingError):
        load_document(path, "xlsx")


def test_errors_do_not_leak_server_paths(tmp):
    from app.processing import scrub_paths

    msg = "cannot identify image file 'C:\\srv\\uploads\\abc.png' or \"/var/data/x.pdf\""
    assert scrub_paths(msg) == "cannot identify image file '<file>' or '<file>'"
    path = tmp / "bad.png"
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 12)
    with pytest.raises(ProcessingError) as err:
        load_document(path, "image")
    assert str(tmp) not in str(err.value)
