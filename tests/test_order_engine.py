"""
Tests for order_engine.py: the delivery-window table and hand-checked order
calculations. Run from the project folder:

    python tests/test_order_engine.py      (or: python -m pytest tests)

Synthetic history: every day of 2025-09-01 .. 2025-10-05 has
dairy = non_dairy = 100 × (weekday + 1) oz (Mon 100 ... Sun 700) and cream 10,
so every dow_3 forecast is exact and easy to check by hand. Tests use their
own product shares (TEST_SHARES) and calibration 1.0, not the config values.
"""
import sys
import types
from datetime import date, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import pandas as pd

import order_config
import order_engine as E


TEST_SHARES = {"whole": 0.5, "nonfat": 0.5, "heavy_cream": 1.0, "oat": 0.25, "coconut": 0.25, "soy": 0.5}


def cfg(**changes):
    c = types.SimpleNamespace(**{k: getattr(order_config, k) for k in dir(order_config) if k.isupper()})
    c.SHARES = dict(TEST_SHARES)
    c.CALIBRATION_FACTOR = 1.0   # hand-checked numbers below assume no calibration
    c.PACK_OZ = dict(c.PACK_OZ)
    c.STORAGE_CAP_OZ = dict(c.STORAGE_CAP_OZ)
    for k, v in changes.items():
        setattr(c, k, v)
    return c


D = lambda s: date.fromisoformat(s)
HISTORY = pd.DataFrame([{"date": D("2025-09-01") + timedelta(i),
                         "dairy_oz": 100.0 * ((D("2025-09-01") + timedelta(i)).weekday() + 1),
                         "non_dairy_oz": 100.0 * ((D("2025-09-01") + timedelta(i)).weekday() + 1),
                         "heavy_cream_oz": 10.0} for i in range(35)])
# Safety table: k-day safety = 10·k oz for every category.
TABLE = pd.DataFrame([{"category": c, "k_days": k, "n_windows": 99, "p90": 10.0 * k}
                      for c in order_config.CATEGORIES for k in range(1, 8)])
WEEK = {d.strftime("%a"): d for d in (D("2025-10-05") + timedelta(i) for i in range(7))}  # Sun 10-05 .. Sat 10-11
fmt = lambda days: [d.strftime("%a") for d in days]


def test_delivery_windows():
    c = cfg()
    table = [  # supplier, order, arrives, next arrival, covers
        ("Driftwood", "Sun", "Mon", "Tue", ["Mon"]),
        ("Driftwood", "Mon", "Tue", "Thu", ["Tue", "Wed"]),
        ("Driftwood", "Wed", "Thu", "Fri", ["Thu"]),
        ("Driftwood", "Thu", "Fri", "Mon", ["Fri", "Sat", "Sun"]),
        ("Reliant", "Tue", "Thu", "Tue", ["Thu", "Fri", "Sat", "Sun", "Mon"]),
        ("Reliant", "Fri", "Tue", "Thu", ["Tue", "Wed"]),
    ]
    for supplier, order, arrives, nxt, covers in table:
        cov = E.coverage(supplier, WEEK[order], c)
        assert cov.arrival.strftime("%a") == arrives, (supplier, order)
        assert cov.next_arrival.strftime("%a") == nxt, (supplier, order)
        assert fmt(cov.covered) == covers, (supplier, order, fmt(cov.covered))
    # Reliant Friday: shelf stock must last Fri (rest of today) + Sat, Sun, Mon
    assert fmt(E.coverage("Reliant", WEEK["Fri"], c).before_arrival) == ["Sat", "Sun", "Mon"]
    for supplier, days in [("Driftwood", ["Tue", "Fri", "Sat"]), ("Reliant", ["Mon", "Wed", "Thu", "Sat", "Sun"]),
                           ("LAD", ["Fri", "Sat", "Sun"])]:
        for d in days:
            assert not E.can_order(supplier, WEEK[d], c), (supplier, d)


def test_lad_windows():
    c = cfg()  # LAD_COVER_DAYS = 2, no Friday orders
    assert fmt(E.coverage("LAD", WEEK["Mon"], c, 2).covered) == ["Tue", "Wed"]
    assert fmt(E.coverage("LAD", WEEK["Wed"], c, 2).covered) == ["Thu", "Fri", "Sat", "Sun", "Mon"]
    assert fmt(E.coverage("LAD", WEEK["Thu"], c, 2).covered) == ["Fri", "Sat", "Sun", "Mon", "Tue"]
    assert fmt(E.coverage("LAD", WEEK["Thu"], c, 1).covered) == ["Fri", "Sat", "Sun", "Mon"]
    c = cfg(LAD_FRIDAY_ORDER_ARRIVES_MONDAY=True)
    assert E.arrival_date("LAD", WEEK["Fri"], c).strftime("%a") == "Mon"
    assert fmt(E.coverage("LAD", WEEK["Thu"], c, 1).covered) == ["Fri", "Sat", "Sun"]


def test_forecast():
    c = cfg()
    f = E.forecast_category(HISTORY, D("2025-10-02"), D("2025-10-04"), "dairy_oz", c)
    assert (f.oz, f.n_obs, f.low_confidence) == (600, 3, False)
    # Days on or after the order date are never used
    spiked = pd.concat([HISTORY, pd.DataFrame([{"date": D("2025-10-06"), "dairy_oz": 1e6,
                                                 "non_dairy_oz": 0, "heavy_cream_oz": 0}])])
    assert E.forecast_category(spiked, D("2025-10-06"), D("2025-10-13"), "dairy_oz", c).oz == 100
    # More than 7 days ahead is refused
    try:
        E.forecast_category(HISTORY, D("2025-10-02"), D("2025-10-10"), "dairy_oz", c)
        raise AssertionError("expected an assertion error")
    except AssertionError as e:
        assert "days after order date" in str(e)
    # Term start: only 2 Mondays (09-01, 09-08) before the order date
    f = E.forecast_category(HISTORY, D("2025-09-10"), D("2025-09-15"), "dairy_oz", c)
    assert (f.oz, f.n_obs, f.low_confidence) == (100, 2, True)
    # No same weekday at all -> mean of every day, low confidence
    f = E.forecast_category(HISTORY, D("2025-09-03"), D("2025-09-05"), "dairy_oz", c)
    assert (f.oz, f.n_obs, f.low_confidence) == (150, 0, True)
    assert E.forecast_category(HISTORY, D("2025-10-02"), D("2025-10-04"), "dairy_oz", c,
                               closed={D("2025-10-04")}).oz == 0
    # Product = category × share × calibration
    assert E.forecast_product(HISTORY, D("2025-10-02"), D("2025-10-04"), "oat",
                              cfg(CALIBRATION_FACTOR=1.2)).oz == 600 * 0.25 * 1.2
    per_cat = cfg(CALIBRATION_FACTOR={"dairy_oz": 1.1, "non_dairy_oz": 1.5, "heavy_cream_oz": 1.0})
    assert abs(E.forecast_product(HISTORY, D("2025-10-02"), D("2025-10-04"), "oat", per_cat).oz
               - 600 * 0.25 * 1.5) < 1e-9
    assert abs(E.forecast_product(HISTORY, D("2025-10-02"), D("2025-10-04"), "whole", per_cat).oz
               - 600 * 0.5 * 1.1) < 1e-9


def test_safety_table():
    days = [D("2025-09-01") + timedelta(i) for i in [0, 1, 2, 3, 4, 6]]   # 09-06 missing
    res = pd.DataFrame({"date": days, "dairy_oz": [1, 2, 3, 4, 5, 10],
                        "non_dairy_oz": [-1] * 6, "heavy_cream_oz": [10, -10, 10, -10, 10, 10]})
    t = E.safety_stock_table(res, order_config.CATEGORIES, [50], 2).set_index(["category", "k_days"])
    assert t.loc[("dairy_oz", 1), "n_windows"] == 6 and t.loc[("dairy_oz", 1), "p50"] == 3.5
    assert t.loc[("dairy_oz", 2), "n_windows"] == 4 and t.loc[("dairy_oz", 2), "p50"] == 6   # sums 3,5,7,9
    assert t.loc[("non_dairy_oz", 2), "p50"] == 0   # negative sums floored at 0
    # Cream: k=1 median 10, k=2 sums all 0 -> raised to 10 (non-decreasing in k)
    assert t.loc[("heavy_cream_oz", 1), "p50"] == 10 and t.loc[("heavy_cream_oz", 2), "p50"] == 10


def test_config_shares():
    assert set(order_config.SHARES) == set(order_config.PRODUCTS)
    for c in order_config.CATEGORIES:
        total = sum(v for p, v in order_config.SHARES.items() if order_config.PRODUCTS[p][0] == c)
        assert abs(total - 1) < 1e-9, (c, total)


def test_driftwood_thursday_order():
    # Whole (½ of dairy). Today Thu 200, covers Fri 250 + Sat 300 + Sun 350 = 900.
    # projected = 500 − 200 = 300; exposure Thu..Sun = 4 days -> safety 40 × ½ = 20
    # order = 900 + 20 − 300 = 620
    s = E.suggest("whole", D("2025-10-02"), 500, HISTORY, TABLE, cfg())
    assert (s.projected_at_arrival, s.forecast_oz, s.exposure_days, s.safety_oz, s.order_oz) == (300, 900, 4, 20, 620)
    s = E.suggest("whole", D("2025-10-02"), 500, HISTORY, TABLE, cfg(PACK_OZ={**order_config.PACK_OZ, "whole": 64}))
    assert (s.units, s.order_oz) == (10, 640)            # 620 / 64 = 9.7 -> 10 packs
    s = E.suggest("whole", D("2025-10-02"), 500, HISTORY, TABLE, cfg(STORAGE_CAP_OZ={**order_config.STORAGE_CAP_OZ, "whole": 500}))
    assert s.order_oz == 200 and any("storage cap" in w for w in s.warnings)
    s = E.suggest("whole", D("2025-10-02"), 1500, HISTORY, TABLE, cfg())
    assert (s.decision, s.order_oz) == ("no order needed", 0)
    # Counted mid-day with 40% of today still to come: projected = 500 − 0.4 × 200 = 420
    s = E.suggest("whole", D("2025-10-02"), 500, HISTORY, TABLE, cfg(REMAINING_TODAY_FRAC=0.4))
    assert s.order_oz == 500


def test_reliant_friday_order():
    # Coconut (¼ of non-dairy). Shelf stock covers Fri 125, Sat 150, Sun 175, Mon 25:
    # projected = 600 − 475 = 125. Covers Tue 50 + Wed 75 = 125. Exposure Fri..Wed = 6 -> safety 15.
    s = E.suggest("coconut", D("2025-10-03"), 600, HISTORY, TABLE, cfg())
    assert (s.projected_at_arrival, s.forecast_oz, s.exposure_days, s.safety_oz, s.order_oz) == (125, 125, 6, 15, 15)
    # Stock runs out before delivery: projected −75, order the full need, warn
    s = E.suggest("coconut", D("2025-10-03"), 400, HISTORY, TABLE, cfg())
    assert s.order_oz == 140 and any("runs out" in w for w in s.warnings)


def test_lad_decision():
    # Thu: skipping means the next order (Mon) arrives Tue. Stock must cover
    # Thu 100 + Fri 125 + Sat 150 + Sun 175 + Mon 25 = 575, safety Thu..Mon (5 days) = 12.5.
    s = E.suggest("oat", D("2025-10-02"), 600, HISTORY, TABLE, cfg())
    assert s.decision == "no order needed" and s.projected_at_arrival == 25
    # 580 leaves 5 < 12.5 -> order; covers Fri..Tue = 525, exposure Thu..Tue = 6 -> 15;
    # projected = 580 − 100 = 480 -> order 525 + 15 − 480 = 60
    s = E.suggest("oat", D("2025-10-02"), 580, HISTORY, TABLE, cfg())
    assert (s.decision, fmt(s.covered), s.safety_oz, s.order_oz) == ("order", ["Fri", "Sat", "Sun", "Mon", "Tue"], 15, 60)


def test_closed_days():
    # Driftwood Thu order when Fri–Sun are closed: nothing to cover, no safety stock
    closed = {D("2025-10-03"), D("2025-10-04"), D("2025-10-05")}
    s = E.suggest("whole", D("2025-10-02"), 0, HISTORY, TABLE, cfg(), closed=closed)
    assert (s.forecast_oz, s.safety_oz, s.order_oz) == (0, 0, 0)


if __name__ == "__main__":
    tests = [v for k, v in dict(globals()).items() if k.startswith("test_")]
    for t in tests:
        t()
        print(f"✅ {t.__name__}")
    print(f"All {len(tests)} tests passed.")
