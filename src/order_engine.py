"""
Order suggestion engine (MVP, dow_3). Pure functions: no file I/O, no printing.
Settings come in as `cfg` (normally the order_config module).

For an order placed on `order_date` with `stock` counted at that moment:
  projected_at_arrival = stock − remaining_today_frac × forecast(today)
                         − Σ forecast(days strictly between today and arrival)
  need     = Σ forecast(covered days) + safety_stock(exposure_days)
  order_oz = max(0, need − max(0, projected_at_arrival))
then round up to whole packs and cap at storage.

Covered days run from arrival up to (not including) the next arrival.
exposure_days = open days from today through the last covered day, counting
today. Closed dates forecast 0. Deliveries arrive before opening. No order is
ever in transit when the next one is placed (true for every schedule in
order_config), so stock on order is not part of the formula.
"""

import math
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np
import pandas as pd

DAY = timedelta(days=1)


# ---------------------------------------------------------------- calendar

def order_schedule(supplier: str, cfg) -> dict:
    """Order weekday -> days until delivery."""
    if supplier == "LAD":
        sched = dict(cfg.LAD_ORDER_DAYS)
        if cfg.LAD_FRIDAY_ORDER_ARRIVES_MONDAY:
            sched[cfg.FRI] = 3
        return sched
    return cfg.FIXED_SCHEDULES[supplier]


def can_order(supplier: str, d: date, cfg) -> bool:
    return d.weekday() in order_schedule(supplier, cfg)


def arrival_date(supplier: str, order_date: date, cfg) -> date:
    sched = order_schedule(supplier, cfg)
    if order_date.weekday() not in sched:
        raise ValueError(f"{supplier} takes no order on {order_date:%a %Y-%m-%d}")
    return order_date + sched[order_date.weekday()] * DAY


def nth_order_date_after(supplier: str, d: date, n: int, cfg) -> date:
    """The n-th day strictly after d on which the supplier takes an order."""
    sched = order_schedule(supplier, cfg)
    while n > 0:
        d += DAY
        n -= d.weekday() in sched
    return d


@dataclass
class Coverage:
    order_date: date
    arrival: date
    next_arrival: date

    @property
    def before_arrival(self) -> list:
        """Days strictly between the order date and arrival."""
        return _days(self.order_date + DAY, self.arrival)

    @property
    def covered(self) -> list:
        return _days(self.arrival, self.next_arrival)


def _days(start: date, stop: date) -> list:
    return [start + i * DAY for i in range((stop - start).days)]


def coverage(supplier: str, order_date: date, cfg, cover_orders: int = 1) -> Coverage:
    """The delivery from an order today covers every day until the order
    placed `cover_orders` order days later arrives (1 = the next order)."""
    nxt = nth_order_date_after(supplier, order_date, cover_orders, cfg)
    return Coverage(order_date, arrival_date(supplier, order_date, cfg),
                    arrival_date(supplier, nxt, cfg))


# ---------------------------------------------------------------- forecast

@dataclass
class Forecast:
    oz: float
    n_obs: int            # same-weekday days averaged (0 = fallback or closed)
    low_confidence: bool
    note: str = ""


def forecast_category(history: pd.DataFrame, order_date: date, target: date,
                      category: str, cfg, closed=frozenset()) -> Forecast:
    """dow_3 forecast for `target`, using only days observed before `order_date`.

    history: daily totals with a `date` column of datetime.date.
    """
    ahead = (target - order_date).days
    assert 0 <= ahead <= 7, f"target {target} is {ahead} days after order date {order_date}"
    if target in closed:
        return Forecast(0.0, 0, False, "closed")
    lookback = history[(history["date"] < order_date) &
                       (history["date"] >= order_date - cfg.DOW_LOOKBACK_DAYS * DAY)]
    same = lookback[lookback["date"].map(date.weekday) == target.weekday()]
    same = same.sort_values("date").tail(cfg.DOW_WEEKS)
    assert (same["date"] < order_date).all()
    if len(same):
        low = len(same) < cfg.DOW_WEEKS
        note = f"only {len(same)} same-weekday day(s) in last {cfg.DOW_LOOKBACK_DAYS} days" if low else ""
        return Forecast(float(same[category].mean()), len(same), low, note)
    if cfg.FALLBACK_ANY_WEEKDAY and len(lookback):
        return Forecast(float(lookback[category].mean()), 0, True,
                        f"no same weekday in last {cfg.DOW_LOOKBACK_DAYS} days; "
                        f"mean of all {len(lookback)} days used")
    raise ValueError(f"no history in the {cfg.DOW_LOOKBACK_DAYS} days before {order_date}")


def calibration(cfg, category) -> float:
    """CALIBRATION_FACTOR for a category (a dict per category, or one number for all)."""
    f = cfg.CALIBRATION_FACTOR
    return float(f[category]) if isinstance(f, dict) else float(f)


def forecast_product(history, order_date, target, product, cfg, closed=frozenset()) -> Forecast:
    category, _ = cfg.PRODUCTS[product]
    f = forecast_category(history, order_date, target, category, cfg, closed)
    f.oz *= cfg.SHARES[product] * calibration(cfg, category)
    return f


# ---------------------------------------------------------------- safety stock

def safety_stock_table(residuals: pd.DataFrame, categories, percentiles, max_days: int) -> pd.DataFrame:
    """Percentiles of residual sums over k consecutive calendar days, k = 1..max_days.

    residuals: `date` (datetime.date) plus one residual column per category
    (actual − predicted). Windows containing a day with no residual are skipped.
    Values are floored at 0, then made non-decreasing in k per category
    (cumulative max), since fewer windows exist at long k.
    """
    r = residuals.set_index(pd.to_datetime(residuals["date"]))[list(categories)]
    r = r.reindex(pd.date_range(r.index.min(), r.index.max(), freq="D"))
    rows = []
    for c in categories:
        for k in range(1, max_days + 1):
            sums = r[c].rolling(k, min_periods=k).sum().dropna()
            row = {"category": c, "k_days": k, "n_windows": len(sums)}
            for p in percentiles:
                row[f"p{p}"] = max(0.0, float(np.percentile(sums, p)))
            rows.append(row)
    t = pd.DataFrame(rows)
    for p in percentiles:
        t[f"p{p}"] = t.groupby("category")[f"p{p}"].cummax()
    return t


def safety_oz(table: pd.DataFrame, product: str, k: int, percentile, cfg) -> float:
    if k == 0:
        return 0.0
    if k > table["k_days"].max():
        raise ValueError(f"exposure of {k} days exceeds the safety stock table "
                         f"(1..{table['k_days'].max()}); raise SAFETY_MAX_DAYS")
    category, _ = cfg.PRODUCTS[product]
    row = table[(table["category"] == category) & (table["k_days"] == k)]
    return float(row[f"p{percentile}"].iloc[0]) * cfg.SHARES[product] * calibration(cfg, category)


# ---------------------------------------------------------------- order math

def order_quantity(stock, forecast_today, forecasts_before_arrival, forecasts_covered,
                   safety, remaining_today_frac, pack_oz=1.0, cap_oz=None) -> dict:
    projected = stock - remaining_today_frac * forecast_today - sum(forecasts_before_arrival)
    need = sum(forecasts_covered) + safety
    order_oz = max(0.0, need - max(0.0, projected))
    units = math.ceil(order_oz / pack_oz - 1e-9)
    warnings = []
    if projected < 0:
        warnings.append(f"stock runs out before delivery (short {-projected:.0f} oz)")
    if cap_oz is not None and max(0.0, projected) + units * pack_oz > cap_oz:
        capped = max(0, math.floor((cap_oz - max(0.0, projected)) / pack_oz + 1e-9))
        warnings.append(f"storage cap binds: {units} packs wanted, {capped} fit")
        units = capped
    return {"projected_at_arrival": projected, "need_oz": need, "raw_order_oz": order_oz,
            "units": units, "order_oz": units * pack_oz, "warnings": warnings}


@dataclass
class Suggestion:
    product: str
    supplier: str
    order_date: date
    decision: str                 # "order", "no order needed"
    arrival: date = None
    covered: list = field(default_factory=list)
    exposure_days: int = 0
    projected_at_arrival: float = 0.0
    forecast_oz: float = 0.0      # Σ forecast over covered days
    safety_oz: float = 0.0
    order_oz: float = 0.0
    units: int = 0
    low_confidence: bool = False
    warnings: list = field(default_factory=list)


def _forecasts(history, order_date, days, product, cfg, closed):
    fs = [forecast_product(history, order_date, d, product, cfg, closed) for d in days]
    return [f.oz for f in fs], [f"{d:%a %m-%d}: {f.note}" for d, f in zip(days, fs) if f.low_confidence]


def suggest(product: str, order_date: date, stock: float, history, table, cfg,
            percentile=None, closed=frozenset()) -> Suggestion:
    """Suggested order for one product, placed today with `stock` counted now."""
    _, supplier = cfg.PRODUCTS[product]
    percentile = cfg.SERVICE_PERCENTILE if percentile is None else percentile
    if supplier is None or not can_order(supplier, order_date, cfg):
        raise ValueError(f"{product}: no order possible on {order_date}")
    is_open = lambda d: d not in closed
    rem = cfg.REMAINING_TODAY_FRAC
    (f_today,), low_today = _forecasts(history, order_date, [order_date], product, cfg, closed)

    if supplier == "LAD":
        # Skip today if stock lasts (with safety) until an order on the next
        # eligible day could arrive.
        nxt = nth_order_date_after(supplier, order_date, 1, cfg)
        a1 = arrival_date(supplier, nxt, cfg)
        gap = _days(order_date + DAY, a1)
        f_gap, low_gap = _forecasts(history, order_date, gap, product, cfg, closed)
        k = sum(map(is_open, [order_date] + gap))
        s = safety_oz(table, product, k, percentile, cfg)
        left = stock - rem * f_today - sum(f_gap)
        if left >= s:
            return Suggestion(product, supplier, order_date, "no order needed",
                              arrival=None, exposure_days=k, projected_at_arrival=left,
                              safety_oz=s, low_confidence=bool(low_today + low_gap),
                              warnings=low_today + low_gap)
        cov = coverage(supplier, order_date, cfg, cover_orders=cfg.LAD_COVER_DAYS)
    else:
        cov = coverage(supplier, order_date, cfg)

    f_before, low_before = _forecasts(history, order_date, cov.before_arrival, product, cfg, closed)
    f_cov, low_cov = _forecasts(history, order_date, cov.covered, product, cfg, closed)
    k = sum(map(is_open, [order_date] + cov.before_arrival + cov.covered))
    open_covered = any(map(is_open, cov.covered))
    s = safety_oz(table, product, k, percentile, cfg) if open_covered else 0.0
    q = order_quantity(stock, f_today, f_before, f_cov, s, rem,
                       cfg.PACK_OZ[product], cfg.STORAGE_CAP_OZ[product])
    low = low_today + low_before + low_cov
    return Suggestion(product, supplier, order_date,
                      "order" if q["units"] > 0 else "no order needed",
                      arrival=cov.arrival, covered=cov.covered, exposure_days=k,
                      projected_at_arrival=q["projected_at_arrival"], forecast_oz=sum(f_cov),
                      safety_oz=s, order_oz=q["order_oz"], units=q["units"],
                      low_confidence=bool(low), warnings=q["warnings"] + low)
