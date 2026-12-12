#!/usr/bin/env python3
"""
Phase 1: evaluate moving-average forecasts on the 2025–26 leave-one-out splits.

Methods (all use only operating days before the test day; later days in
train.csv are never used):
  ma_K    - mean of the K operating days right before the test day
  dow_N   - mean of the last N operating days with the same weekday as the
            test day (e.g. the last 3 Saturdays)
  wdow_lin_N - weighted dow_N, linear weights: newest N, then N-1, ..., 1
  wdow_exp_N - weighted dow_N, exponential weights: newest 1, then d, d², ...
               (d = --exp-decay, default 0.5)

Scopes:
  own                - every test day the method can forecast (needs K prior
                       days, or N prior same-weekday days)
  common             - only the test days every method in this run can
                       forecast, so methods are compared on identical days
  common_excl_break  - common, minus test days where any method's window spans
                       a long closure (a calendar gap of --break-days or more
                       between consecutive window days or before the test
                       day), i.e. days just after winter break. Matches the
                       warm-up rule for fall 2026.

Metrics per milk category: MAE, RMSE, MAPE (%), bias (mean of forecast −
actual; positive = over-forecast), plus the mean actual for scale.

Correctness check: every forecast is recomputed independently from
greenbean_daily_totals.csv with pandas rolling means (grouped by weekday for
dow_N); the script stops if anything disagrees.

Usage:
  python evaluate_moving_average.py --windows 7 14 21 --weekday-weeks 1 2 3 \
      --weighted lin2 lin3 exp2 exp3
Writes (overwriting files with the same names):
  results/moving_average/{method}_predictions.csv  - one row per test day
  results/moving_average/comparison.csv            - metrics, all methods and scopes
"""

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from make_loo_splits import load_splits

PROJECT_DIR = Path(__file__).resolve().parent.parent   # repo root
TARGETS = ["dairy_oz", "non_dairy_oz", "heavy_cream_oz"]
REPORTED = TARGETS + ["total_milk_oz"]   # total is for context, not a target
OUT_DIR = PROJECT_DIR / "results" / "moving_average"
SCOPES = ["own", "common", "common_excl_break"]


def window_for(method: str, n: int, past: pd.DataFrame, test_row) -> pd.DataFrame:
    if method == "ma":
        return past.tail(n)
    return past[past["day_of_week"] == test_row["day_of_week"]].tail(n)


def weights_for(method: str, n: int, decay: float) -> np.ndarray:
    """Weights for a window ordered oldest → newest."""
    if method == "wdow_lin":
        return np.arange(1, n + 1, dtype=float)
    if method == "wdow_exp":
        return decay ** np.arange(n - 1, -1, -1, dtype=float)
    return np.ones(n)


def forecast_from_splits(method: str, n: int, break_days: int,
                         decay: float = 0.5) -> pd.DataFrame:
    w = weights_for(method, n, decay)
    rows = []
    for info, train, test in load_splits(min_prior_days=n, logs_dir=PROJECT_DIR):
        t = test.iloc[0]
        past = train[train["op_day"] < t["op_day"]].sort_values("op_day")
        window = window_for(method, n, past, t)
        if len(window) < n:
            continue   # not enough same-weekday history yet
        dates = list(window["date"]) + [t["date"]]
        # For dow_N the window days are a week apart, so a normal gap is 7
        normal = 1 if method == "ma" else 7
        max_extra_gap = max((b - a).days - normal for a, b in zip(dates, dates[1:]))
        row = {"method": f"{method}_{n}", "op_day": int(t["op_day"]),
               "date": t["date"].strftime("%Y-%m-%d"), "day_of_week": t["day_of_week"],
               "window_start": window["date"].iloc[0].strftime("%Y-%m-%d"),
               "window_crosses_break": max_extra_gap >= break_days - 1}
        for c in REPORTED:
            row[f"actual_{c}"] = t[c]
            row[f"pred_{c}"] = np.average(window[c], weights=w)
        rows.append(row)
    return pd.DataFrame(rows)


def check_independently(pred: pd.DataFrame, method: str, n: int, decay: float = 0.5):
    """Recompute forecasts straight from the daily totals and compare."""
    w = weights_for(method, n, decay)
    daily = pd.read_csv(PROJECT_DIR / "greenbean_daily_totals.csv")
    daily = daily.sort_values("date").reset_index(drop=True)
    for c in REPORTED:
        if method == "ma":
            daily[f"check_{c}"] = daily[c].rolling(n).mean().shift(1)
        else:
            daily[f"check_{c}"] = (daily.groupby("day_of_week")[c].transform(
                lambda s: s.rolling(n).apply(lambda x: (x * w).sum() / w.sum(), raw=True)
                .shift(1)))
    merged = pred.merge(daily, on="date", how="left")
    expected_days = daily.dropna(subset=[f"check_{REPORTED[0]}"])
    if len(pred) != len(expected_days):
        sys.exit(f"❌ {method}_{n}: {len(pred)} forecasts, expected {len(expected_days)}.")
    for c in REPORTED:
        if not np.allclose(merged[f"pred_{c}"], merged[f"check_{c}"]):
            sys.exit(f"❌ {method}_{n}: forecasts for {c} disagree with the independent check.")
        if not np.allclose(merged[f"actual_{c}"], merged[c]):
            sys.exit(f"❌ {method}_{n}: actuals for {c} disagree with the daily totals.")
    print(f"✅ {method}_{n}: all {len(pred)} forecasts match the independent check")


def metrics(p: pd.DataFrame, method: str, scope: str) -> list:
    rows = []
    for c in REPORTED:
        err = p[f"pred_{c}"] - p[f"actual_{c}"]
        nonzero = p[f"actual_{c}"] != 0
        rows.append({
            "method": method, "scope": scope, "category": c, "n_days": len(p),
            "mean_actual": p[f"actual_{c}"].mean(),
            "MAE": err.abs().mean(),
            "RMSE": np.sqrt((err ** 2).mean()),
            "MAPE_pct": (err[nonzero].abs() / p.loc[nonzero, f"actual_{c}"]).mean() * 100,
            "bias": err.mean(),
            "n_zero_actual_skipped_in_MAPE": int((~nonzero).sum()),
        })
    return rows


def main():
    ap = argparse.ArgumentParser(description="Evaluate moving-average forecasts on the LOO splits.")
    ap.add_argument("--windows", type=int, nargs="*", default=[7, 14, 21],
                    help="ma_K lookback windows in operating days (default: 7 14 21)")
    ap.add_argument("--weekday-weeks", type=int, nargs="*", default=[1, 2, 3],
                    help="dow_N: number of past same-weekday days (default: 1 2 3)")
    ap.add_argument("--weighted", nargs="*", default=[],
                    help="weighted same-weekday methods, e.g. lin3 exp3 "
                         "(linear or exponential weights over the last N same weekdays)")
    ap.add_argument("--exp-decay", type=float, default=0.5,
                    help="weight ratio between consecutive weeks for exp (default: 0.5)")
    ap.add_argument("--break-days", type=int, default=14,
                    help="a calendar gap this long counts as a break (default: 14, "
                         "i.e. only winter break in 2025–26)")
    args = ap.parse_args()
    methods = [("ma", k) for k in args.windows] + [("dow", n) for n in args.weekday_weeks]
    for spec in args.weighted:
        scheme, n = spec[:3], spec[3:]
        if scheme not in ("lin", "exp") or not n.isdigit():
            sys.exit(f"❌ --weighted {spec}: use lin<N> or exp<N>, e.g. lin3")
        methods.append((f"wdow_{scheme}", int(n)))
    if not methods:
        sys.exit("Nothing to run: pass --windows and/or --weekday-weeks.")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    preds = {}
    for method, n in methods:
        p = forecast_from_splits(method, n, args.break_days, args.exp_decay)
        check_independently(p, method, n, args.exp_decay)
        p.to_csv(OUT_DIR / f"{method}_{n}_predictions.csv", index=False)
        preds[f"{method}_{n}"] = p

    common = set.intersection(*(set(p["date"]) for p in preds.values()))
    crossing = set().union(*(set(p.loc[p["window_crosses_break"], "date"]) for p in preds.values()))
    rows = []
    for name, p in preds.items():
        rows += metrics(p, name, "own")
        rows += metrics(p[p["date"].isin(common)], name, "common")
        rows += metrics(p[p["date"].isin(common - crossing)], name, "common_excl_break")
    out = pd.DataFrame(rows)
    out.to_csv(OUT_DIR / "comparison.csv", index=False)
    print(f"\n   Wrote {OUT_DIR}/{{method}}_predictions.csv and comparison.csv")
    print(f"   common: {len(common)} test days ({min(common)} to {max(common)}); "
          f"common_excl_break: {len(common - crossing)}")

    cols = ["method", "n_days", "MAE", "RMSE", "MAPE_pct", "bias"]
    with pd.option_context("display.width", 160, "display.float_format", "{:,.1f}".format):
        for scope in ("common", "common_excl_break"):
            print(f"\n=== {scope} ===")
            for c in TARGETS:
                print(f"\n{c}:")
                print(out[(out["scope"] == scope) & (out["category"] == c)][cols]
                      .sort_values("MAE").to_string(index=False))


if __name__ == "__main__":
    main()
