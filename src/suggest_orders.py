#!/usr/bin/env python3
"""
Suggest milk orders for one day from the stock counted at order time (dow_3).

For each supplier that takes an order that day, prints each product's
projected stock at arrival, days covered, forecast oz, safety oz, suggested
order (oz, and packs once pack sizes are set) and warnings. Settings live in
order_config.py; values still marked TODO there are listed as placeholders.

Usage:
  python suggest_orders.py --build-safety-table
      Writes safety_stock_table.csv (overwrites it) from the dow_3
      leave-one-out predictions in results/moving_average/dow_3_predictions.csv.
  python suggest_orders.py --date 2026-04-16 --stock whole=900,nonfat=900,heavy_cream=300,oat=1200
      Stock in oz. --totals picks the daily totals used as history (default:
      the 2025-26 greenbean_daily_totals.csv). The forecast needs days from the
      5 weeks before --date.

Safety stock note: residuals are one-day-ahead dow_3 errors, while orders
forecast up to 7 days ahead, so safety stock for long exposures may be
slightly too small.
"""

import argparse
import sys
from datetime import date
from pathlib import Path

import pandas as pd

import order_config as cfg
import order_engine as E

PROJECT_DIR = Path(__file__).resolve().parent.parent   # repo root
DOW3_PREDICTIONS = PROJECT_DIR / "results" / "moving_average" / "dow_3_predictions.csv"
SAFETY_TABLE = PROJECT_DIR / "safety_stock_table.csv"
SUPPLIERS = ["Driftwood", "LAD", "Reliant"]


def load_history(path=PROJECT_DIR / "greenbean_daily_totals.csv") -> pd.DataFrame:
    h = pd.read_csv(path)
    h["date"] = pd.to_datetime(h["date"]).dt.date
    return h


def make_safety_table(percentiles) -> pd.DataFrame:
    if not DOW3_PREDICTIONS.exists():
        sys.exit(f"❌ {DOW3_PREDICTIONS} not found. Run: "
                 "python evaluate_moving_average.py --weekday-weeks 3")
    p = pd.read_csv(DOW3_PREDICTIONS)
    res = pd.DataFrame({"date": pd.to_datetime(p["date"]).dt.date})
    for c in cfg.CATEGORIES:
        res[c] = p[f"actual_{c}"] - p[f"pred_{c}"]   # positive = under-forecast
    return E.safety_stock_table(res, cfg.CATEGORIES, percentiles, cfg.SAFETY_MAX_DAYS)


def parse_stock(text: str) -> dict:
    stock = {}
    for part in filter(None, text.split(",")):
        name, _, value = part.partition("=")
        name = name.strip()
        if name not in cfg.PRODUCTS:
            sys.exit(f"❌ unknown product {name!r}; products: {', '.join(cfg.PRODUCTS)}")
        stock[name] = float(value)
    return stock


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--build-safety-table", action="store_true")
    ap.add_argument("--date", type=date.fromisoformat)
    ap.add_argument("--stock", default="")
    ap.add_argument("--totals", default=PROJECT_DIR / "greenbean_daily_totals.csv")
    args = ap.parse_args()

    if args.build_safety_table:
        pcts = sorted({80, 90, 95, cfg.SERVICE_PERCENTILE})
        t = make_safety_table(pcts)
        t.to_csv(SAFETY_TABLE, index=False, float_format="%.1f")
        print(f"Wrote {SAFETY_TABLE.name} ({len(t)} rows, percentiles {pcts})")
        print(t.to_string(index=False, float_format="%.1f"))
        if not args.date:
            return
    if not args.date:
        ap.error("--date is required")
    if not SAFETY_TABLE.exists():
        sys.exit("❌ safety_stock_table.csv not found. Run with --build-safety-table first.")
    table = pd.read_csv(SAFETY_TABLE)
    if f"p{cfg.SERVICE_PERCENTILE}" not in table:
        sys.exit(f"❌ safety table has no p{cfg.SERVICE_PERCENTILE}; rebuild it with --build-safety-table")
    history = load_history(args.totals)
    stock = parse_stock(args.stock)
    closed = {date.fromisoformat(d) for d in cfg.CLOSED_DATES}
    d = args.date

    print(f"Order suggestions for {d:%A %Y-%m-%d} (dow_3, service p{cfg.SERVICE_PERCENTILE}, "
          f"calibration {cfg.CALIBRATION_FACTOR}, remaining today {cfg.REMAINING_TODAY_FRAC})")
    print(f"⚠️  Placeholder settings in use (order_config.py): {', '.join(cfg.PLACEHOLDERS)}")
    if d in closed:
        print("Shop is closed today (CLOSED_DATES).")
    any_supplier = False
    for supplier in SUPPLIERS:
        if not E.can_order(supplier, d, cfg):
            continue
        any_supplier = True
        print(f"\n== {supplier} ==")
        for product, (_, sup) in cfg.PRODUCTS.items():
            if sup != supplier:
                continue
            if product not in stock:
                print(f"  {product}: no stock count given (--stock {product}=...), skipped")
                continue
            try:
                s = E.suggest(product, d, stock[product], history, table, cfg, closed=closed)
            except ValueError as e:
                print(f"  {product}: ❌ {e}")
                continue
            print(f"  {product}: {s.decision.upper()}" + ("  [low confidence]" if s.low_confidence else ""))
            print(f"    counted now {stock[product]:.0f} oz → projected "
                  f"{'at arrival' if s.arrival else 'until next possible delivery'}: {s.projected_at_arrival:.0f} oz")
            if s.arrival:
                print(f"    arrives {s.arrival:%a %m-%d}, covers {', '.join(f'{x:%a %m-%d}' for x in s.covered)}")
                print(f"    forecast {s.forecast_oz:.0f} oz + safety {s.safety_oz:.0f} oz "
                      f"({s.exposure_days}-day exposure)")
                pack = cfg.PACK_OZ[product]
                units = f" = {s.units} × {pack:g} oz packs" if pack != 1 else ""
                print(f"    suggested order: {s.order_oz:.0f} oz{units}")
            else:
                print(f"    safety needed {s.safety_oz:.0f} oz ({s.exposure_days}-day exposure); "
                      "check again on the next order day")
            for w in s.warnings:
                print(f"    ⚠️  {w}")
    no_supplier = [p for p, (_, sup) in cfg.PRODUCTS.items() if sup is None]
    if no_supplier:
        print(f"\nNo supplier configured for: {', '.join(no_supplier)}")
    if not any_supplier:
        print("\nNo supplier takes an order today.")


if __name__ == "__main__":
    main()
