#!/usr/bin/env python3
"""
Fall 2026 feasibility test: can patterns learned only from 2025-26 predict
fall 2026? No fall 2026 sales are ever used as inputs; nothing is retrained.

Two steps, so that scoring happens once, on predictions fixed in advance:

  python fall2026_test.py predict
      Builds everything from 2025-26 data, the academic calendar, weather and
      the LIST of fall 2026 log files (dates only; their contents are never
      read). Writes to results/fall2026/ (overwriting):
        features_train.csv      2025-26 operating days with every feature
        features_fall2026.csv   fall 2026 days with every feature
        match_log.csv           fall 2026 day -> matched fall 2025 day, dow_3 rule
        rf_feature_importance.csv
        predictions_frozen.csv  date, category, model, predicted (no actuals)
        frozen.sha256           checksum of predictions_frozen.csv
      Weather is cached in weather/open_meteo_daily.csv (fetched once).

  python fall2026_test.py score
      The only step that reads outputs_fall2026/greenbean_daily_totals.csv.
      Stops if predictions_frozen.csv changed since `predict`, or if scoring
      already ran (pass --rescore to override, e.g. after a parser fix).
      Writes predictions.csv (date, category, model, predicted, actual, ...)
      and metrics.csv (MAE, RMSE, MAPE, bias; bias = predicted − actual).

Models (fixed 2026-11-19, not to be changed after seeing fall results):
  dow3_lastyear  mean of the same weekday 1, 2 and 3 weeks before the matched
                 fall 2025 day (fall 2025 operating days only); fewer -> mean of
                 those that exist; none -> the matched day itself.
  RF-A           calendar: weekday, term, week_of_term, days_since_break,
                 days_until_break
  RF-B           RF-A + daily high / low temperature (°F)
  RF-C           RF-B + share of the day's milk oz before 10:00, 10:00-14:00,
                 after 14:00 (training: the day's own shares; fall 2026: the
                 matched fall 2025 day's shares)
  RandomForestRegressor(n_estimators=500, min_samples_leaf=3, random_state=0),
  one per category, trained on all 2025-26 operating days.

Day matching: same week_of_term and weekday in fall 2025. If that day has no
milk total (closed, missing or excluded), the nearest same-weekday fall 2025
operating day (ties -> earlier); logged in match_log.csv.
"""

import argparse
import hashlib
import json
import sys
import urllib.request
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor

from calendar_features import build_features, load_calendar

PROJECT_DIR = Path(__file__).resolve().parent.parent   # repo root
OUT = PROJECT_DIR / "results" / "fall2026"
WEATHER = PROJECT_DIR / "weather" / "open_meteo_daily.csv"
FALL_LOGS = PROJECT_DIR / "data_fall2026"
FALL_TOTALS = PROJECT_DIR / "outputs_fall2026" / "greenbean_daily_totals.csv"
CATEGORIES = ["dairy_oz", "non_dairy_oz", "heavy_cream_oz"]
DAY = timedelta(days=1)

# Occidental College, Eagle Rock (Open-Meteo snaps to its nearest grid cell)
LAT, LON = 34.127, -118.211
WEATHER_SPANS = [("2025-08-20", "2026-05-15"), ("2026-08-20", "2026-10-15")]

CAL = ["weekday", "term_spring", "week_of_term", "days_since_break", "days_until_break"]
WX = ["temp_max_f", "temp_min_f"]
TOD = ["share_before_10", "share_10_to_14", "share_after_14"]
RF_VARIANTS = {"RF-A": CAL, "RF-B": CAL + WX, "RF-C": CAL + WX + TOD}
RF_PARAMS = dict(n_estimators=500, min_samples_leaf=3, random_state=0)
MODELS = ["dow3_lastyear"] + list(RF_VARIANTS)


# ------------------------------------------------------------------ inputs

def load_weather() -> pd.DataFrame:
    if not WEATHER.exists():
        frames = []
        for start, end in WEATHER_SPANS:
            url = ("https://archive-api.open-meteo.com/v1/archive"
                   f"?latitude={LAT}&longitude={LON}&start_date={start}&end_date={end}"
                   "&daily=temperature_2m_max,temperature_2m_min"
                   "&timezone=America%2FLos_Angeles&temperature_unit=fahrenheit")
            with urllib.request.urlopen(url, timeout=60) as r:
                j = json.load(r)
            frames.append(pd.DataFrame({"date": j["daily"]["time"],
                                        "temp_max_f": j["daily"]["temperature_2m_max"],
                                        "temp_min_f": j["daily"]["temperature_2m_min"]}))
            print(f"Fetched weather {start} .. {end} (grid {j['latitude']}, {j['longitude']})")
        WEATHER.parent.mkdir(exist_ok=True)
        pd.concat(frames).to_csv(WEATHER, index=False)
    w = pd.read_csv(WEATHER)
    w["date"] = pd.to_datetime(w["date"]).dt.date
    return w


def time_of_day_shares() -> pd.DataFrame:
    """Share of each 2025-26 day's milk oz (all three categories) by time of day."""
    u = pd.read_csv(PROJECT_DIR / "greenbean_milk_usage.csv", usecols=["date", "time"] + CATEGORIES)
    u["oz"] = u[CATEGORIES].sum(axis=1)
    hhmm = u["time"].str.slice(0, 5)
    u["bucket"] = np.select([hhmm < "10:00", hhmm < "14:00"], TOD[:2], TOD[2])
    s = u.pivot_table(index="date", columns="bucket", values="oz", aggfunc="sum", fill_value=0)
    s = s.reindex(columns=TOD, fill_value=0)
    s = s.div(s.sum(axis=1), axis=0).reset_index()
    s["date"] = pd.to_datetime(s["date"]).dt.date
    return s


def fall2026_days() -> list:
    """Operating days = names of the fall 2026 log files. Contents are not read."""
    return sorted(date.fromisoformat(p.stem) for p in FALL_LOGS.glob("*.xlsx"))


# ------------------------------------------------------------------ matching

def match_days(fall26: pd.DataFrame, train: pd.DataFrame, feats: pd.DataFrame) -> pd.DataFrame:
    f25 = feats[(feats["year"] == "2025-26") & (feats["term"] == "fall")]
    term_start = f25["date"].min()
    week1_monday = term_start - term_start.weekday() * DAY
    have = set(train.loc[train["term"] == "fall", "date"])   # fall 2025 days with a milk total
    totals = train.set_index("date")
    rows = []
    for _, r in fall26.iterrows():
        target = week1_monday + ((r["week_of_term"] - 1) * 7 + r["weekday"]) * DAY
        if target in have:
            m, rule = target, "exact"
        else:
            cands = sorted((d for d in have if d.weekday() == r["weekday"]),
                           key=lambda d: (abs((d - target).days), d))
            m, rule = cands[0], f"nearest same weekday ({target} has no total)"
        window = [m - k * 7 * DAY for k in (1, 2, 3)]
        used = [d for d in window if d in have and d >= term_start]
        if used:
            dow3 = {c: float(totals.loc[used, c].mean()) for c in CATEGORIES}
            dow_rule = f"mean of {len(used)} prior same-weekday day(s)"
        else:
            dow3 = {c: float(totals.at[m, c]) for c in CATEGORIES}
            dow_rule = "matched day itself (no prior same weekday in fall 2025)"
        rows.append({"date": r["date"], "week_of_term": r["week_of_term"], "weekday": r["weekday"],
                     "target_2025": target, "matched_2025": m, "match_rule": rule,
                     "dow3_days_used": ";".join(map(str, used)), "dow3_rule": dow_rule,
                     **{f"dow3_{c}": v for c, v in dow3.items()}})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ steps

def predict():
    feats = build_features(load_calendar())
    feats["term_spring"] = (feats["term"] == "spring").astype(int)
    weather = load_weather()

    train = pd.read_csv(PROJECT_DIR / "greenbean_daily_totals.csv")
    train["date"] = pd.to_datetime(train["date"]).dt.date
    n = len(train)
    train = (train.merge(feats, on="date", how="inner").merge(weather, on="date", how="left")
             .merge(time_of_day_shares(), on="date", how="left"))
    assert len(train) == n, "a 2025-26 operating day is outside the academic calendar"
    assert (train["academic_open"]).all(), "a 2025-26 operating day is a calendar-closed day"
    assert not train[CAL + WX + TOD].isna().any().any(), "missing training features"

    days = fall2026_days()
    fall = pd.DataFrame({"date": days}).merge(feats, on="date", how="left").merge(weather, on="date", how="left")
    assert (fall["year"] == "2026-27").all() and (fall["term"] == "fall").all(), "fall day outside fall 2026 term"
    assert fall["academic_open"].all(), "a fall 2026 operating day is calendar-closed"
    log = match_days(fall, train, feats)
    shares = train.set_index("date")[TOD]
    fall[TOD] = shares.loc[log["matched_2025"]].to_numpy()
    assert not fall[CAL + WX + TOD].isna().any().any(), "missing fall 2026 features"

    preds, importances = [], []
    for c in CATEGORIES:
        for d, row in log.set_index("date").iterrows():
            preds.append({"date": d, "category": c, "model": "dow3_lastyear", "predicted": row[f"dow3_{c}"]})
        for name, cols in RF_VARIANTS.items():
            rf = RandomForestRegressor(**RF_PARAMS).fit(train[cols], train[c])
            for d, p in zip(fall["date"], rf.predict(fall[cols])):
                preds.append({"date": d, "category": c, "model": name, "predicted": float(p)})
            importances += [{"model": name, "category": c, "feature": f, "importance": i}
                            for f, i in zip(cols, rf.feature_importances_)]

    OUT.mkdir(parents=True, exist_ok=True)
    train.drop(columns=["academic_open"]).to_csv(OUT / "features_train.csv", index=False)
    fall.drop(columns=["academic_open"]).to_csv(OUT / "features_fall2026.csv", index=False)
    log.to_csv(OUT / "match_log.csv", index=False)
    pd.DataFrame(importances).to_csv(OUT / "rf_feature_importance.csv", index=False, float_format="%.4f")
    frozen = OUT / "predictions_frozen.csv"
    pd.DataFrame(preds).to_csv(frozen, index=False, float_format="%.3f")
    (OUT / "frozen.sha256").write_text(hashlib.sha256(frozen.read_bytes()).hexdigest() + "\n")
    print(f"Training rows: {len(train)} 2025-26 days. Fall 2026 days: {len(fall)} "
          f"({fall['date'].min()} .. {fall['date'].max()}).")
    print("Match rules:\n" + log["match_rule"].str.split(" \\(").str[0].value_counts().to_string())
    print("dow_3 rules:\n" + log["dow3_rule"].value_counts().to_string())
    print(f"Froze {len(preds)} predictions in {frozen} (sha256 in frozen.sha256).")


def metrics(p: pd.DataFrame) -> dict:
    err = p["predicted"] - p["actual"]
    nz = p["actual"] != 0
    return {"n_days": len(p), "mean_actual": p["actual"].mean(), "MAE": err.abs().mean(),
            "RMSE": float(np.sqrt((err ** 2).mean())),
            "MAPE_pct": float((err[nz].abs() / p.loc[nz, "actual"]).mean() * 100), "bias": err.mean()}


def score(rescore: bool):
    frozen = OUT / "predictions_frozen.csv"
    if not frozen.exists():
        sys.exit("❌ run `python fall2026_test.py predict` first")
    if hashlib.sha256(frozen.read_bytes()).hexdigest() != (OUT / "frozen.sha256").read_text().strip():
        sys.exit("❌ predictions_frozen.csv changed since it was frozen")
    if (OUT / "metrics.csv").exists() and not rescore:
        sys.exit("❌ already scored (metrics.csv exists); pass --rescore only for a documented reason")

    pred = pd.read_csv(frozen)
    actual = pd.read_csv(FALL_TOTALS)
    if set(actual["date"]) != set(pred["date"]):
        sys.exit(f"❌ fall totals dates differ from the predicted days: "
                 f"{sorted(set(actual['date']) ^ set(pred['date']))}")
    actual = actual.melt(id_vars="date", value_vars=CATEGORIES, var_name="category", value_name="actual")
    weeks = pd.read_csv(OUT / "features_fall2026.csv", usecols=["date", "week_of_term", "weekday"])
    first_week = weeks["week_of_term"].min()
    weeks["period"] = np.where(weeks["week_of_term"] < first_week + 3, "first_3_open_weeks", "later")
    p = pred.merge(actual, on=["date", "category"]).merge(weeks, on="date")
    assert len(p) == len(pred)
    p.to_csv(OUT / "predictions.csv", index=False, float_format="%.3f")

    rows = []
    for (m, c), g in p.groupby(["model", "category"]):
        rows.append({"model": m, "category": c, "scope": "all", **metrics(g)})
        for period, gg in g.groupby("period"):
            rows.append({"model": m, "category": c, "scope": period, **metrics(gg)})
    # Reference: 2025-26 dow_3 leave-one-out (recent-data version), own scope
    loo = pd.read_csv(PROJECT_DIR / "results" / "moving_average" / "dow_3_predictions.csv")
    for c in CATEGORIES:
        rows.append({"model": "dow3_recent_LOO_2025_26", "category": c, "scope": "2025-26 LOO",
                     **metrics(loo.rename(columns={f"pred_{c}": "predicted", f"actual_{c}": "actual"}))})
    met = pd.DataFrame(rows)
    met.to_csv(OUT / "metrics.csv", index=False, float_format="%.3f")
    show = met[met["scope"].isin(["all", "2025-26 LOO"])].pivot_table(
        index="model", columns="category", values=["MAE", "MAPE_pct", "bias"])
    print(show.round(1).to_string())
    print(f"\nWrote predictions.csv and metrics.csv to {OUT}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=["predict", "score"])
    ap.add_argument("--rescore", action="store_true")
    args = ap.parse_args()
    predict() if args.step == "predict" else score(args.rescore)


if __name__ == "__main__":
    main()
