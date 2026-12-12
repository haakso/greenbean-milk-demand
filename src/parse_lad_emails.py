#!/usr/bin/env python3
"""
LAD (Califia oat milk) orders, 2025-26, from the email threads in
order_records/lad_emails/ladorders/*.eml (only read, never changed).

The emails are free text with additions and date changes inside a thread, so
the orders below were read by hand (Claude, 2026-11-22) and are listed in
ORDERS with the evidence in `notes`. The script then checks the table against
the emails: every oat quantity found by regex in a thread (a number of cases or
boxes of Califia oat milk, including add-ons) must appear in that thread's
rows, and vice versa, so a misread or missed order stops the run.

Only Califia oat milk counts. Canned drinks (Stumptown/Oatly, Sang oat-milk
coffee), wellness shots and everything else are ignored. LAD quantities are
requests (no invoices); `status` marks the ones that did not or may not have
arrived.

Writes (overwriting) order_records_parsed/lad_orders.csv:
  date_requested, expected_delivery, oat_cases, status, confirmed_by_lad,
  ambiguous, source_file, notes
status: delivered_assumed | not_delivered | uncertain
"""

import email
import email.policy
import re
from datetime import date
from pathlib import Path

import pandas as pd

PROJECT_DIR = Path(__file__).resolve().parent.parent   # repo root
EMAILS = PROJECT_DIR / "order_records" / "lad_emails" / "ladorders"
OUT = PROJECT_DIR / "order_records_parsed"

D = date.fromisoformat
# (source_file stem, date_requested, expected_delivery, oat_cases, status, confirmed, ambiguous, notes)
ORDERS = [
    ("Order for Wednesday 8_27_25", D("2025-08-27"), D("2025-08-28"), 19, "not_delivered", False, True,
     "Not delivered: on 8/29 the Green Bean reported none had arrived; LAD was low on oat milk. "
     "Opening-week order (shop opened 9/1)."),
    ("Order for Wednesday 8_27_25", D("2025-09-03"), D("2025-09-04"), 10, "delivered_assumed", True, False,
     "Added in the same thread on 9/3; LAD confirmed next-day delivery."),
    ("Order", D("2025-09-07"), D("2025-09-09"), 18, "delivered_assumed", True, False,
     "Sent Sun 9/7 for Mon 9/8; LAD is closed on weekends and confirmed on 9/8 for Tue 9/9."),
    ("Order for Thursday 9_11_2025", D("2025-09-10"), D("2025-09-11"), 12, "delivered_assumed", True, False,
     "12 cases; same thread adds 6 more (next row)."),
    ("Order for Thursday 9_11_2025", D("2025-09-10"), D("2025-09-11"), 6, "delivered_assumed", True, False,
     "Add-on of 6 cases in the same thread; confirmed by LAD."),
    ("Order for Monday 9_15", D("2025-09-12"), D("2025-09-15"), 18, "delivered_assumed", True, False,
     "Friday order for Monday; received 9/15."),
    ("Order for Thursday 9_18_2025", D("2025-09-17"), D("2025-09-18"), 12, "delivered_assumed", True, False, ""),
    ("Order for Sept 23rd", D("2025-09-22"), D("2025-09-23"), 12, "delivered_assumed", True, False, ""),
    ("Order for September 26th", D("2025-09-25"), D("2025-09-26"), 10, "delivered_assumed", True, False,
     "A separate thread (9/24) only announces this order."),
    ("Order for Tuesday 9_30", D("2025-09-29"), D("2025-09-30"), 12, "delivered_assumed", True, False, ""),
    ("Order for Thursday 10_2", D("2025-10-01"), D("2025-10-02"), 18, "delivered_assumed", True, False, ""),
    ("Order for Oct 7", D("2025-10-06"), D("2025-10-07"), 12, "delivered_assumed", True, False, ""),
    ("Order for 10_9", D("2025-10-08"), D("2025-10-09"), 0, "delivered_assumed", True, False,
     "LAD order with no oat milk."),
    ("Order for Monday 10_13", D("2025-10-10"), D("2025-10-13"), 6, "delivered_assumed", True, False,
     "Friday order for Monday; LAD confirmed on 10/13."),
    ("Order for Monday 10_19", D("2025-10-17"), D("2025-10-20"), 16, "delivered_assumed", False, True,
     "Requested Fri 10/17 for Monday, dated 10/19 (Monday is 10/20); no confirmation in thread. On 10/24 "
     "the Green Bean reported being out of oat milk and LAD reported a late shipment. Sophie (2026-11-22): "
     "assume delivered; the Green Bean ran out by 10/24 and oat likely showed out of stock on LAD's "
     "ordering site that day."),
    ("Order for Monday 10_19", D("2025-10-24"), D("2025-10-27"), 25, "delivered_assumed", True, False,
     "Friday order for Monday after the oat stockout; confirmed by LAD."),
    ("Order for Thursday 10_30", D("2025-10-29"), D("2025-10-30"), 20, "delivered_assumed", True, False,
     "Received 10/30."),
    ("Order for Thursday 10_30", D("2025-10-30"), D("2025-10-31"), 4, "delivered_assumed", False, False,
     "Late add-on order for 10/31; LAD's reply is not in the file."),
    ("Order for 11_3", D("2025-11-03"), D("2025-11-04"), 12, "delivered_assumed", True, False,
     "First dated 11/3, then corrected to Tuesday; LAD set it for 11/4 delivery."),
    ("order for Thursday 11_6_2025", D("2025-11-05"), D("2025-11-06"), 8, "delivered_assumed", True, False,
     "Front-of-house cold case broken (limited storage)."),
    ("Order for 11_13", D("2025-11-12"), D("2025-11-13"), 12, "delivered_assumed", True, False,
     "Same thread adds 8 more (next row)."),
    ("Order for 11_13", D("2025-11-12"), D("2025-11-13"), 8, "delivered_assumed", False, False,
     "Add-on of 8 cases after LAD's confirmation; no reply in the file."),
    ("Order for 11_18_2025", D("2025-11-17"), D("2025-11-18"), 18, "delivered_assumed", False, False,
     "No LAD reply in the file."),
    ("Order for 11_19", D("2025-11-19"), D("2025-11-20"), 10, "delivered_assumed", True, False,
     "Subject says 11/19; the order is for the next day (11/20)."),
    ("Order for Next available delivery date (11_25_)", D("2025-11-23"), D("2025-11-25"), 22,
     "delivered_assumed", True, False, "Sunday order; LAD set it for Tue 11/25. Closed 11/26-11/29."),
    ("Order for 12_2_25", D("2025-12-01"), D("2025-12-02"), 8, "delivered_assumed", False, False,
     "No LAD reply in the file. Last fall order (closes 12/6)."),
    ("Order for 1_21!", D("2026-01-20"), D("2026-01-21"), 20, "delivered_assumed", True, False,
     "First spring order (shop reopened 1/26 per logs; pre-term stock)."),
    ("Order for 1_28", D("2026-01-27"), D("2026-01-28"), 5, "delivered_assumed", True, False, ""),
    ("Order for 1_30", D("2026-01-29"), D("2026-01-30"), 18, "delivered_assumed", True, False, ""),
    ("Order for 2_4_26", D("2026-02-03"), D("2026-02-04"), 20, "delivered_assumed", True, False, ""),
    ("Order for 2_9", D("2026-02-09"), D("2026-02-10"), 20, "delivered_assumed", True, True,
     "Quantity given in boxes (read as cases); LAD set it for 2/10."),
    ("Order for Tuesday 2_17_2026", D("2026-02-15"), D("2026-02-18"), 20, "delivered_assumed", True, False,
     "Requested for Tue 2/17 (Presidents Day weekend); LAD confirmed on 2/17 for delivery 2/18."),
    ("Order for Tuesday 2_24!", D("2026-02-23"), D("2026-02-24"), 30, "delivered_assumed", True, False, ""),
    ("Order for 2_27", D("2026-02-26"), D("2026-02-27"), 2, "delivered_assumed", True, False, ""),
    ("Order for 3_3_26", D("2026-03-02"), D("2026-03-03"), 20, "delivered_assumed", True, False, ""),
    ("Order for 3_17", D("2026-03-16"), D("2026-03-17"), 20, "delivered_assumed", False, False,
     "No LAD reply in the file. First order after spring break."),
    ("Order for 2_20", D("2026-03-19"), D("2026-03-20"), 20, "delivered_assumed", True, False,
     "File named 2_20 but the order is for 3/20."),
    ("Order for 3_24", D("2026-03-23"), D("2026-03-24"), 0, "delivered_assumed", True, False,
     "No oat: the Green Bean had extra oat milk in storage."),
    ("Order for 3_256", D("2026-03-25"), D("2026-03-26"), 0, "delivered_assumed", True, False,
     "LAD order with no oat milk (file name typo 3_256 = 3/26)."),
    ("Order for 3_31_26", D("2026-03-30"), D("2026-03-31"), 20, "delivered_assumed", False, False,
     "No LAD reply in the file."),
    ("Order for 4_3", D("2026-04-01"), D("2026-04-03"), 10, "delivered_assumed", True, False,
     "Placed early (Wed) for Friday."),
    ("Order for 4_7", D("2026-04-06"), D("2026-04-07"), 10, "delivered_assumed", False, False,
     "No LAD reply in the file."),
    ("Order for 4_10", D("2026-04-09"), D("2026-04-10"), 20, "delivered_assumed", True, False, ""),
    ("Order for 4_16", D("2026-04-15"), D("2026-04-16"), 16, "delivered_assumed", True, False, ""),
    ("Order for 4_21", D("2026-04-20"), D("2026-04-21"), 20, "delivered_assumed", True, False, ""),
    ("Order for 4_28", D("2026-04-27"), D("2026-04-28"), 10, "delivered_assumed", True, False, ""),
    ("Last Green Bean order for the spring", D("2026-04-30"), D("2026-05-01"), 4, "delivered_assumed", False,
     False, "Last order; shop closes 5/3. No LAD reply in the file."),
]
NO_ORDER = {  # threads with no order in them
    "Upcoming Order and Califia Oat Milk Confirmation": "availability check before opening; the 8/21 "
                                                       "training-week order was called off",
    "Ordering Tomorrow": "announces the 9/26 order",
    "Updated Product Catalog for 2026": "catalog request",
}
OAT_QTY = [re.compile(r"(\d+)\s*(?:cases?|cass|boxes?)\s+of\s+cal\w*\s*oat", re.I),
           re.compile(r"(\d+)\s+more\s+cal\w*\s*oat", re.I)]


def body(path):
    m = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
    part = m.get_body(preferencelist=("plain", "html"))
    text = part.get_content() if part else ""
    return re.sub(r"\s+", " ", re.sub(r"(?m)^[>\s]+", " ", text))   # unwrap quoted, wrapped lines


def check(files):
    problems = []
    table = {}
    for r in ORDERS:
        table.setdefault(r[0], []).append(r[3])
    for f in files:
        found = sorted({int(q) for pat in OAT_QTY for q in pat.findall(body(f))})
        listed = sorted({q for q in table.get(f.stem, []) if q > 0})
        if f.stem in NO_ORDER and found:
            problems.append(f"{f.name}: listed as no order but mentions {found}")
        elif f.stem not in NO_ORDER and f.stem not in table:
            problems.append(f"{f.name}: not in ORDERS or NO_ORDER")
        elif found != listed:
            problems.append(f"{f.name}: emails mention {found}, table has {listed}")
    for stem in set(table) | set(NO_ORDER):
        if not (EMAILS / f"{stem}.eml").exists():
            problems.append(f"{stem}.eml: in the table but no such file")
    return problems


def main():
    files = sorted(EMAILS.glob("*.eml"))
    problems = check(files)
    if problems:
        raise SystemExit("Table and emails disagree:\n  " + "\n  ".join(problems))
    cols = ["source_file", "date_requested", "expected_delivery", "oat_cases", "status", "confirmed_by_lad",
            "ambiguous", "notes"]
    t = pd.DataFrame(ORDERS, columns=cols)
    t["source_file"] = t["source_file"] + ".eml"
    t = t[["date_requested", "expected_delivery", "oat_cases", "status", "confirmed_by_lad", "ambiguous",
           "source_file", "notes"]].sort_values(["expected_delivery", "date_requested"], kind="stable")
    OUT.mkdir(exist_ok=True)
    t.to_csv(OUT / "lad_orders.csv", index=False)

    wd = pd.to_datetime(t["expected_delivery"]).dt.day_name()
    term = pd.to_datetime(t["expected_delivery"]).dt.year.map({2025: "fall 2025", 2026: "spring 2026"})
    print(f"{len(files)} email files: {len(files) - len(NO_ORDER)} with orders, {len(NO_ORDER)} without; "
          f"{len(t)} order rows ({(t['oat_cases'] > 0).sum()} with oat). Table matches the emails.")
    print("Delivery weekdays:", wd[t["oat_cases"] > 0].value_counts().to_dict())
    s = t.assign(term=term).groupby(["term", "status"])["oat_cases"].agg(["count", "sum"])
    print("\nOat cases by term and status:\n" + s.to_string())
    print("\nFlagged rows:")
    print(t[t["ambiguous"] | (t["status"] != "delivered_assumed")][
        ["expected_delivery", "oat_cases", "status", "source_file"]].to_string(index=False))
    print(f"\nNot confirmed by LAD in the file: {(~t['confirmed_by_lad']).sum()} rows")


if __name__ == "__main__":
    main()
