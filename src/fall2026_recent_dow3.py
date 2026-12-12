#!/usr/bin/env python3
"""
Follow-up to the fall 2026 test (added 2026-11-19, after scoring): the
recent-data dow_3, i.e. the order tool's own forecast, run on fall 2026.

For each fall 2026 day d after the first 3 open weeks: mean of the last 3
same-weekday fall 2026 days before d (within 35 days), via
order_engine.forecast_category with the order date = d (one day ahead, like
the 2025-26 leave-one-out). This uses fall 2026 sales as inputs, so it answers
a different question from the frozen test ("how well does the tool do once the
term has some history?"). dow_3 was chosen on 2025-26; nothing is tuned here.

Writes (overwriting) results/fall2026/recent_dow3_predictions.csv and
recent_dow3_metrics.csv, the latter with every model on the same days.
"""

import pandas as pd

import order_config
import order_engine as E
from fall2026_test import CATEGORIES, FALL_TOTALS, OUT, metrics

MODEL = "dow3_current_year"


def main():
    hist = pd.read_csv(FALL_TOTALS)
    hist["date"] = pd.to_datetime(hist["date"]).dt.date
    scored = pd.read_csv(OUT / "predictions.csv")
    later = scored[scored["period"] == "later"]
    days = sorted(pd.to_datetime(later["date"].unique()).date)

    rows = []
    for d in days:
        for c in CATEGORIES:
            f = E.forecast_category(hist, d, d, c, order_config)
            actual = float(hist.loc[hist["date"] == d, c].iloc[0])
            rows.append({"date": d.isoformat(), "category": c, "model": MODEL, "predicted": f.oz,
                         "actual": actual, "n_same_weekday_days": f.n_obs})
    rec = pd.DataFrame(rows)
    rec.to_csv(OUT / "recent_dow3_predictions.csv", index=False, float_format="%.3f")

    both = pd.concat([later[["date", "category", "model", "predicted", "actual"]],
                      rec[["date", "category", "model", "predicted", "actual"]]])
    met = pd.DataFrame([{"model": m, "category": c, "scope": "later (after first 3 open weeks)",
                         **metrics(g)} for (m, c), g in both.groupby(["model", "category"])])
    met.to_csv(OUT / "recent_dow3_metrics.csv", index=False, float_format="%.3f")
    short = rec[rec["n_same_weekday_days"] < 3].drop_duplicates("date")
    print(f"{len(days)} days {days[0]} .. {days[-1]}; days with < 3 same-weekday days: "
          f"{', '.join(f'{r.date} ({r.n_same_weekday_days})' for r in short.itertuples()) or 'none'}")
    print(met.pivot_table(index="model", columns="category", values=["MAE", "MAPE_pct", "bias"]).round(1).to_string())


if __name__ == "__main__":
    main()
