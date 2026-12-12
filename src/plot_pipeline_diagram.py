#!/usr/bin/env python3
"""
Pipeline diagram for the paper's Code Architecture section (figure*, full
text width). Each box is a component (script) with the data it outputs;
gray dashed boxes are private inputs. Drawn by hand, no data read.

Writes results/paper/pipeline_diagram.{pdf,png}.
"""

from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

PROJECT_DIR = Path(__file__).resolve().parent.parent   # repo root
OUT = PROJECT_DIR / "results" / "paper"

INK, MUTED, EDGE, INPUT_FILL, LANE = "#1f1f1f", "#5f5f5f", "#3a3a3a", "#ededed", "#f6f6f6"
W, H = 7.0, 3.2                # figure size (in); text width of a two-column paper
BW, BH = 1.1, 0.56             # box size (in)
COLS = [0.75, 2.1, 3.45, 4.8, 6.15]
ROWS = {"T": 2.62, "M": 1.6, "B": 0.58}

# key: (col, row, title, output line, is_input)
BOXES = {
    "cal":    (2, "T", "Calendar, weather", "dates, temperatures", True),
    "rf":     (3, "T", "Random forests", "fall 2026 forecasts", False),
    "ma":     (4, "T", "Moving averages", "walk-forward errors", False),
    "pos":    (0, "M", "POS exports", "XLSX, one per day", True),
    "clean":  (1, "M", "Privacy cleaning", "student info removed", False),
    "parse":  (2, "M", "Parser", "milk oz per drink", False),
    "agg":    (3, "M", "Aggregator", "daily oz by category", False),
    "orders": (0, "B", "Supplier orders", "invoices, emails", True),
    "orec":   (1, "B", "Order records", "ordered oz", False),
    "calib":  (2, "B", "Calibration", "shares, factors", False),
    "engine": (3, "B", "Order engine", "order per product", False),
    "replay": (4, "B", "Order replay", "stockouts, stock held", False),
}
LANES = [("T", "Forecasting"), ("M", "Estimating demand"), ("B", "Ordering")]


def center(key):
    c, r, *_ = BOXES[key]
    return COLS[c], ROWS[r]


def edge(key, side):
    x, y = center(key)
    return {"l": (x - BW / 2, y), "r": (x + BW / 2, y), "t": (x, y + BH / 2), "b": (x, y - BH / 2),
            "bl": (x - BW / 4, y - BH / 2), "br": (x + BW / 4, y - BH / 2),
            "tl": (x - BW / 4, y + BH / 2), "tr": (x + BW / 4, y + BH / 2)}[side]


def arrow(ax, a, b, label=None, lxy=None, ha="center"):
    ax.add_patch(FancyArrowPatch(a, b, arrowstyle="-|>", mutation_scale=8, lw=0.9,
                                 color=EDGE, shrinkA=1.5, shrinkB=1.5))
    if label:
        ax.text(*lxy, label, fontsize=6.6, color=MUTED, style="italic", ha=ha, va="center")


def main():
    plt.rcParams["font.family"] = "DejaVu Sans"
    fig = plt.figure(figsize=(W, H))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W)
    ax.set_ylim(0, H)
    ax.axis("off")

    # Lane bands with labels on the left edge
    for r, name in LANES:
        y = ROWS[r]
        ax.add_patch(FancyBboxPatch((0.06, y - 0.38), W - 0.12, 0.88,
                                    boxstyle="round,pad=0,rounding_size=0.06",
                                    fc=LANE, ec="none", zorder=0))
        ax.text(0.06 + 0.06, y + 0.47, name, fontsize=6.6, color=MUTED,
                fontweight="bold", ha="left", va="top")

    for key, (c, r, title, out, is_input) in BOXES.items():
        x, y = COLS[c], ROWS[r]
        ax.add_patch(FancyBboxPatch((x - BW / 2, y - BH / 2), BW, BH,
                                    boxstyle="round,pad=0,rounding_size=0.05",
                                    fc=INPUT_FILL if is_input else "white", ec=EDGE,
                                    lw=0.8, ls=(0, (3, 2)) if is_input else "-", zorder=2))
        ax.text(x, y + 0.09, title, fontsize=7.4, color=INK, fontweight="bold",
                ha="center", va="center", zorder=3)
        ax.text(x, y - 0.11, out, fontsize=6.4, color=MUTED, ha="center", va="center", zorder=3)

    # Estimating demand
    for a, b in [("pos", "clean"), ("clean", "parse"), ("parse", "agg")]:
        arrow(ax, edge(a, "r"), edge(b, "l"))
    # Forecasting
    arrow(ax, edge("cal", "r"), edge("rf", "l"))
    arrow(ax, edge("agg", "t"), edge("rf", "b"))
    arrow(ax, edge("agg", "tr"), edge("ma", "bl"))
    # Ordering
    for a, b in [("orders", "orec"), ("orec", "calib"), ("calib", "engine"), ("engine", "replay")]:
        arrow(ax, edge(a, "r"), edge(b, "l"))
    a, b = edge("agg", "bl"), edge("calib", "tr")
    arrow(ax, a, b, "estimated oz", ((a[0] + b[0]) / 2 - 0.1, (a[1] + b[1]) / 2 + 0.04), ha="right")
    arrow(ax, edge("agg", "b"), edge("engine", "t"), "dow_3\nforecasts",
          (COLS[3] + 0.06, ROWS["M"] - 0.5), ha="left")
    x0, y0 = COLS[4] + BW / 4, ROWS["T"] - BH / 2          # moving averages, bottom right
    x1, y1 = COLS[3] + BW / 2, ROWS["B"] + 0.12          # order engine, right edge
    xm = x0 + (x1 - x0) * (y0 - ROWS["M"]) / (y0 - y1)    # line's x at the middle row
    arrow(ax, (x0, y0), (x1, y1), "safety stock", (xm + 0.1, ROWS["M"]), ha="left")

    OUT.mkdir(parents=True, exist_ok=True)
    for ext in ("pdf", "png"):
        fig.savefig(OUT / f"pipeline_diagram.{ext}", dpi=300)
    print(f"Wrote pipeline_diagram.pdf / .png to {OUT}")


if __name__ == "__main__":
    main()
