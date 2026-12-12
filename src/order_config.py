"""
Order suggestion settings. Every value the purchasing manager still has to
confirm is marked TODO and listed in PLACEHOLDERS, so the CLI can warn that it
is in use. Filling one in means editing this file only (and removing its name
from PLACEHOLDERS).

Weekdays use Python numbering: Mon=0, Tue=1, Wed=2, Thu=3, Fri=4, Sat=5, Sun=6.
All quantities are in fluid ounces.
"""

MON, TUE, WED, THU, FRI, SAT, SUN = range(7)

# Forecast categories (columns of greenbean_daily_totals.csv)
CATEGORIES = ["dairy_oz", "non_dairy_oz", "heavy_cream_oz"]

# product -> (category, supplier). Greenbean has no almond milk.
PRODUCTS = {
    "whole":       ("dairy_oz", "Driftwood"),
    "nonfat":      ("dairy_oz", "Driftwood"),
    "heavy_cream": ("heavy_cream_oz", "Driftwood"),
    "oat":         ("non_dairy_oz", "LAD"),
    "coconut":     ("non_dairy_oz", "Reliant"),
    "soy":         ("non_dairy_oz", "Reliant"),
}

# Share of its category's oz that each product gets. Shares in a category
# must sum to 1. From 2025-26 ordered oz (Sophie, 2026-11-22): Driftwood and
# Reliant invoices + LAD emails (order_records_parsed/); gallon 128 oz, case
# of 32 oz cartons x 12 (Califia confirmed; Reliant assumed). Fall and spring
# agree within ~2 points. Was 0.5/0.5 and 0.8/0.1/0.1 (placeholders).
SHARES = {
    "whole": 0.868, "nonfat": 0.132,
    "heavy_cream": 1.0,
    "oat": 0.779, "coconut": 0.057, "soy": 0.164,
}

# Fixed-schedule suppliers: order weekday -> days until delivery.
# Deliveries are assumed to arrive before opening (TODO: confirm).
FIXED_SCHEDULES = {
    "Driftwood": {SUN: 1, MON: 1, WED: 1, THU: 1},
    "Reliant":   {TUE: 2, FRI: 4},
}

# LAD: flexible ordering, Mon-Thu before 4pm, next-day delivery.
LAD_ORDER_DAYS = {MON: 1, TUE: 1, WED: 1, THU: 1}
LAD_FRIDAY_ORDER_ARRIVES_MONDAY = False   # TODO: confirm with LAD
LAD_COVER_DAYS = 2   # an order covers until the arrival of an order placed
                     # this many eligible order days later

# Pack size in oz: suggestions are rounded up to whole packs.
# TODO: real pack sizes. 1 oz = no rounding.
PACK_OZ = {p: 1.0 for p in PRODUCTS}

# Storage cap in oz (None = no cap). TODO: storage limits.
STORAGE_CAP_OZ = {p: None for p in PRODUCTS}

# Shelf life in days. TODO: not used yet.
SHELF_LIFE_DAYS = {p: None for p in PRODUCTS}

# Multiplies every forecast and safety stock (estimated oz -> real oz), per
# category. Pooled 2025-26 delivered / estimated oz after each term's first
# open week (calibrate_from_orders.py; Sophie, 2026-11-22). Fall / spring:
# dairy 1.08 / 1.06, non-dairy 1.36 / 1.37, cream 1.09 / 0.98. A single
# number also works (applies to every category).
CALIBRATION_FACTOR = {"dairy_oz": 1.07, "non_dairy_oz": 1.36, "heavy_cream_oz": 1.04}

# Percentile of k-day residual sums used as safety stock.
SERVICE_PERCENTILE = 90

# Share of today's demand still to come when stock is counted.
# TODO: depends on what time of day orders are placed. 1.0 = counted before opening.
REMAINING_TODAY_FRAC = 1.0

# dow_3 forecast: mean of the last DOW_WEEKS same-weekday days seen before the
# order date, looking back at most DOW_LOOKBACK_DAYS. Fewer than DOW_WEEKS
# observations -> low-confidence flag. No same-weekday day at all -> mean of
# every day in the lookback (also low confidence), if this is True.
DOW_WEEKS = 3
DOW_LOOKBACK_DAYS = 35
FALLBACK_ANY_WEEKDAY = True

# Safety stock table covers exposures of 1..SAFETY_MAX_DAYS days; made
# non-decreasing in exposure days per category.
SAFETY_MAX_DAYS = 7

# Dates the shop is closed (forecast 0): the 2026-27 break and closure rows of
# academic_calendar.csv with greenbean_open = no (edit the CSV, not this line).
# In 2025-26 Greenbean was also closed on the weekend days next to breaks, the
# first week of each term and the last days of term; those are not included.
from calendar_features import closed_dates as _closed, load_calendar as _load_cal
CLOSED_DATES = sorted(d.isoformat() for d in _closed(_load_cal(), "2026-27"))

PLACEHOLDERS = [
    "PACK_OZ", "STORAGE_CAP_OZ",
    "REMAINING_TODAY_FRAC", "LAD_FRIDAY_ORDER_ARRIVES_MONDAY",
    "delivery arrival time (assumed before opening)",
]
