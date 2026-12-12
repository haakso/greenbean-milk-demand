#!/usr/bin/env python3
"""
Driftwood + Reliant invoice PDFs (order_records/invoices/, 2025-26) -> one row
per invoice line. Source files are only read, never changed.

Writes (overwriting) to order_records_parsed/:
  invoice_lines.csv   supplier, invoice_no, invoice_date, delivery_date,
                      item_code, description, product, qty, order_qty, unit,
                      pack_text, unit_price, line_total, source_file
  invoice_review.csv  source_file, invoice_no, reason, detail
  invoices.csv        one row per invoice: supplier, invoice_no, dates,
                      stated total before tax, tax, sum of lines, n_lines, source_file

Products: whole, nonfat, heavy_cream, oat, coconut, soy, other.
Driftwood: file names D<M-DD>; "Delivery Date" is printed, and the invoice
(order) date is the same day. Reliant: file names R<M-DD>; the printed
Delivery Date is blank, so delivery_date = invoice date (assumption: invoice
dates fall on Reliant's Tue/Thu delivery days; checked in the report).
Reliant qty = shipped qty (order qty kept; a difference is a review case).

Usage: python parse_invoices.py [--invoices order_records/invoices]
"""

import argparse
import re
from datetime import datetime
from pathlib import Path

import pandas as pd
import pypdf

PROJECT_DIR = Path(__file__).resolve().parent.parent   # repo root
OUT = PROJECT_DIR / "order_records_parsed"
CENT = 0.015

PRODUCT_RULES = [  # (regex on description, product); first match wins
    (r"WHOLE MILK", "whole"),
    (r"NONFAT", "nonfat"),
    (r"CREAM HEAVY|HEAVY CREAM", "heavy_cream"),
    (r"\bOAT\b", "oat"),
    (r"BARISTA SOY", "soy"),
    (r"BARISTA COCONUT", "coconut"),
]
PACK_TOKENS = r"(GAL|HG|QUART|QT|\d+\s?OZ(?: CAN)?|\d+/\d+\s?LTR|750ML)"
RELIANT_LINE = re.compile(r"^(\S+) (.+?) (-?\d+) (-?\d+) (\S+) (-?[\d,]+\.\d\d) (-?[\d,]+\.\d\d)$")
RELIANT_TAIL = re.compile(r"^(-?\d+) (-?\d+) (\S+) (-?[\d,]+\.\d\d) (-?[\d,]+\.\d\d)$")
RELIANT_SKIP = re.compile(r"^(RELIANT|\d\d/\d\d/\d\d, .*InvHistInq|https://|--page--)")


def money(s):
    s = s.replace("$", "").replace(",", "").strip()
    neg = s.startswith("(") and s.endswith(")")
    v = float(s.strip("()"))
    return -v if neg else v


def product(desc):
    for pat, prod in PRODUCT_RULES:
        if re.search(pat, desc):
            return prod
    return "other"


def pack_text(desc):
    m = re.search(PACK_TOKENS, desc)
    return m.group(1) if m else ""


def pdf_text(path):
    r = pypdf.PdfReader(path)
    return "\n--page--\n".join(p.extract_text() or "" for p in r.pages).replace("\xa0", " ")


def parse_driftwood(text, src, review):
    inv = re.search(r"# (IN\d+)", text)
    dd = re.search(r"Delivery Date : (\d\d/\d\d/\d{4})", text)
    od = re.search(r"Created By Order Date Due Date\s*\n\s*\S*\s*(\d\d/\d\d/\d{4})", text)
    total = re.search(r"^Total (\(?-?\$[\d,]+\.\d\d\)?)", text, re.M)
    head = {"supplier": "Driftwood", "invoice_no": inv.group(1) if inv else "",
            "delivery_date": datetime.strptime(dd.group(1), "%m/%d/%Y").date() if dd else None,
            "invoice_date": datetime.strptime(od.group(1), "%m/%d/%Y").date() if od else None}
    if head["invoice_date"] is None:
        head["invoice_date"] = head["delivery_date"]
    start = text.find("CODE Quantity Item")
    end = text.find("Subtotal", start)
    lines, qty, item = [], None, None
    for raw in text[start:end].splitlines()[1:]:
        s = raw.strip()
        if not s:
            continue
        if re.fullmatch(r"-?\d+(\.\d+)?", s):
            if qty is not None:
                review.append((src, head["invoice_no"], "unparsed_line", f"quantity {qty} without item"))
            qty = float(s)
        elif m := re.fullmatch(r"(\(?-?\$[\d,]+\.\d+\)?) (\(?-?\$[\d,]+\.\d\d\)?)", s):
            if qty is None or item is None:
                review.append((src, head["invoice_no"], "unparsed_line", s))
            else:
                code, desc = item
                lines.append({**head, "item_code": code, "description": desc, "product": product(desc),
                              "qty": qty, "order_qty": qty, "unit": "", "pack_text": pack_text(desc),
                              "unit_price": money(m.group(1)), "line_total": money(m.group(2))})
            qty = item = None
        elif m := re.fullmatch(r"(\d{3,6}) (.+)", s):
            item = (m.group(1), m.group(2).strip())
        elif qty is not None and item is None:
            item = ("", s)   # e.g. "Crates Delivered" (no item code)
        else:
            review.append((src, head["invoice_no"], "unparsed_line", s))
    if qty is not None or item is not None:
        review.append((src, head["invoice_no"], "unparsed_line", f"dangling {qty} {item}"))
    return head, lines, (money(total.group(1)) if total else None), 0.0


def parse_reliant(text, src, review):
    inv = re.search(r"INVOICE (\S+)", text)
    d = re.search(r"Date PO Number.*\n(\d\d/\d\d/\d\d) ", text)
    date = datetime.strptime(d.group(1), "%m/%d/%y").date() if d else None
    total = re.search(r"Invoice Total (\(?-?\$[\d,]+\.\d\d\)?)", text)
    merch = re.search(r"Merchandise Total (\(?-?\$[\d,]+\.\d\d\)?)", text)
    tax = re.search(r"Tax (\(?-?\$[\d,]+\.\d\d\)?)", text)
    head = {"supplier": "Reliant", "invoice_no": inv.group(1) if inv else "",
            "invoice_date": date, "delivery_date": date}
    start = text.find("Item Description Order Qty")
    end = text.find("Merchandise Total", start)
    lines, pending = [], []

    def add(code, desc, oq, sq, unit, price, ext):
        lines.append({**head, "item_code": code, "description": desc, "product": product(desc),
                      "qty": float(sq), "order_qty": float(oq), "unit": unit,
                      "pack_text": pack_text(desc) or unit, "unit_price": money(price),
                      "line_total": money(ext)})

    for raw in text[start:end].splitlines()[1:]:
        s = raw.strip()
        if not s or RELIANT_SKIP.match(s):
            continue
        if not pending and (m := RELIANT_LINE.match(s)):
            add(m.group(1), m.group(2).lstrip("*").strip(), *m.groups()[2:])
        elif pending and (m := RELIANT_TAIL.match(s)):
            add(pending[0], " ".join(pending[1:]).lstrip("*").strip(), *m.groups())
            pending = []
        else:   # description wrapped over several lines
            pending.extend(s.split(" ", 1) if not pending else [s])
    if pending:
        review.append((src, head["invoice_no"], "unparsed_line", " ".join(pending)))
    t = money(total.group(1)) if total else None
    tx = money(tax.group(1)) if tax else 0.0
    if merch is None or t is None or abs(money(merch.group(1)) + tx - t) > CENT:
        review.append((src, head["invoice_no"], "total_mismatch", "merchandise + tax != invoice total"))
    # lines are checked against the merchandise total (tax is not a line)
    return head, lines, (money(merch.group(1)) if merch else None), tx


def check(head, lines, total, src, review):
    inv = head["invoice_no"]
    if not lines:
        review.append((src, inv, "no_lines", ""))
    if total is None:
        review.append((src, inv, "no_total", ""))
    elif abs(sum(l["line_total"] for l in lines) - total) > CENT:
        review.append((src, inv, "total_mismatch",
                       f"lines sum {sum(l['line_total'] for l in lines):.2f} vs total {total:.2f}"))
    for l in lines:
        tag = f"{l['description']} qty {l['qty']:g} x {l['unit_price']} = {l['line_total']}"
        if abs(l["qty"] * l["unit_price"] - l["line_total"]) > max(CENT, 0.005 * abs(l["line_total"])):
            review.append((src, inv, "line_math", tag))
        if l["line_total"] < 0 or l["qty"] < 0:
            review.append((src, inv, "credit", tag))
        if l["qty"] != l["order_qty"]:
            review.append((src, inv, "short_or_over_ship", f"{tag} (ordered {l['order_qty']:g})"))
        if "PROMO" in l["description"]:
            review.append((src, inv, "promo_line", f"{tag}; product unknown, counted as other"))
        if l["product"] != "other" and l["unit_price"] == 0:
            review.append((src, inv, "free_milk_line", tag))
    if head["invoice_date"] is None or head["delivery_date"] is None:
        review.append((src, inv, "no_date", ""))
        return
    m = re.fullmatch(r"[DR](\d{1,2})-(\d\d)(?:-\d+)?", Path(src).stem)
    if m and (int(m.group(1)), int(m.group(2))) != (head["delivery_date"].month, head["delivery_date"].day):
        review.append((src, inv, "filename_date_mismatch", f"delivery {head['delivery_date']}"))
    if not (datetime(2025, 8, 1).date() <= head["delivery_date"] <= datetime(2026, 6, 30).date()):
        review.append((src, inv, "outside_2025_26", f"delivery {head['delivery_date']}; excluded"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--invoices", type=Path, default=PROJECT_DIR / "order_records" / "invoices")
    args = ap.parse_args()
    all_lines, invoices, review = [], [], []
    for f in sorted(args.invoices.glob("*.pdf")):
        try:
            text = pdf_text(f)
        except Exception as e:  # unreadable PDF
            review.append((f.name, "", "unreadable", repr(e)))
            continue
        if f.name.startswith("D"):
            head, lines, total, tax = parse_driftwood(text, f.name, review)
        elif f.name.startswith("R"):
            head, lines, total, tax = parse_reliant(text, f.name, review)
        else:
            review.append((f.name, "", "unknown_supplier", ""))
            continue
        check(head, lines, total, f.name, review)
        for l in lines:
            l["source_file"] = f.name
        all_lines += lines
        invoices.append({**head, "stated_total_before_tax": total, "tax": tax, "lines_sum": round(sum(l["line_total"] for l in lines), 2),
                         "n_lines": len(lines), "source_file": f.name})

    inv = pd.DataFrame(invoices)
    for no, g in inv[inv["invoice_no"] != ""].groupby("invoice_no"):
        if len(g) > 1:
            review.append((";".join(g["source_file"]), no, "duplicate_invoice_no", "same invoice in several files"))
    out_of_term = set(r[0] for r in review if r[2] == "outside_2025_26")
    lines = pd.DataFrame(all_lines)
    lines = lines[~lines["source_file"].isin(out_of_term)]
    cols = ["supplier", "invoice_no", "invoice_date", "delivery_date", "item_code", "description", "product",
            "qty", "order_qty", "unit", "pack_text", "unit_price", "line_total", "source_file"]
    OUT.mkdir(exist_ok=True)
    lines[cols].sort_values(["delivery_date", "supplier", "invoice_no"]).to_csv(OUT / "invoice_lines.csv", index=False)
    inv.sort_values(["delivery_date", "supplier"]).to_csv(OUT / "invoices.csv", index=False)
    rev = pd.DataFrame(review, columns=["source_file", "invoice_no", "reason", "detail"])
    rev.to_csv(OUT / "invoice_review.csv", index=False)

    print(f"Files: {len(list(args.invoices.glob('*.pdf')))}; invoices parsed: {len(inv)} "
          f"({', '.join(f'{k} {v}' for k, v in inv['supplier'].value_counts().items())}); lines: {len(lines)}")
    print(f"Delivery dates: {inv['delivery_date'].min()} .. {inv['delivery_date'].max()}")
    print("Reliant delivery weekdays:",
          pd.to_datetime(inv.loc[inv["supplier"] == "Reliant", "delivery_date"]).dt.day_name().value_counts().to_dict())
    print("Driftwood delivery weekdays:",
          pd.to_datetime(inv.loc[inv["supplier"] == "Driftwood", "delivery_date"]).dt.day_name().value_counts().to_dict())
    milk = lines[lines["product"] != "other"]
    print("\nMilk lines by product:")
    print(milk.groupby(["supplier", "product", "pack_text"]).agg(
        lines=("qty", "size"), qty=("qty", "sum"), price_min=("unit_price", "min"),
        price_max=("unit_price", "max")).to_string())
    print("\nOther descriptions:", lines.loc[lines["product"] == "other", "description"].nunique())
    print("\nReview cases by reason:")
    print(rev["reason"].value_counts().to_string() if len(rev) else "  none")


if __name__ == "__main__":
    main()
