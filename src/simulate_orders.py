#!/usr/bin/env python3
"""
Replay the order suggestions over 2025-26 (never uses data_fall2026/).

Segments: runs of operating days split at gaps of more than 3 days (fall
break, Thanksgiving, winter break, spring break). Each segment is simulated
separately and starts fresh: stock resets, deliveries still on the way at the
end are dropped, and days outside every segment count as closed (forecast 0).
The excluded closure days (excluded_days.csv) fall inside segments and are
closed too: forecast 0, no demand, not counted in stockouts or stock held.
Deliveries still arrive and orders are still placed on them (supplier
schedules don't change).

Warm-up: a segment starts on its first day whose 5-week lookback holds every
weekday, so the start of each term skips its first week (after short breaks
there is history and nothing is skipped). This is shorter than the 21-day
skip in the dow_3 leave-one-out evaluation.

Starting stock, per product: the forecast for every day from the segment
start until its first delivery in the segment, plus safety stock for those
days (at the run's percentile).

Each simulated day, per product:
  1. deliveries due that day arrive (before opening);
  2. on a supplier's order day, stock is counted (minus the part of today's
     demand already used, 1 − REMAINING_TODAY_FRAC) and the suggested order
     is placed;
  3. actual demand (category oz × share × calibration) is consumed; any
     shortfall is unmet oz, and the day is a stockout day.
The replay assumes the true product split equals the config shares.

Usage:
  python simulate_orders.py                     # percentiles 80 90 95
  python simulate_orders.py --lad-cover-days 1 2 3   # also tune LAD_COVER_DAYS (at p90)
Writes (overwriting files with the same names) to results/order_replay/:
  summary_products.csv   per product: stockout days, unmet oz, end-of-day stock
  summary_categories.csv the same, summed per milk category (for the figure)
  summary_suppliers.csv  orders per week per supplier
  daily_log.csv          one row per product and day (every run)
"""

import argparse
from collections import defaultdict
from datetime import timedelta

import pandas as pd

import order_config
import order_engine as E
from suggest_orders import PROJECT_DIR, SUPPLIERS, load_history, make_safety_table

OUT_DIR = PROJECT_DIR / "results" / "order_replay"
DAY = timedelta(days=1)
BREAK_GAP_DAYS = 3


def segments(op_dates) -> list:
    """(start, end) of each run of operating days with gaps of ≤ 3 days."""
    op_dates = sorted(op_dates)
    out, start = [], op_dates[0]
    for a, b in zip(op_dates, op_dates[1:]):
        if (b - a).days > BREAK_GAP_DAYS:
            out.append((start, a))
            start = b
    out.append((start, op_dates[-1]))
    return out


def warm_start(history, start, end, cfg):
    d = start
    while d <= end:
        look = history[(history["date"] < d) & (history["date"] >= d - cfg.DOW_LOOKBACK_DAYS * DAY)]
        if look["date"].map(lambda x: x.weekday()).nunique() == 7:
            return d
        d += DAY
    return None


def start_stock(product, start, history, table, cfg, percentile, closed):
    """Forecast from `start` until the product's first delivery, plus safety."""
    sup = cfg.PRODUCTS[product][1]
    arrival = E.arrival_date(sup, E.nth_order_date_after(sup, start - DAY, 1, cfg), cfg)
    days = [start + i * DAY for i in range((arrival - start).days)]
    k = sum(d not in closed for d in days)
    return (sum(E.forecast_product(history, start, d, product, cfg, closed).oz for d in days)
            + E.safety_oz(table, product, k, percentile, cfg))


def run(history, table, cfg, percentile, label):
    actual = history.set_index("date")
    excluded = {pd.Timestamp(x).date() for x in pd.read_csv(PROJECT_DIR / "excluded_days.csv")["date"]}
    segs = segments(list(history["date"]) + list(excluded))
    seg_days = {s + i * DAY for s, e in segs for i in range((e - s).days + 1)}
    first, last = min(seg_days), max(seg_days)
    closed = ({first + i * DAY for i in range(-14, (last - first).days + 15)} - seg_days) | excluded
    products = [p for p, (_, sup) in cfg.PRODUCTS.items() if sup is not None]
    rem = cfg.REMAINING_TODAY_FRAC
    log, orders = [], []

    for seg_start, seg_end in segs:
        start = warm_start(history, seg_start, seg_end, cfg)
        if start is None:
            continue
        stock = {p: start_stock(p, start, history, table, cfg, percentile, closed) for p in products}
        pending = defaultdict(lambda: defaultdict(float))   # arrival date -> product -> oz
        d = start
        while d <= seg_end:
            for p, oz in pending.pop(d, {}).items():
                stock[p] += oz
            is_open = d not in closed
            demand = {p: (actual.at[d, cfg.PRODUCTS[p][0]] if is_open else 0.0)
                      * cfg.SHARES[p] * E.calibration(cfg, cfg.PRODUCTS[p][0]) for p in products}
            for sup in SUPPLIERS:
                if not E.can_order(sup, d, cfg):
                    continue
                assert not any(a > d and any(q for p, q in v.items() if cfg.PRODUCTS[p][1] == sup)
                               for a, v in pending.items()), f"{sup} order in transit on {d}"
                placed = False
                for p in products:
                    if cfg.PRODUCTS[p][1] != sup:
                        continue
                    counted = max(0.0, stock[p] - (1 - rem) * demand[p])
                    s = E.suggest(p, d, counted, history, table, cfg, percentile, closed)
                    if s.order_oz > 0:
                        pending[s.arrival][p] += s.order_oz
                        placed = True
                orders.append({"run": label, "supplier": sup, "date": d, "segment": str(seg_start),
                               "ordered": placed})
            for p in products:
                unmet = max(0.0, demand[p] - stock[p])
                stock[p] = max(0.0, stock[p] - demand[p])
                log.append({"run": label, "segment": str(seg_start), "date": d, "product": p,
                            "category": cfg.PRODUCTS[p][0], "open": is_open,
                            "demand_oz": demand[p], "unmet_oz": unmet, "end_stock_oz": stock[p]})
            d += DAY
    return pd.DataFrame(log), pd.DataFrame(orders)


def summarize(log, orders):
    """Stockouts and stock held over open days; orders per calendar week."""
    n_days = log.groupby("run")["date"].nunique()
    open_log = log[log["open"]]
    prod = open_log.groupby(["run", "product"]).agg(
        days=("date", "count"), demand_oz=("demand_oz", "sum"),
        stockout_days=("unmet_oz", lambda u: int((u > 1e-9).sum())), unmet_oz=("unmet_oz", "sum"),
        avg_end_stock_oz=("end_stock_oz", "mean"), max_end_stock_oz=("end_stock_oz", "max")).reset_index()
    # Category level: sum products per day first, then summarize the days
    daily = open_log.groupby(["run", "category", "date"])[["demand_oz", "unmet_oz", "end_stock_oz"]].sum().reset_index()
    cat = daily.groupby(["run", "category"]).agg(
        days=("date", "count"), demand_oz=("demand_oz", "sum"),
        stockout_days=("unmet_oz", lambda u: int((u > 1e-9).sum())), unmet_oz=("unmet_oz", "sum"),
        avg_end_stock_oz=("end_stock_oz", "mean"), max_end_stock_oz=("end_stock_oz", "max")).reset_index()
    for t in (prod, cat):
        t["unmet_pct"] = 100 * t["unmet_oz"] / t["demand_oz"]
        t["avg_end_stock_days"] = t["avg_end_stock_oz"] / (t["demand_oz"] / t["days"])
    sup = orders[orders["ordered"]].groupby(["run", "supplier"]).size().rename("orders").reset_index()
    sup["orders_per_week"] = sup["orders"] / sup["run"].map(n_days / 7)
    return prod, cat, sup


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--percentiles", type=int, nargs="+", default=[80, 90, 95])
    ap.add_argument("--lad-cover-days", type=int, nargs="*", default=[],
                    help="extra runs at the config percentile with these LAD_COVER_DAYS values")
    args = ap.parse_args()

    history = load_history()   # 2025-26 only
    table = make_safety_table(sorted(set(args.percentiles) | {order_config.SERVICE_PERCENTILE}))
    runs = [(f"p{p}", p, order_config) for p in args.percentiles]
    for n in args.lad_cover_days:
        cfg = __import__("types").SimpleNamespace(**{k: getattr(order_config, k) for k in dir(order_config) if k.isupper()})
        cfg.LAD_COVER_DAYS = n
        runs.append((f"p{order_config.SERVICE_PERCENTILE}_lad{n}", order_config.SERVICE_PERCENTILE, cfg))

    logs, orders = zip(*(run(history, table, cfg, p, label) for label, p, cfg in runs))
    log, orders = pd.concat(logs), pd.concat(orders)
    prod, cat, sup = summarize(log, orders)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    prod.to_csv(OUT_DIR / "summary_products.csv", index=False, float_format="%.2f")
    cat.to_csv(OUT_DIR / "summary_categories.csv", index=False, float_format="%.2f")
    sup.to_csv(OUT_DIR / "summary_suppliers.csv", index=False, float_format="%.2f")
    log.to_csv(OUT_DIR / "daily_log.csv", index=False, float_format="%.2f")
    first = log[log["run"] == runs[0][0]].drop_duplicates("date")
    segs = first.groupby("segment").agg(first_day=("date", "min"), last_day=("date", "max"),
                                        days=("date", "count"), closed_days=("open", lambda o: int((~o).sum())))
    print("Simulated segments:\n" + segs.to_string())
    print("\nPer product:\n" + prod.to_string(index=False, float_format="%.1f"))
    print("\nPer category:\n" + cat.to_string(index=False, float_format="%.1f"))
    print("\nOrders per week:\n" + sup.to_string(index=False, float_format="%.2f"))
    print(f"\nWrote summary_products.csv, summary_categories.csv, summary_suppliers.csv, "
          f"daily_log.csv to {OUT_DIR}")


if __name__ == "__main__":
    main()
