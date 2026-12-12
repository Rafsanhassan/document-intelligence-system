"""Map spreadsheet tables to invoice records.

Supported layouts (any number of sheets, merged by invoice number):
  * one row per invoice (header columns such as Invoice No / Date / Supplier / Total)
  * one row per line item, with the invoice number repeated on every row
  * a separate line-items sheet keyed by invoice number
Values are taken from cells as they are; a missing cell stays missing.
"""
from __future__ import annotations

from collections import OrderedDict

import pandas as pd

from ..processing.types import SheetTable
from .normalize import norm_invoice_number, normalize_currency, parse_amount, parse_date
from .rules import FIELDS, Extraction

HEADER_FIELDS = set(FIELDS)
LINE_FIELDS = {"description", "quantity", "unit_price", "amount"}


def _val(v):
    if v is None:
        return None
    if isinstance(v, float) and pd.isna(v):
        return None
    if isinstance(v, str) and not v.strip():
        return None
    return v


def map_tables(tables: list[SheetTable]) -> list[tuple[Extraction, str]]:
    records: "OrderedDict[str, dict]" = OrderedDict()
    for t in tables:
        df = t.frame
        if df is None or "invoice_number" not in df.columns:
            continue
        cols = set(df.columns)
        has_lines = "description" in cols and ({"amount", "unit_price", "quantity"} & cols)
        has_header = bool(cols & (HEADER_FIELDS - {"invoice_number"}))
        # a plain "amount" column on an invoice-per-row sheet is the invoice total
        amount_is_total = "amount" in cols and not ({"description", "quantity", "unit_price", "total"} & cols)
        for row_no, row in df.iterrows():
            raw_no = _val(row.get("invoice_number"))
            if raw_no is None:
                continue
            raw_no = str(int(raw_no)) if isinstance(raw_no, float) and raw_no.is_integer() else str(raw_no).strip()
            key = norm_invoice_number(raw_no)
            if not key:
                continue
            rec = records.setdefault(key, {"fields": {"invoice_number": raw_no}, "items": [], "rows": []})
            rec["rows"].append(f"{t.name}!{row_no}")
            if has_header or amount_is_total:
                for f in HEADER_FIELDS - {"invoice_number"}:
                    src = "amount" if (f == "total" and amount_is_total) else f
                    if src in cols and rec["fields"].get(f) is None:
                        v = _val(row.get(src))
                        if v is not None:
                            rec["fields"][f] = v
            if has_lines:
                desc = _val(row.get("description"))
                if desc is not None:
                    rec["items"].append({
                        "description": str(desc).strip(),
                        "quantity": parse_amount(_val(row.get("quantity"))),
                        "unit_price": parse_amount(_val(row.get("unit_price"))),
                        "amount": parse_amount(_val(row.get("amount"))),
                        "confidence": 1.0,
                    })

    out = []
    for rec in records.values():
        ex = Extraction(method="spreadsheet")
        f = rec["fields"]
        ex.set("invoice_number", str(f["invoice_number"]), 1.0)
        if f.get("invoice_date") is not None:
            iso = parse_date(f["invoice_date"])
            ex.set("invoice_date", iso, 1.0 if iso else 0.0)
            if not iso:
                ex.notes.append(f"Unparseable date cell: {f['invoice_date']!r}")
        for name in ("supplier_name", "customer_name"):
            if f.get(name) is not None:
                ex.set(name, str(f[name]).strip(), 1.0)
        for name in ("subtotal", "tax", "total"):
            if f.get(name) is not None:
                amt = parse_amount(f[name])
                if amt is None:
                    ex.notes.append(f"Non-numeric {name} cell: {f[name]!r}")
                    ex.fields[name] = None
                    ex.confidence[name] = 0.0
                else:
                    ex.set(name, amt, 1.0)
        if f.get("currency") is not None:
            ex.set("currency", normalize_currency(f["currency"]), 1.0)
        ex.line_items = rec["items"]
        rows = rec["rows"]
        ref = rows[0] if len(rows) == 1 else f"{rows[0]} .. {rows[-1]} ({len(rows)} rows)"
        out.append((ex, ref))
    return out
