"""Generate the labelled evaluation dataset (deterministic, seed 42).

Writes files plus labels.json into data/eval/. Every value in labels.json is what is printed on the
document, so the labels are ground truth for extraction. Invoices with deliberate defects (wrong total,
missing date, duplicates, conflicting register entries) carry the validation codes they should trigger.

    python scripts/generate_dataset.py [--out ../data/eval] [--bulk-pages 300]
"""
from __future__ import annotations

import argparse
import io
import json
import random
import shutil
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pymupdf
from PIL import Image, ImageEnhance, ImageFilter
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

SUPPLIERS = ["Northwind Components Ltd", "Bluepeak Logistics", "Riverside Office Supply Co", "Helios Energy Systems",
             "Granite and Oak Furniture", "Summit Data Services", "Crescent Foods Ltd", "Atlas Industrial Parts",
             "Lumen Print Works", "Cobalt Network Solutions"]
CUSTOMERS = ["Brightline Retail Group", "Meridian Health Partners", "Orion Manufacturing Inc", "Lakeside Hospitality Ltd",
             "Vertex Software GmbH", "Harbor Construction LLC", "Evergreen Schools Trust", "Pinnacle Finance Corp"]
CATALOG = [("Office chair ergonomic", 89, 240), ("Laser printer toner", 35, 120), ("A4 paper ream", 4, 9),
           ("Network switch 24 port", 150, 420), ("Consulting hours", 60, 180), ("Cloud hosting monthly", 40, 900),
           ("Delivery charge", 10, 60), ("Steel bolts box", 8, 30), ("LED panel light", 18, 75), ("Annual support plan", 300, 2400),
           ("Standing desk", 220, 640), ("USB-C docking station", 70, 210), ("Catering service", 120, 950),
           ("Safety helmets", 12, 40), ("Software licence seat", 25, 300), ("Freight handling", 45, 380)]
CURRENCIES = {"USD": "$", "EUR": "€", "GBP": "£", "BDT": "Tk"}
TODAY = date(2026, 12, 1)


@dataclass
class Inv:
    number: str
    date: date | None
    supplier: str
    customer: str
    currency: str
    items: list[dict]
    tax_rate: float
    printed_total_delta: float = 0.0
    expected_issues: list[str] = field(default_factory=list)

    @property
    def subtotal(self) -> float:
        return round(sum(i["amount"] for i in self.items), 2)

    @property
    def tax(self) -> float:
        return round(self.subtotal * self.tax_rate, 2)

    @property
    def total(self) -> float:
        return round(self.subtotal + self.tax + self.printed_total_delta, 2)

    def label(self) -> dict:
        return {
            "invoice_number": self.number,
            "invoice_date": self.date.isoformat() if self.date else None,
            "supplier_name": self.supplier,
            "customer_name": self.customer,
            "subtotal": self.subtotal,
            "tax": self.tax,
            "total": self.total,
            "currency": self.currency,
            "line_items": [{k: i[k] for k in ("description", "quantity", "unit_price", "amount")} for i in self.items],
            "expected_issues": self.expected_issues,
        }


def make_invoice(rng: random.Random, n: int, n_items: int | None = None, **kw) -> Inv:
    style = n % 3
    number = [f"INV-{2026000 + n}", f"NW/{2026}/{n:04d}", f"A{50000 + n * 7}"][style]
    sup, cus = rng.choice(SUPPLIERS), rng.choice(CUSTOMERS)
    items = []
    for _ in range(n_items or rng.randint(1, 7)):
        desc, lo, hi = rng.choice(CATALOG)
        qty = rng.randint(1, 25)
        unit = round(rng.uniform(lo, hi), 2)
        items.append({"description": desc, "quantity": float(qty), "unit_price": unit, "amount": round(qty * unit, 2)})
    d = TODAY - timedelta(days=rng.randint(1, 600))
    inv = Inv(number, d, sup, cus, rng.choice(list(CURRENCIES)), items, rng.choice([0.05, 0.1, 0.15, 0.2]))
    for k, v in kw.items():
        setattr(inv, k, v)
    return inv


def money(v: float, cur: str, style: int) -> str:
    if style == 1 and cur == "EUR":
        s = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return f"€{s}"
    if style == 1:
        return f"{CURRENCIES[cur]}{v:,.2f}" if cur != "BDT" else f"Tk {v:,.2f}"
    return f"{v:,.2f}"


def fmt_date(d: date, style: int) -> str:
    return [d.strftime("%m/%d/%Y"), d.strftime("%d %b %Y"), d.isoformat()][style]


# ---------------------------------------------------------------- PDF rendering
ROWS_PER_PAGE = 18


def draw_invoice(c: canvas.Canvas, inv: Inv, style: int) -> None:
    W, H = A4
    pages = [inv.items[i:i + ROWS_PER_PAGE] for i in range(0, len(inv.items), ROWS_PER_PAGE)] or [[]]
    for pno, chunk in enumerate(pages, start=1):
        y = H - 60
        if style == 0:  # classic
            c.setFont("Helvetica-Bold", 18); c.drawString(50, y, inv.supplier)
            c.setFont("Helvetica-Bold", 22); c.drawRightString(W - 50, y, "INVOICE")
            c.setFont("Helvetica", 10); y -= 30
            c.drawRightString(W - 50, y, f"Invoice No: {inv.number}"); y -= 15
            if inv.date:
                c.drawRightString(W - 50, y, f"Invoice Date: {fmt_date(inv.date, 0)}")
            c.drawRightString(W - 50, y - 15, f"Due Date: {fmt_date(inv.date + timedelta(days=30), 0) if inv.date else 'on receipt'}")
            c.drawString(50, y, "Bill To:"); c.drawString(50, y - 15, inv.customer); y -= 60
            cols = [(50, "Description"), (330, "Qty"), (400, "Unit Price"), (500, "Amount")]
        elif style == 1:  # modern two-column
            c.setFont("Helvetica-Bold", 20); c.drawString(50, y, "TAX INVOICE"); y -= 35
            c.setFont("Helvetica-Bold", 10); c.drawString(50, y, "From:"); c.drawString(320, y, "Bill To:"); y -= 15
            c.setFont("Helvetica", 10); c.drawString(50, y, inv.supplier); c.drawString(320, y, inv.customer); y -= 30
            c.drawString(50, y, f"Invoice #: {inv.number}")
            if inv.date:
                c.drawString(320, y, f"Date: {fmt_date(inv.date, 1)}")
            y -= 35
            cols = [(50, "Item"), (330, "Quantity"), (400, "Rate"), (500, "Total")]
        else:  # compact / receipt-like
            c.setFont("Helvetica-Bold", 16); c.drawCentredString(W / 2, y, inv.supplier.upper()); y -= 30
            c.setFont("Helvetica", 10)
            c.drawString(50, y, f"Bill No: {inv.number}")
            if inv.date:
                c.drawRightString(W - 50, y, f"Dated: {fmt_date(inv.date, 2)}")
            y -= 15; c.drawString(50, y, f"Customer: {inv.customer}"); y -= 35
            cols = [(50, "Particulars"), (330, "Qty"), (400, "Price"), (500, "Amount")]
        if len(pages) > 1:
            c.setFont("Helvetica", 8); c.drawRightString(W - 50, 30, f"Page {pno} of {len(pages)}")
            if pno > 1:
                c.drawString(50, 30, f"Invoice No: {inv.number} (continued)")
        c.setFont("Helvetica-Bold", 10)
        for x, t in cols:
            c.drawString(x, y, t)
        c.line(50, y - 4, W - 50, y - 4); y -= 20
        c.setFont("Helvetica", 10)
        for it in chunk:
            c.drawString(50, y, it["description"])
            c.drawString(330, y, f"{int(it['quantity'])}")
            c.drawString(400, y, f"{it['unit_price']:,.2f}")
            c.drawString(500, y, f"{it['amount']:,.2f}")
            y -= 18
        if pno == len(pages):
            y -= 10; c.line(330, y + 8, W - 50, y + 8)
            labels = [("Subtotal", "Tax ({:.0f}%)", "Total Due"), ("Sub Total", "VAT {:.0f}%", "Grand Total"),
                      ("Net Amount", "GST {:.0f}%", "Amount Payable")][style]
            c.drawString(330, y - 5, labels[0]); c.drawString(470, y - 5, money(inv.subtotal, inv.currency, style)); y -= 18
            c.drawString(330, y - 5, labels[1].format(inv.tax_rate * 100)); c.drawString(470, y - 5, money(inv.tax, inv.currency, style)); y -= 18
            c.setFont("Helvetica-Bold", 11)
            total_txt = money(inv.total, inv.currency, style)
            c.drawString(330, y - 5, labels[2]); c.drawString(470, y - 5, f"{inv.currency} {total_txt}" if style != 1 else total_txt)
            c.setFont("Helvetica", 8); c.drawString(50, 60, "Payment terms: 30 days. Thank you for your business.")
        c.showPage()


def draw_heldout(c: canvas.Canvas, inv: Inv) -> None:
    """Held-out layout: labels and structure the rule extractor was NOT written against (no tuning on it)."""
    W, H = A4
    y = H - 50
    c.setFont("Helvetica", 9); c.drawString(50, y, "Seller")
    c.drawString(300, y, "Buyer"); y -= 14
    c.setFont("Helvetica-Bold", 12); c.drawString(50, y, inv.supplier); c.drawString(300, y, inv.customer); y -= 40
    c.setFont("Helvetica-Bold", 16); c.drawString(50, y, "Statement of charges"); y -= 24
    c.setFont("Helvetica", 10)
    c.drawString(50, y, f"Reference {inv.number}")
    if inv.date:
        c.drawString(300, y, f"Issued {inv.date.strftime('%B %d, %Y')}")
    y -= 30
    c.setFont("Helvetica-Bold", 10)
    for x, t in [(50, "#"), (70, "Service"), (320, "Hours"), (390, "Hourly rate"), (490, "Line value")]:
        c.drawString(x, y, t)
    y -= 18; c.setFont("Helvetica", 10)
    for k, it in enumerate(inv.items, start=1):
        c.drawString(50, y, str(k)); c.drawString(70, y, it["description"]); c.drawString(320, y, f"{int(it['quantity'])}")
        c.drawString(390, y, f"{it['unit_price']:.2f}"); c.drawString(490, y, f"{it['amount']:.2f}"); y -= 16
    y -= 20
    c.drawString(320, y, "Amount excl. VAT"); c.drawString(490, y, f"{inv.subtotal:.2f}"); y -= 16
    c.drawString(320, y, f"VAT amount ({inv.tax_rate * 100:.0f}%)"); c.drawString(490, y, f"{inv.tax:.2f}"); y -= 16
    c.setFont("Helvetica-Bold", 11); c.drawString(320, y, f"To pay ({inv.currency})"); c.drawString(490, y, f"{inv.total:.2f}")
    c.showPage()


def write_pdf(path: Path, invoices: list[tuple[Inv, int]]) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    for inv, style in invoices:
        draw_invoice(c, inv, style)
    c.save()


def pdf_to_images(pdf_bytes: bytes, dpi: int = 150) -> list[Image.Image]:
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        out = []
        for page in doc:
            pix = page.get_pixmap(dpi=dpi)
            out.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
        return out


def degrade(img: Image.Image, rng: random.Random, level: str = "medium") -> Image.Image:
    p = {"light": (0.8, 0.4, 6, 75), "medium": (1.8, 0.8, 12, 50), "heavy": (3.0, 1.3, 22, 25)}[level]
    angle, blur, noise, quality = p
    img = img.convert("L")
    img = img.rotate(rng.uniform(-angle, angle), expand=True, fillcolor=255, resample=Image.BICUBIC)
    img = img.filter(ImageFilter.GaussianBlur(blur))
    arr = np.asarray(img).astype(np.float32)
    arr += np.random.default_rng(rng.randint(0, 10**6)).normal(0, noise, arr.shape)
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    img = ImageEnhance.Contrast(img).enhance(0.75 if level != "light" else 0.9)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return Image.open(io.BytesIO(buf.getvalue())).convert("RGB")


def images_to_pdf(path: Path, images: list[Image.Image]) -> None:
    images[0].save(path, "PDF", save_all=True, append_images=images[1:], resolution=150)


def single_pdf_bytes(inv: Inv, style: int) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    draw_invoice(c, inv, style)
    c.save()
    return buf.getvalue()


# ---------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[2] / "data" / "eval"))
    ap.add_argument("--bulk-pages", type=int, default=300)
    args = ap.parse_args()
    out = Path(args.out)
    if out.exists():
        shutil.rmtree(out)
    for sub in ("digital_pdf", "scanned_pdf", "image", "spreadsheet", "multi_invoice", "corrupted", "bulk", "heldout"):
        (out / sub).mkdir(parents=True)

    rng = random.Random(42)
    labels: list[dict] = []
    n = 0

    def add(file: str, category: str, invs: list[Inv], expect: str = "success"):
        labels.append({"file": file, "category": category, "expect": expect, "invoices": [i.label() for i in invs]})

    # 1. digital PDFs (15): 3 layouts; some with defects
    register_source: list[Inv] = []
    for k in range(15):
        n += 1
        inv = make_invoice(rng, n)
        if k == 3:
            inv.printed_total_delta = 25.0
            inv.expected_issues = ["TOTAL_MISMATCH"]
        if k == 7:
            inv.date = None
            inv.expected_issues = ["MISSING_FIELD"]
        f = f"digital_pdf/invoice_{n:03d}.pdf"
        write_pdf(out / f, [(inv, k % 3)])
        add(f, "digital_pdf", [inv])
        if k < 10 and k not in (3, 7):
            register_source.append(inv)
    dup_of = register_source[0]

    # 2. scanned PDFs (8): rendered, degraded, re-embedded as images
    for k in range(8):
        n += 1
        inv = make_invoice(rng, n)
        imgs = [degrade(im, rng, "light" if k < 4 else "medium") for im in pdf_to_images(single_pdf_bytes(inv, k % 3))]
        f = f"scanned_pdf/scan_{n:03d}.pdf"
        images_to_pdf(out / f, imgs)
        add(f, "scanned_pdf", [inv])

    # 3. images (13): PNG / JPG / TIFF at three quality levels, plus a duplicate of a digital invoice
    for k in range(12):
        n += 1
        inv = make_invoice(rng, n)
        level = ["light", "medium", "heavy"][k % 3] if k < 9 else "medium"
        img = degrade(pdf_to_images(single_pdf_bytes(inv, k % 3), dpi=170)[0], rng, level)
        ext = ["png", "jpg", "tiff"][k % 3]
        f = f"image/photo_{n:03d}_{level}.{ext}"
        img.save(out / f, quality=60) if ext == "jpg" else img.save(out / f, compression="tiff_deflate") if ext == "tiff" else img.save(out / f, optimize=True)
        add(f, f"image_{level}", [inv])
    dup = Inv(**{**dup_of.__dict__, "expected_issues": ["DUPLICATE_INVOICE"]})
    img = degrade(pdf_to_images(single_pdf_bytes(dup, 0), dpi=170)[0], rng, "light")
    img.save(out / "image/resubmitted_copy.png")
    add("image/resubmitted_copy.png", "image_light", [dup])

    # 4. multi-invoice PDF (10 invoices, some spanning 2 pages)
    multi = []
    for k in range(10):
        n += 1
        multi.append((make_invoice(rng, n, n_items=rng.choice([3, 5, 24]) if k % 4 == 0 else None), k % 3))
    write_pdf(out / "multi_invoice/batch_10_invoices.pdf", multi)
    add("multi_invoice/batch_10_invoices.pdf", "multi_invoice_pdf", [i for i, _ in multi])

    # 5. spreadsheets
    # 5a. XLSX register: invoice sheet + line items sheet + a notes sheet; mirrors 8 digital PDFs (2 conflicting)
    reg_invs = []
    for k, src in enumerate(register_source):
        r = Inv(**{**src.__dict__, "items": list(src.items), "expected_issues": []})
        if k in (2, 5):
            r.printed_total_delta = 100.0
            r.expected_issues = ["CROSS_SOURCE_MISMATCH", "TOTAL_MISMATCH"]
        reg_invs.append(r)
    head = pd.DataFrame([{"Invoice No": r.number, "Invoice Date": r.date, "Supplier": r.supplier, "Customer": r.customer,
                          "Subtotal": r.subtotal, "VAT": r.tax, "Total": r.total, "Currency": r.currency} for r in reg_invs])
    lines = pd.DataFrame([{"Invoice No": r.number, "Description": it["description"], "Qty": it["quantity"],
                           "Unit Price": it["unit_price"], "Amount": it["amount"]} for r in reg_invs for it in r.items])
    with pd.ExcelWriter(out / "spreadsheet/ap_register.xlsx") as xw:
        head.to_excel(xw, sheet_name="Invoices", index=False)
        lines.to_excel(xw, sheet_name="Line Items", index=False)
        pd.DataFrame({"Notes": ["Accounts payable register", "Exported from finance system"]}).to_excel(xw, sheet_name="Notes", index=False)
    add("spreadsheet/ap_register.xlsx", "spreadsheet_xlsx", reg_invs)

    # 5b. XLS, one row per line item with header values repeated, no subtotal column
    xls_invs = []
    for _ in range(5):
        n += 1
        xls_invs.append(make_invoice(rng, n))
    rows = []
    for r in xls_invs:
        for it in r.items:
            rows.append([r.number, r.date.strftime("%d/%m/%Y") if r.date.day > 12 else r.date.isoformat(), r.supplier,
                         r.customer, it["description"], it["quantity"], it["unit_price"], it["amount"], r.tax, r.total, r.currency])
    import xlwt

    wb = xlwt.Workbook()
    ws = wb.add_sheet("Lines")
    hdr = ["Invoice Number", "Date", "Vendor", "Client", "Description", "Quantity", "Rate", "Line Total", "Tax", "Grand Total", "Currency"]
    for j, h in enumerate(hdr):
        ws.write(0, j, h)
    for i, row in enumerate(rows, start=1):
        for j, v in enumerate(row):
            ws.write(i, j, v)
    wb.save(str(out / "spreadsheet/vendor_lines.xls"))
    labs = []
    for r in xls_invs:
        lab = r.label()
        lab["subtotal"] = None  # not present in this file
        labs.append(lab)
    labels.append({"file": "spreadsheet/vendor_lines.xls", "category": "spreadsheet_xls", "expect": "success", "invoices": labs})

    # 5c. CSV export, semicolon separated, decimal comma, title row above the header
    csv_invs = []
    for _ in range(10):
        n += 1
        csv_invs.append(make_invoice(rng, n))
    csv_invs[4].printed_total_delta = -40.0
    csv_invs[4].expected_issues = ["TOTAL_MISMATCH"]
    dec = lambda v: f"{v:.2f}".replace(".", ",")  # noqa: E731
    text = "Invoice export;;;;;;;\n" + "invoice_id;invoice_date;seller;buyer;net_amount;tax_amount;gross_amount;ccy\n"
    for r in csv_invs:
        text += f"{r.number};{r.date.isoformat()};{r.supplier};{r.customer};{dec(r.subtotal)};{dec(r.tax)};{dec(r.total)};{r.currency}\n"
    (out / "spreadsheet/erp_export.csv").write_text(text, encoding="utf-8")
    labs = []
    for r in csv_invs:
        lab = r.label()
        lab["line_items"] = []
        labs.append(lab)
    labels.append({"file": "spreadsheet/erp_export.csv", "category": "spreadsheet_csv", "expect": "success", "invoices": labs})

    # 5d. XLSX form layout (label / value cells) -> falls back to text extraction
    n += 1
    form = make_invoice(rng, n, n_items=3)
    cells = [["Invoice Number", form.number], ["Invoice Date", form.date.isoformat()], ["Supplier", form.supplier],
             ["Customer", form.customer], [], ["Description", "Qty", "Unit Price", "Amount"]]
    cells += [[it["description"], it["quantity"], it["unit_price"], it["amount"]] for it in form.items]
    cells += [[], ["Subtotal", "", "", form.subtotal], [f"Tax ({form.tax_rate * 100:.0f}%)", "", "", form.tax],
              ["Total", "", "", form.total], ["Currency", form.currency]]
    pd.DataFrame(cells).to_excel(out / "spreadsheet/invoice_form.xlsx", header=False, index=False)
    add("spreadsheet/invoice_form.xlsx", "spreadsheet_xlsx_form", [form])

    # 6. corrupted files (expected to fail cleanly)
    (out / "corrupted/truncated.pdf").write_bytes(b"%PDF-1.7\n" + bytes(rng.getrandbits(8) for _ in range(3000)))
    (out / "corrupted/garbage.png").write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(rng.getrandbits(8) for _ in range(3000)))
    (out / "corrupted/not_really.xlsx").write_text("this is plain text, not a workbook")
    (out / "corrupted/broken.xls").write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(rng.getrandbits(8) for _ in range(2000)))
    for f in ("truncated.pdf", "garbage.png", "not_really.xlsx", "broken.xls"):
        labels.append({"file": f"corrupted/{f}", "category": "corrupted", "expect": "failure", "invoices": []})

    # 7. bulk digital PDF for throughput
    bulk = []
    for k in range(args.bulk_pages):
        n += 1
        bulk.append((make_invoice(rng, n, n_items=rng.randint(1, 10)), k % 3))
    write_pdf(out / f"bulk/bulk_{args.bulk_pages}_pages.pdf", bulk)
    add(f"bulk/bulk_{args.bulk_pages}_pages.pdf", "bulk_pdf", [i for i, _ in bulk])

    # 8. bulk scanned PDF (20 pages) for OCR throughput
    scans = []
    sc_invs = []
    for k in range(20):
        n += 1
        inv = make_invoice(rng, n, n_items=rng.randint(1, 6))
        sc_invs.append(inv)
        scans += [degrade(im, rng, "light") for im in pdf_to_images(single_pdf_bytes(inv, k % 3))]
    images_to_pdf(out / "bulk/bulk_scanned_20_pages.pdf", scans)
    add("bulk/bulk_scanned_20_pages.pdf", "bulk_scanned_pdf", sc_invs)

    # 9. held-out layout (generalisation check): 8 digital + 4 scanned
    for k in range(12):
        n += 1
        inv = make_invoice(rng, n)
        buf = io.BytesIO()
        cv = canvas.Canvas(buf, pagesize=A4)
        draw_heldout(cv, inv)
        cv.save()
        if k < 8:
            f = f"heldout/heldout_{n:03d}.pdf"
            (out / f).write_bytes(buf.getvalue())
            add(f, "heldout_layout_digital", [inv])
        else:
            f = f"heldout/heldout_scan_{n:03d}.png"
            degrade(pdf_to_images(buf.getvalue(), dpi=170)[0], rng, "light").save(out / f)
            add(f, "heldout_layout_scanned", [inv])

    # the counterparts of cross-source conflicts / duplicates should be flagged as well
    conflict_nos = {reg_invs[2].number: "CROSS_SOURCE_MISMATCH", reg_invs[5].number: "CROSS_SOURCE_MISMATCH",
                    dup_of.number: "DUPLICATE_INVOICE"}
    for entry in labels:
        if entry["category"] != "digital_pdf":
            continue
        for lab in entry["invoices"]:
            code = conflict_nos.get(lab["invoice_number"])
            if code and code not in lab["expected_issues"]:
                lab["expected_issues"].append(code)

    (out / "labels.json").write_text(json.dumps({"seed": 42, "files": labels}, indent=1, default=str), encoding="utf-8")
    n_inv = sum(len(f["invoices"]) for f in labels)
    print(f"wrote {len(labels)} files with {n_inv} labelled invoices to {out}")


if __name__ == "__main__":
    main()
