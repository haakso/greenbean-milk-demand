#!/usr/bin/env python3
"""
Poster figures for the fall 2026 test (run `fall2026_test.py score` first).

  Figure 2: forecast vs. actual by day, every model, one panel per category
            -> results/fall2026/forecast_vs_actual.{png,pdf}
  Figure 3: model table, fall 2026 errors + 2025-26 dow_3 LOO reference
            -> results/fall2026/model_table.{csv,png}
Overwrites those files.
"""

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd

from fall2026_test import OUT

INK, MUTED, GRID, SHADE = "#1f1f1e", "#6b6a65", "#e4e3df", "#f3f2ee"
MODELS = [  # model, label, color (fixed categorical order), marker
    ("dow3_lastyear", "dow_3 (last year)", "#2a78d6", "o"),
    ("RF-A", "RF-A calendar", "#eb6834", "s"),
    ("RF-B", "RF-B + weather", "#1baf7a", "^"),
    ("RF-C", "RF-C + time of day", "#eda100", "D"),
]
CATS = [("dairy_oz", "Dairy"), ("non_dairy_oz", "Non-dairy"), ("heavy_cream_oz", "Heavy cream")]


def style(ax):
    ax.grid(axis="y", color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(MUTED)
    ax.tick_params(colors=MUTED, labelsize=8)


def figure_forecast_vs_actual(p):
    p = p.assign(date=pd.to_datetime(p["date"]))
    early_end = p.loc[p["period"] == "first_3_open_weeks", "date"].max() + pd.Timedelta(hours=12)
    fig, axes = plt.subplots(3, 1, figsize=(10, 8.5), sharex=True, dpi=150)
    for ax, (cat, label) in zip(axes, CATS):
        g = p[p["category"] == cat]
        ax.axvspan(g["date"].min() - pd.Timedelta(hours=12), early_end, color=SHADE, zorder=0)
        for model, mlabel, color, marker in MODELS:
            s = g[g["model"] == model].sort_values("date")
            ax.plot(s["date"], s["predicted"], color=color, lw=1.5, marker=marker, ms=3.5,
                    label=mlabel, zorder=2)
        act = g[g["model"] == MODELS[0][0]].sort_values("date")
        ax.plot(act["date"], act["actual"], color=INK, lw=2.2, marker="o", ms=5, mec="white",
                mew=1, label="Actual (estimated from POS)", zorder=3)
        ax.set_ylim(bottom=0)
        ax.set_ylabel(f"{label} (oz/day)", color=INK, fontsize=9)
        style(ax)
    a = axes[1]
    closure = pd.Timestamp("2026-09-25")
    y = p[(p["category"] == "non_dairy_oz") & (p["date"] == closure)]["actual"].iloc[0]
    a.annotate("early closure", (closure, y), xytext=(0, -22), textcoords="offset points",
               ha="center", fontsize=8, color=MUTED, arrowprops=dict(arrowstyle="-", color=MUTED, lw=0.8))
    axes[0].text(0.005, 0.04, "first 3 open weeks", transform=axes[0].transAxes, fontsize=8, color=MUTED)
    axes[-1].xaxis.set_major_locator(mdates.WeekdayLocator(byweekday=mdates.MO))
    axes[-1].xaxis.set_major_formatter(mdates.DateFormatter("%b %-d"))
    axes[-1].set_xlabel("Date (fall 2026; ticks on Mondays)", color=INK, fontsize=9)
    axes[0].legend(ncol=5, frameon=False, fontsize=8, loc="lower left", bbox_to_anchor=(0, 1.0),
                   labelcolor=INK, handlelength=1.8, columnspacing=1.2)
    fig.text(0.01, 0.985, "Fall 2026 forecast vs. actual: models trained only on 2025–26",
             fontsize=12, fontweight="bold", color=INK, va="top")
    fig.text(0.01, 0.955, "No fall 2026 sales used as inputs · estimated demand, uncalibrated",
             fontsize=9, color=MUTED, va="top")
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    for ext in ("png", "pdf"):
        fig.savefig(OUT / f"forecast_vs_actual.{ext}", dpi=300)


def figure_model_table(met):
    names = {"dow3_lastyear": "dow_3 (last year)", "RF-A": "RF-A calendar", "RF-B": "RF-B + weather",
             "RF-C": "RF-C + time of day", "dow3_recent_LOO_2025_26": "Ref: dow_3 recent, 2025–26 LOO"}
    m = met[met["scope"].isin(["all", "2025-26 LOO"])].copy()
    rows = []
    for key, name in names.items():
        r = {"Model": name, "Days": int(m.loc[m["model"] == key, "n_days"].iloc[0])}
        for cat, label in CATS:
            x = m[(m["model"] == key) & (m["category"] == cat)].iloc[0]
            r[f"{label} MAE (oz)"] = round(x["MAE"])
            r[f"{label} MAPE"] = f"{x['MAPE_pct']:.0f}%"
            r[f"{label} bias (oz)"] = f"{x['bias']:+.0f}"
        rows.append(r)
    t = pd.DataFrame(rows)
    t.to_csv(OUT / "model_table.csv", index=False)

    fig, ax = plt.subplots(figsize=(11, 2.6), dpi=150)
    ax.axis("off")
    cols = ["Model", "Days"] + [f"{l} {k}" for _, l in CATS for k in ("MAE (oz)", "MAPE", "bias (oz)")]
    tab = ax.table(cellText=t[cols].astype(str).values, colLabels=[c.replace(" ", "\n", 1) for c in cols],
                   loc="center", cellLoc="center", colLoc="center")
    tab.auto_set_font_size(False)
    tab.set_fontsize(8.5)
    tab.scale(1, 1.7)
    best = {c: t.iloc[:4][c].min() for c in cols if "MAE" in c}
    for (i, j), cell in tab.get_celld().items():
        cell.set_edgecolor(GRID)
        cell.get_text().set_color(INK)
        if i == 0:
            cell.set_text_props(fontweight="bold")
            cell.set_facecolor(SHADE)
        elif i == len(t):
            cell.get_text().set_color(MUTED)
            cell.get_text().set_style("italic")
        elif cols[j] in best and t.iloc[i - 1][cols[j]] == best[cols[j]]:
            cell.set_text_props(fontweight="bold")
        if j == 0:
            cell.set_text_props(ha="left")
            cell._loc = "left"
    tab.auto_set_column_width(list(range(len(cols))))
    fig.text(0.01, 0.97, "Fall 2026 forecast error (36 days) · bold = lowest MAE · bias = forecast − actual",
             fontsize=10, fontweight="bold", color=INK, va="top")
    fig.tight_layout(rect=(0, 0, 1, 0.9))
    fig.savefig(OUT / "model_table.png", dpi=300)


def main():
    p = pd.read_csv(OUT / "predictions.csv")
    met = pd.read_csv(OUT / "metrics.csv")
    figure_forecast_vs_actual(p)
    figure_model_table(met)
    print(f"Wrote forecast_vs_actual.png/.pdf, model_table.csv/.png to {OUT}")


if __name__ == "__main__":
    main()
