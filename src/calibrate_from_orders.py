#!/usr/bin/env python3
"""
Calibration factors from 2025-26 order records (plan section 3, step 3).
Reports only; nothing is written to order_config.py.

factor = ounces delivered / ounces estimated from the POS (daily totals), per
term and category, over the term minus its first open week (stocking-up
orders land then). Deliveries count by delivery date; estimated demand by
operating day; both over [first open day + 7, last open day].
Also reported:
  slope  least-squares slope of cumulative delivered on cumulative estimated
         (with intercept) over the same window; insensitive to stock on hand
         at the window's start and end.
  full   delivered / estimated over the whole term incl. pre-term orders.

Pack sizes (oz): gallon 128 (whole, nonfat), half gallon 64 (heavy cream),
case of 12 x 32 oz cartons 384 (oat [confirmed], soy, coconut [assumed]).
LAD rows: status != not_delivered (requests, not invoices).
Half & half and whipped cream are not counted (not tracked by the parser).

Writes (overwriting) results/calibration/:
  calibration_factors.csv, cumulative.csv,
  cumulative_ordered_vs_estimated.{png,pdf}
"""

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from plot_fall2026 import GRID, INK, MUTED, SHADE

PROJECT_DIR = Path(__file__).resolve().parent.parent   # repo root
PARSED = PROJECT_DIR / "order_records_parsed"
OUT = PROJECT_DIR / "results" / "calibration"
PACK_OZ = {"whole": 128, "nonfat": 128, "heavy_cream": 64, "oat": 384, "soy": 384, "coconut": 384}
CATEGORY = {"whole": "dairy_oz", "nonfat": "dairy_oz", "heavy_cream": "heavy_cream_oz",
            "oat": "non_dairy_oz", "soy": "non_dairy_oz", "coconut": "non_dairy_oz"}
CATS = [("dairy_oz", "Dairy"), ("non_dairy_oz", "Non-dairy"), ("heavy_cream_oz", "Heavy cream")]
TERMS = {"fall 2025": ("2025-08-01", "2025-12-31"), "spring 2026": ("2026-01-01", "2026-06-30")}
WARMUP_DAYS = 7
ORDERED, ESTIMATED = "#2a78d6", "#eb6834"


def deliveries():
    inv = pd.read_csv(PARSED / "invoice_lines.csv", parse_dates=["delivery_date"])
    inv = inv[inv["product"].isin(PACK_OZ)][["delivery_date", "product", "qty"]]
    lad = pd.read_csv(PARSED / "lad_orders.csv", parse_dates=["expected_delivery"])
    lad = lad[lad["status"] != "not_delivered"]
    lad = pd.DataFrame({"delivery_date": lad["expected_delivery"], "product": "oat", "qty": lad["oat_cases"]})
    d = pd.concat([inv, lad], ignore_index=True)
    d["oz"] = d["qty"] * d["product"].map(PACK_OZ)
    d["category"] = d["product"].map(CATEGORY)
    return d.groupby(["delivery_date", "category"])["oz"].sum().unstack(fill_value=0).rename_axis("date")


def main():
    est = pd.read_csv(PROJECT_DIR / "greenbean_daily_totals.csv", parse_dates=["date"]).set_index("date")
    dlv = deliveries()
    rows, cum_rows = [], []
    for term, (a, b) in TERMS.items():
        e = est.loc[a:b, [c for c, _ in CATS]]
        start, end = e.index.min(), e.index.max()
        w0 = start + pd.Timedelta(days=WARMUP_DAYS)
        days = pd.date_range(dlv.loc[a:b].index.min(), end)
        de = e.reindex(days, fill_value=0)
        dd = dlv.reindex(days, fill_value=0).reindex(columns=de.columns, fill_value=0)
        for c, label in CATS:
            win = (days >= w0) & (days <= end)
            ce, cd = de.loc[win, c].cumsum(), dd.loc[win, c].cumsum()
            slope = np.polyfit(ce.values, cd.values, 1)[0]
            rows.append({"term": term, "category": c, "window": f"{w0.date()}..{end.date()}",
                         "open_days": int((e.loc[w0:end, c].notna()).sum()),
                         "delivered_oz": round(dd.loc[win, c].sum()), "estimated_oz": round(de.loc[win, c].sum()),
                         "factor": dd.loc[win, c].sum() / de.loc[win, c].sum(), "slope": slope,
                         "full_term_factor": dd[c].sum() / de[c].sum(),
                         "pre_window_delivered_oz": round(dd.loc[days < w0, c].sum())})
        cum = pd.DataFrame({"date": days, "term": term})
        for c, _ in CATS:
            cum[f"{c}_delivered_cum"] = dd[c].cumsum().values
            cum[f"{c}_estimated_cum"] = de[c].cumsum().values
        cum["first_open_day"], cum["window_start"] = start, w0
        cum_rows.append(cum)
    f = pd.DataFrame(rows)
    both = (f.groupby("category")[["delivered_oz", "estimated_oz"]].sum()
            .assign(factor=lambda x: x["delivered_oz"] / x["estimated_oz"]).reset_index().assign(term="2025-26"))
    f = pd.concat([f, both], ignore_index=True)
    OUT.mkdir(parents=True, exist_ok=True)
    f.to_csv(OUT / "calibration_factors.csv", index=False, float_format="%.3f")
    cum = pd.concat(cum_rows, ignore_index=True)
    cum.to_csv(OUT / "cumulative.csv", index=False, float_format="%.0f")
    plot(cum, f)
    show = f.pivot(index="category", columns="term", values=["factor", "slope", "full_term_factor"]).round(2)
    print(show.to_string())
    print("\n" + f[f["term"] != "2025-26"][["term", "category", "window", "open_days", "delivered_oz",
                                            "estimated_oz", "pre_window_delivered_oz"]].to_string(index=False))


def plot(cum, f):
    fig, axes = plt.subplots(3, 2, figsize=(11, 8.5), dpi=150, sharex="col")
    for j, term in enumerate(TERMS):
        g = cum[cum["term"] == term]
        for i, (c, label) in enumerate(CATS):
            ax = axes[i, j]
            ax.axvspan(g["date"].min(), g["window_start"].iloc[0], color=SHADE, zorder=0)
            ax.step(g["date"], g[f"{c}_delivered_cum"] / 1000, where="post", color=ORDERED, lw=1.8,
                    label="Delivered (orders)")
            ax.plot(g["date"], g[f"{c}_estimated_cum"] / 1000, color=ESTIMATED, lw=1.8,
                    label="Estimated from POS")
            r = f[(f["term"] == term) & (f["category"] == c)].iloc[0]
            ax.text(0.02, 0.93, f"{label}: factor {r['factor']:.2f}", transform=ax.transAxes, va="top",
                    fontsize=9, color=INK)
            ax.set_ylim(bottom=0)
            ax.grid(axis="y", color=GRID, lw=0.8)
            ax.set_axisbelow(True)
            for s in ("top", "right"):
                ax.spines[s].set_visible(False)
            for s in ("left", "bottom"):
                ax.spines[s].set_color(MUTED)
            ax.tick_params(colors=MUTED, labelsize=8)
            if j == 0:
                ax.set_ylabel("Cumulative oz (thousands)", color=INK, fontsize=9)
            if i == 0:
                ax.set_title(term.capitalize(), color=INK, fontsize=10, loc="left")
        axes[-1, j].xaxis.set_major_locator(mdates.MonthLocator())
        axes[-1, j].xaxis.set_major_formatter(mdates.DateFormatter("%b"))
    axes[0, 0].legend(frameon=False, fontsize=9, loc="lower right", labelcolor=INK)
    fig.text(0.01, 0.99, "Ordered vs. estimated milk, 2025–26", fontsize=12, fontweight="bold", color=INK,
             va="top")
    fig.text(0.01, 0.962, "Factor = delivered ÷ estimated after the first open week (shaded: pre-term "
             "orders and first week, excluded)", fontsize=9, color=MUTED, va="top")
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    for ext in ("png", "pdf"):
        fig.savefig(OUT / f"cumulative_ordered_vs_estimated.{ext}", dpi=300)


if __name__ == "__main__":
    main()
