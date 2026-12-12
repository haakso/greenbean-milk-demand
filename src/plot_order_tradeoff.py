#!/usr/bin/env python3
"""
Paper figure: stockouts vs. stock held in the 2025-26 order replay, per milk
category, at each service percentile. Run simulate_orders.py first.

x: average end-of-day stock, in days of mean daily demand
y: unmet demand, % of demand (all open simulated days)
Amounts are estimated demand from the receipt parser scaled by the per-category
CALIBRATION_FACTOR (from 2025-26 order records).

Writes (overwriting): results/order_replay/stockout_vs_stock.{png,pdf}
"""

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from simulate_orders import OUT_DIR

SERIES = [  # category, label, color (fixed categorical order), marker
    ("dairy_oz", "Dairy", "#2a78d6", "o"),
    ("non_dairy_oz", "Non-dairy", "#eb6834", "s"),
    ("heavy_cream_oz", "Heavy cream", "#1baf7a", "^"),
]
INK, MUTED, GRID = "#1f1f1e", "#6b6a65", "#e4e3df"


def main():
    cat = pd.read_csv(OUT_DIR / "summary_categories.csv")
    cat = cat[cat["run"].str.fullmatch(r"p\d+")].copy()
    cat["pct"] = cat["run"].str[1:].astype(int)

    fig, ax = plt.subplots(figsize=(6.5, 4.2), dpi=150)
    for category, label, color, marker in SERIES:
        s = cat[cat["category"] == category].sort_values("pct")
        ax.plot(s["avg_end_stock_days"], s["unmet_pct"], color=color, lw=2, marker=marker,
                ms=8, mec="white", mew=1.5, label=label, zorder=3)
        for _, r in s.iterrows():
            ax.annotate(f"p{r['pct']}", (r["avg_end_stock_days"], r["unmet_pct"]),
                        xytext=(6, 5), textcoords="offset points", fontsize=8, color=MUTED)
        last = s.iloc[0]   # p80 end: direct series label
        ax.annotate(label, (last["avg_end_stock_days"], last["unmet_pct"]), xytext=(6, -12),
                    textcoords="offset points", fontsize=9, color=INK, fontweight="bold")

    ax.set_xlabel("Average end-of-day stock (days of demand)", color=INK)
    ax.set_ylabel("Unmet demand (% of demand)", color=INK)
    ax.set_xlim(left=0)
    ax.set_ylim(0, cat["unmet_pct"].max() * 1.15)
    ax.grid(color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(MUTED)
    ax.tick_params(colors=MUTED)
    ax.legend(frameon=False, loc="upper right", labelcolor=INK)
    ax.text(0, 1.09, "Stockouts vs. stock held, 2025–26 order replay", transform=ax.transAxes,
            fontsize=12, fontweight="bold", color=INK)
    ax.set_title("Service percentiles 80 / 90 / 95 · demand calibrated to 2025–26 orders",
                 loc="left", fontsize=9, color=MUTED)
    fig.tight_layout()
    for ext in ("png", "pdf"):
        fig.savefig(OUT_DIR / f"stockout_vs_stock.{ext}", dpi=300)
    print(f"Wrote stockout_vs_stock.png / .pdf to {OUT_DIR}")


if __name__ == "__main__":
    main()
