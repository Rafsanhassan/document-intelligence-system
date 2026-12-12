"""Small in-test document builders."""
from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

INVOICE_LINES = [
    "Northwind Components Ltd",
    "INVOICE",
    "Invoice No: INV-1001",
    "Invoice Date: 2026-03-15",
    "Bill To: Orion Manufacturing Inc",
    "",
    "Description            Qty     Unit Price     Amount",
    "Network switch         2       150.00         300.00",
    "Consulting hours       5       80.00          400.00",
    "",
    "Subtotal                                      700.00",
    "Tax (10%)                                     70.00",
    "Total Due                                     USD 770.00",
]


def pdf_bytes(pages: list[list[str]]) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    for lines in pages:
        y = 800
        for ln in lines:
            x = 50
            for part in ln.split("  "):
                if part.strip():
                    c.drawString(x, y, part.strip())
                x += max(len(part), 1) * 6.2 + 12
            y -= 18
        c.showPage()
    c.save()
    return buf.getvalue()


def write_pdf(path: Path, pages: list[list[str]] | None = None) -> Path:
    path.write_bytes(pdf_bytes(pages or [INVOICE_LINES]))
    return path


def text_image(lines: list[str] | None = None, scale: int = 2) -> Image.Image:
    lines = lines or INVOICE_LINES
    try:
        font = ImageFont.truetype("arial.ttf", 16 * scale)
    except OSError:
        font = ImageFont.load_default()
    img = Image.new("RGB", (900 * scale, (len(lines) * 26 + 60) * scale), "white")
    d = ImageDraw.Draw(img)
    for i, ln in enumerate(lines):
        d.text((30 * scale, (30 + i * 26) * scale), ln, fill="black", font=font)
    return img


def degraded(img: Image.Image) -> Image.Image:
    g = img.convert("L").rotate(1.5, expand=True, fillcolor=255).filter(ImageFilter.GaussianBlur(1.0))
    arr = np.asarray(g).astype(np.float32) + np.random.default_rng(0).normal(0, 14, g.size[::-1])
    g = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    buf = io.BytesIO()
    g.save(buf, "JPEG", quality=35)
    return Image.open(io.BytesIO(buf.getvalue())).convert("RGB")


def scanned_pdf(path: Path, img: Image.Image | None = None) -> Path:
    (img or text_image()).save(path, "PDF", resolution=150)
    return path


def register_xlsx(path: Path) -> Path:
    head = pd.DataFrame([
        {"Invoice No": "INV-1001", "Invoice Date": "2026-03-15", "Supplier": "Northwind Components Ltd",
         "Customer": "Orion Manufacturing Inc", "Subtotal": 700, "VAT": 70, "Total": 770, "Currency": "USD"},
        {"Invoice No": "INV-1002", "Invoice Date": "2026-03-16", "Supplier": "Bluepeak Logistics",
         "Customer": "Harbor Construction LLC", "Subtotal": 100, "VAT": 20, "Total": 120, "Currency": "EUR"},
    ])
    lines = pd.DataFrame([
        {"Invoice No": "INV-1001", "Description": "Network switch", "Qty": 2, "Unit Price": 150, "Amount": 300},
        {"Invoice No": "INV-1001", "Description": "Consulting hours", "Qty": 5, "Unit Price": 80, "Amount": 400},
        {"Invoice No": "INV-1002", "Description": "Freight", "Qty": 1, "Unit Price": 100, "Amount": 100},
    ])
    with pd.ExcelWriter(path) as xw:
        pd.DataFrame([["Accounts payable export"], []]).to_excel(xw, sheet_name="Invoices", index=False, header=False)
        head.to_excel(xw, sheet_name="Invoices", index=False, startrow=2)
        lines.to_excel(xw, sheet_name="Lines", index=False)
    return path
