#!/usr/bin/env python3
"""
Simple poster version of the fall 2026 forecast-vs-actual chart, styled like
a default PowerPoint line chart (Aptos font, light gridlines, legend below, no
title or annotations). One chart per category: Actual, dow_3 last year,
dow_3 current year (from Sep 21), RF-B.

Writes (overwriting) results/poster/fall_simple_{dairy,non_dairy}.{png,pdf,svg}.
Run after fall2026_test.py score and fall2026_recent_dow3.py.
"""

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib import font_manager
from matplotlib.ticker import MaxNLocator

from fall2026_test import OUT as FALL

OUT = FALL.parent / "poster"
FONT_DIR = Path("/Applications/Microsoft PowerPoint.app/Contents/Resources/DFonts")
TEXT, AXIS, GRID = "#595959", "#BFBFBF", "#D9D9D9"   # PowerPoint chart defaults
SERIES = [  # model, legend label, color (Office palette)
    ("actual", "Actual", "#262626"),
    ("dow3_lastyear", "dow_3, last year", "#F4B183"),
    ("dow3_current_year", "dow_3, current year", "#C55A11"),
    ("RF-B", "RF-B + weather", "#4472C4"),
]
CATS = [("dairy_oz", "Dairy (oz/day)"), ("non_dairy_oz", "Non-dairy (oz/day)")]


def use_aptos():
    for f in ("Aptos.ttf", "Aptos-Bold.ttf"):
        if (FONT_DIR / f).exists():
            font_manager.fontManager.addfont(str(FONT_DIR / f))
    names = {f.name for f in font_manager.fontManager.ttflist}
    plt.rcParams["font.family"] = "Aptos" if "Aptos" in names else "sans-serif"
    plt.rcParams["svg.fonttype"] = "none"   # keep SVG text editable in PowerPoint


def plot(p, cat, ylabel):
    g = p[p["category"] == cat]
    fig, ax = plt.subplots(figsize=(10, 5), dpi=150)
    for model, label, color in SERIES:
        if model == "actual":
            s = g[g["model"] == "dow3_lastyear"].sort_values("date").assign(predicted=lambda d: d["actual"])
        else:
            s = g[g["model"] == model].sort_values("date")
        ax.plot(s["date"], s["predicted"], color=color, lw=2.25, label=label,
                solid_joinstyle="round", solid_capstyle="round", zorder=3 if model == "actual" else 2)
    loc = MaxNLocator(nbins=5, steps=[1, 2, 2.5, 5, 10])
    ticks = loc.tick_values(0, g[["predicted", "actual"]].max().max())
    ax.set_ylim(0, ticks[-1])   # like PowerPoint: axis ends on the gridline above the data
    ax.yaxis.set_major_locator(loc)
    ax.yaxis.set_major_formatter(matplotlib.ticker.StrMethodFormatter("{x:,.0f}"))
    ax.set_ylabel(ylabel, color=TEXT, fontsize=12)
    first = g["date"].min()
    ax.set_xticks(pd.date_range(first, g["date"].max(), freq="7D"))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %-d"))
    ax.set_xlim(first - pd.Timedelta(days=0.5), g["date"].max() + pd.Timedelta(days=0.5))
    ax.grid(axis="y", color=GRID, lw=0.75)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.tick_params(axis="both", colors=TEXT, labelsize=12, length=0, pad=6)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=len(SERIES), frameon=False,
              fontsize=12, labelcolor=TEXT, handlelength=1.6)
    fig.tight_layout()
    for ext in ("png", "pdf", "svg"):
        fig.savefig(OUT / f"fall_simple_{cat.removesuffix('_oz')}.{ext}", dpi=300)
    plt.close(fig)


def main():
    use_aptos()
    p = pd.concat([pd.read_csv(FALL / "predictions.csv"),
                   pd.read_csv(FALL / "recent_dow3_predictions.csv")], ignore_index=True)
    p["date"] = pd.to_datetime(p["date"])
    OUT.mkdir(parents=True, exist_ok=True)
    for cat, ylabel in CATS:
        plot(p, cat, ylabel)
    print(f"Wrote fall_simple_{{dairy,non_dairy}}.{{png,pdf,svg}} to {OUT} "
          f"(font: {plt.rcParams['font.family'][0]})")


if __name__ == "__main__":
    main()
