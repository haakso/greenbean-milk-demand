#!/usr/bin/env python3
"""
Calendar features from academic_calendar.csv, and a check of the 2025-26 rows
against the days the POS logs actually cover.

Per date inside a term (term start .. term end):
  weekday            0 = Mon .. 6 = Sun
  year, term         e.g. "2025-26", "fall" / "spring"
  week_of_term       week 1 = the Mon–Sun week containing the term's first day
  academic_open      False on break / closure days (greenbean_open = no)
  days_since_break   days since the last closed day (term start − 1 counts as
                     the end of the summer/winter break); 1 = first day back.
                     Empty on closed days.
  days_until_break   days until the next closed day (term end + 1 counts as
                     the start of the next break). Empty on closed days.

Usage:
  python calendar_features.py     # prints the check, writes calendar_features.csv (overwrites)
"""

from datetime import date, timedelta
from pathlib import Path

import pandas as pd

PROJECT_DIR = Path(__file__).resolve().parent.parent   # repo root
CALENDAR = PROJECT_DIR / "academic_calendar.csv"
DAY = timedelta(days=1)


def _dates(start: date, end: date) -> list:
    return [start + i * DAY for i in range((end - start).days + 1)]


def load_calendar(path=CALENDAR) -> pd.DataFrame:
    cal = pd.read_csv(path, dtype=str).fillna("")
    cal = cal[(cal["start_date"] != "") & (cal["end_date"] != "")].copy()   # skip template rows
    for c in ("start_date", "end_date"):
        cal[c] = pd.to_datetime(cal[c]).dt.date
    return cal


def closed_dates(cal: pd.DataFrame, year=None) -> set:
    rows = cal[(cal["type"] != "term") & (cal["greenbean_open"].str.lower() == "no")]
    if year:
        rows = rows[rows["year"] == year]
    return {d for _, r in rows.iterrows() for d in _dates(r["start_date"], r["end_date"])}


def build_features(cal: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for _, t in cal[cal["type"] == "term"].iterrows():
        closed = closed_dates(cal, t["year"])
        days = _dates(t["start_date"], t["end_date"])
        week1_monday = t["start_date"] - t["start_date"].weekday() * DAY
        # closed markers: the day before the term, closed days, the day after the term
        marks = sorted({t["start_date"] - DAY, t["end_date"] + DAY} | (closed & set(days)))
        for d in days:
            is_open = d not in closed
            prev = max(m for m in marks if m < d) if is_open else None
            nxt = min(m for m in marks if m > d) if is_open else None
            rows.append({
                "date": d, "weekday": d.weekday(), "year": t["year"],
                "term": t["name"].split()[0].lower(),
                "week_of_term": (d - week1_monday).days // 7 + 1,
                "academic_open": is_open,
                "days_since_break": (d - prev).days if is_open else None,
                "days_until_break": (nxt - d).days if is_open else None,
            })
    f = pd.DataFrame(rows)
    assert f["date"].is_unique, "terms overlap in academic_calendar.csv"
    return f.astype({"days_since_break": "Int64", "days_until_break": "Int64"})


def _runs(days) -> list:
    """Group sorted dates into (first, last, n) runs of consecutive days."""
    out = []
    for d in sorted(days):
        if out and (d - out[-1][1]).days == 1:
            out[-1] = (out[-1][0], d, out[-1][2] + 1)
        else:
            out.append((d, d, 1))
    return out


def check_2025_26(cal, feats, logs_dir=PROJECT_DIR / "data"):
    """Compare the 2025-26 calendar with the days that have a POS log."""
    logged = {date.fromisoformat(p.stem) for p in logs_dir.glob("*.xlsx")}
    f = feats[feats["year"] == "2025-26"]
    in_term = set(f["date"])
    cal_open = set(f.loc[f["academic_open"], "date"])
    print(f"2025-26: {len(logged)} logged days, {len(cal_open)} calendar-open term days")
    problems = 0
    outside = sorted(logged - in_term)
    if outside:
        problems += 1
        print(f"  ❌ logged days outside every term: {outside}")
    on_closed = sorted((logged & in_term) - cal_open)
    if on_closed:
        problems += 1
        print(f"  ❌ logged days on calendar-closed days: {on_closed}")
    print("  Calendar-open days with no log (Greenbean closed, or log missing):")
    for a, b, n in _runs(cal_open - logged):
        print(f"    {a:%a %Y-%m-%d} → {b:%a %Y-%m-%d}  ({n} day{'s' * (n > 1)})")
    return problems


def main():
    cal = load_calendar()
    feats = build_features(cal)
    check_2025_26(cal, feats)
    feats.to_csv(PROJECT_DIR / "calendar_features.csv", index=False)
    for y in sorted(feats["year"].unique()):
        f = feats[feats["year"] == y]
        print(f"{y}: {len(f)} term days, {(~f['academic_open']).sum()} closed; "
              f"wrote calendar_features.csv")


if __name__ == "__main__":
    main()
