#!/usr/bin/env python3
"""
Aggregate greenbean_milk_usage.csv into greenbean_daily_totals.csv.

One row per operating day:
  date, day_of_week, n_drinks, dairy_oz, non_dairy_oz, heavy_cream_oz, total_milk_oz

n_drinks sums the `qty` column (one milk-usage row can stand for several
drinks), not the number of rows.

If --logs-dir is given, every YYYY-MM-DD.xlsx in it counts as an operating
day, so a day with no milk drinks still gets a row of zeros instead of
silently disappearing. Without it, only dates in the usage CSV appear.

Dates listed in excluded_days.csv (columns: date, reason; default: project
folder) are dropped from the output, e.g. closures with a few stray
transactions. Each exclusion is printed with its reason.

Checks before writing:
  - two XLSX files for the same date in --logs-dir (e.g. a leftover _1 copy)
  - the same (date, order_num) twice in the usage CSV, which means a day was
    parsed from more than one file and would be double-counted
  - usage dates with no matching XLSX file in --logs-dir

Usage:
  python aggregate_daily_totals.py --logs-dir data
  python aggregate_daily_totals.py --input outputs_fall2026/greenbean_milk_usage.csv \
      --output outputs_fall2026/greenbean_daily_totals.csv --logs-dir data_fall2026
"""

import argparse
import re
import sys
from pathlib import Path

import pandas as pd

PROJECT_DIR = Path(__file__).resolve().parent.parent   # repo root
OZ_COLUMNS = ["dairy_oz", "non_dairy_oz", "heavy_cream_oz"]
DATE_FILE = re.compile(r"^(\d{4}-\d{2}-\d{2})(_\d+)?\.xlsx$")


def operating_days_from_logs(logs_dir: Path) -> pd.DatetimeIndex:
    """Dates of the YYYY-MM-DD.xlsx files in logs_dir. Stops on duplicates."""
    dates, unrecognized = [], []
    for f in sorted(logs_dir.glob("*.xlsx")):
        if f.name.startswith("~$"):
            continue
        m = DATE_FILE.match(f.name)
        if m:
            dates.append(m.group(1))
        else:
            unrecognized.append(f.name)
    if unrecognized:
        print(f"⚠️  Ignoring files not named YYYY-MM-DD.xlsx: {unrecognized}")
    dates = pd.Series(pd.to_datetime(dates))
    dupes = dates[dates.duplicated()]
    if len(dupes):
        sys.exit(f"❌ More than one XLSX file for these dates in {logs_dir}:\n"
                 f"   {sorted(dupes.dt.strftime('%Y-%m-%d').unique())}\n"
                 f"   Resolve the duplicates before aggregating.")
    return pd.DatetimeIndex(dates.sort_values())


def aggregate(input_path: Path, output_path: Path, logs_dir: Path = None,
              exclude_path: Path = None) -> pd.DataFrame:
    milk = pd.read_csv(input_path, parse_dates=["date"])

    missing = [c for c in ["date", "order_num", "qty", *OZ_COLUMNS] if c not in milk.columns]
    if missing:
        sys.exit(f"❌ {input_path} is missing columns {missing}. "
                 f"Is it from the corrected parser?")

    repeated = milk[milk.duplicated(["date", "order_num"], keep=False)]
    if len(repeated):
        days = sorted(repeated["date"].dt.strftime("%Y-%m-%d").unique())
        sys.exit(f"❌ Same (date, order_num) appears more than once on {days}.\n"
                 f"   A day was probably parsed from two files; it would be double-counted.")

    daily = (milk.groupby("date")
                 .agg(n_drinks=("qty", "sum"), **{c: (c, "sum") for c in OZ_COLUMNS}))

    if logs_dir is not None:
        days = operating_days_from_logs(logs_dir)
        unmatched = daily.index.difference(days)
        if len(unmatched):
            sys.exit(f"❌ Usage CSV has dates with no XLSX file in {logs_dir}:\n"
                     f"   {list(unmatched.strftime('%Y-%m-%d'))}\n"
                     f"   Wrong --logs-dir, or the usage CSV is stale.")
        no_milk = days.difference(daily.index)
        if len(no_milk):
            print(f"⚠️  {len(no_milk)} operating day(s) with no milk drinks, "
                  f"kept as zeros: {list(no_milk.strftime('%Y-%m-%d'))}")
        daily = daily.reindex(days, fill_value=0)
        daily.index.name = "date"

    if exclude_path is not None and exclude_path.exists():
        excl = pd.read_csv(exclude_path, parse_dates=["date"])
        hit = excl[excl["date"].isin(daily.index)]
        for _, e in hit.iterrows():
            print(f"➖ Excluding {e['date']:%Y-%m-%d}: {e['reason']}")
        daily = daily.drop(index=hit["date"])

    daily = daily.reset_index()
    daily["day_of_week"] = daily["date"].dt.day_name()
    daily["total_milk_oz"] = daily[OZ_COLUMNS].sum(axis=1)
    daily = daily[["date", "day_of_week", "n_drinks", *OZ_COLUMNS, "total_milk_oz"]]
    daily["date"] = daily["date"].dt.strftime("%Y-%m-%d")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    daily.to_csv(output_path, index=False)

    print(f"✅ Wrote {output_path}")
    print(f"   {len(daily)} operating days, {daily['date'].iloc[0]} to {daily['date'].iloc[-1]}")
    print(f"   {int(daily['n_drinks'].sum())} milk drinks in total")
    print("\nPer-day summary (oz):")
    print(daily[["n_drinks", *OZ_COLUMNS, "total_milk_oz"]].describe()
          .loc[["mean", "std", "min", "max"]].round(1).to_string())
    return daily


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--input", type=Path, default=PROJECT_DIR / "greenbean_milk_usage.csv",
                    help="milk usage CSV from the parser (default: project folder)")
    ap.add_argument("--output", type=Path, default=PROJECT_DIR / "greenbean_daily_totals.csv",
                    help="where to write daily totals (default: project folder)")
    ap.add_argument("--exclude", type=Path, default=PROJECT_DIR / "excluded_days.csv",
                    help="CSV of dates to drop (date, reason); default: project folder")
    ap.add_argument("--logs-dir", type=Path, default=None,
                    help="XLSX folder the usage CSV came from; adds zero rows for "
                         "operating days with no milk drinks and checks for duplicate days")
    args = ap.parse_args()
    if not args.input.exists():
        sys.exit(f"❌ {args.input} not found. Run parse_greenbean_logs.py first.")
    aggregate(args.input, args.output, args.logs_dir, args.exclude)


if __name__ == "__main__":
    main()
