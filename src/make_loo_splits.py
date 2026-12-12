#!/usr/bin/env python3
"""
Create leave-one-out (LOO) train/test splits from greenbean_daily_totals.csv.

One split per operating day. Split N tests on the N-th operating day and
trains on every other day. All splits are created up front, so you choose
how many early splits to skip at evaluation time based on your lookback
window. Nothing here needs to be regenerated when the window changes.

Output layout (inside ~/Desktop/greenbean_logs/):

    splits/
      splits_index.csv            <- one row per split; filter this to skip
      README.txt
      split_001__2025-09-05/
        train.csv                 <- all other days (N-1 rows)
        test.csv                  <- the held-out day (1 row)
      split_002__2025-09-08/
      ...

Numbering rule: split_NNN has exactly NNN-1 operating days before its
test day. For a k-day lookback, skip splits 001..k and start at k+1
(equivalently: keep rows of splits_index.csv where n_prior_days >= k).

Every row carries an `op_day` column (1..N, operating-day order). For a
moving average, only use train rows with op_day < the test day's op_day.
Train deliberately still contains ALL other days, per the LOO design.
"""

import argparse
import shutil
from pathlib import Path

import pandas as pd

LOGS_DIR = Path(__file__).resolve().parent.parent   # repo root
INPUT_NAME = "greenbean_daily_totals.csv"
SPLITS_DIRNAME = "splits"


def make_splits(logs_dir: Path = LOGS_DIR, overwrite: bool = False) -> None:
    input_path = logs_dir / INPUT_NAME
    splits_dir = logs_dir / SPLITS_DIRNAME

    if not input_path.exists():
        raise SystemExit(f"❌ Input not found: {input_path}\n"
                         f"   Run aggregate_daily_totals.py first.")

    if splits_dir.exists():
        if not overwrite:
            raise SystemExit(f"❌ {splits_dir} already exists. "
                             f"Re-run with --overwrite to rebuild it.")
        shutil.rmtree(splits_dir)

    df = pd.read_csv(input_path, parse_dates=["date"])
    df = df.sort_values("date").reset_index(drop=True)

    # Guard: one row per date (catches double-counted "_1" duplicate files)
    dupes = df[df["date"].duplicated(keep=False)]
    if len(dupes):
        raise SystemExit(f"❌ Duplicate dates in {INPUT_NAME}:\n"
                         f"{dupes['date'].dt.date.to_string(index=False)}")

    # Operating-day index: lookbacks count rows, not calendar days
    df.insert(1, "op_day", range(1, len(df) + 1))
    n = len(df)
    width = max(3, len(str(n)))

    splits_dir.mkdir(parents=True)
    index_rows = []

    for i, test_row in df.iterrows():
        op_day = int(test_row["op_day"])
        date_str = test_row["date"].strftime("%Y-%m-%d")
        folder = f"split_{op_day:0{width}d}__{date_str}"
        split_path = splits_dir / folder
        split_path.mkdir()

        test = df.iloc[[i]]
        train = df.drop(index=i)

        test.to_csv(split_path / "test.csv", index=False, date_format="%Y-%m-%d")
        train.to_csv(split_path / "train.csv", index=False, date_format="%Y-%m-%d")

        index_rows.append({
            "split_id": op_day,
            "folder": folder,
            "test_date": date_str,
            "day_of_week": test_row["date"].day_name(),
            "n_prior_days": op_day - 1,
            "n_train_days": len(train),
        })

    index = pd.DataFrame(index_rows)
    index.to_csv(splits_dir / "splits_index.csv", index=False)

    (splits_dir / "README.txt").write_text(
        f"Leave-one-out splits built from {INPUT_NAME} ({n} operating days).\n\n"
        f"split_NNN tests on operating day NNN and has NNN-1 prior operating days.\n"
        f"For a k-day lookback, skip splits 1..k (keep n_prior_days >= k in "
        f"splits_index.csv).\n\n"
        f"train.csv = all other days (past AND future). For moving averages, "
        f"use only rows with op_day < the test op_day.\n"
    )

    print(f"✅ Wrote {n} splits to {splits_dir}")
    print(f"   {index['test_date'].iloc[0]} (split 1) → "
          f"{index['test_date'].iloc[-1]} (split {n})")
    for k in (7, 14, 21):
        if k < n:
            print(f"   {k}-day window: splits {k + 1}–{n} "
                  f"({n - k} test days, first = {index['test_date'].iloc[k]})")


def load_splits(min_prior_days: int = 0, logs_dir: Path = LOGS_DIR):
    """
    Yield (split_info, train_df, test_df) for every split with at least
    `min_prior_days` operating days before its test day.

    Example:
        from make_loo_splits import load_splits
        for info, train, test in load_splits(min_prior_days=21):
            ...
    """
    splits_dir = logs_dir / SPLITS_DIRNAME
    index = pd.read_csv(splits_dir / "splits_index.csv")
    for _, info in index[index["n_prior_days"] >= min_prior_days].iterrows():
        path = splits_dir / info["folder"]
        train = pd.read_csv(path / "train.csv", parse_dates=["date"])
        test = pd.read_csv(path / "test.csv", parse_dates=["date"])
        yield info, train, test


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    parser.add_argument("--overwrite", action="store_true",
                        help="delete and rebuild an existing splits/ folder")
    args = parser.parse_args()
    make_splits(overwrite=args.overwrite)
