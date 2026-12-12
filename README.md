# Milk demand prediction and order suggestions for the Green Bean

Senior comprehensive project (Computer Science), Occidental College, by Sophie Haak.

The Green Bean is Occidental's student-run coffee shop. Its point-of-sale (POS)
system records drinks and add-on charges, not ingredients. This project:

1. converts daily POS logs into dairy, non-dairy and heavy cream ounces, using
   recipe rules developed with the shop's managers;
2. forecasts daily demand with moving averages and random forests;
3. turns the forecasts into order suggestions for each milk type and supplier,
   tested by replaying the 2025–26 year.

The data is private and not included (see "Data").

## Layout

```
src/                     all code (run from the repository root)
tests/                   rule tests for the parser and the order engine
academic_calendar.csv    term and break dates (Occidental academic calendar)
excluded_days.csv        operating days left out as likely closures
manual_overrides.csv     parser override sheet (header only; no overrides used)
weather/                 cached daily high/low temperatures (Open-Meteo)
data/, data_fall2026/, order_records/   private inputs (README placeholders only)
```

| Component | Script(s) in `src/` | Input | Output |
|---|---|---|---|
| Privacy cleaning | `clean_greenbean.py` | raw POS exports (XLSX) | copies with customer-name and account-balance rows removed |
| Parser | `parse_greenbean_logs.py` | daily POS logs (XLSX) | one row per drink with milk oz and rule flags |
| Aggregator | `aggregate_daily_totals.py` | drink rows | daily dairy, non-dairy, heavy cream oz |
| Moving averages | `make_loo_splits.py`, `evaluate_moving_average.py` | daily totals | walk-forward forecasts and errors |
| Calendar features | `calendar_features.py` | academic calendar | weekday, term, week of term, days since/until break |
| Fall 2026 test | `fall2026_test.py`, `fall2026_recent_dow3.py` | daily totals, calendar, weather | frozen predictions, scores |
| Order records | `parse_invoices.py`, `parse_lad_emails.py` | invoice PDFs, LAD emails | ordered oz per product |
| Calibration | `calibrate_from_orders.py` | ordered and estimated oz | shares, calibration factors |
| Order engine | `order_config.py`, `order_engine.py`, `suggest_orders.py` | forecasts, stock, settings | suggested order per product |
| Replay | `simulate_orders.py` | daily totals, order engine | stockouts, stock held, orders/week |
| Figures | `plot_fall2026.py`, `plot_order_tradeoff.py`, `plot_poster_sankey.py` (+ `plot_poster_fall_simple.py`), `plot_pipeline_diagram.py` | results | paper figures |

All order settings (supplier days, product shares, calibration factors,
safety-stock percentile) are in `src/order_config.py`.

## Setup

Python 3.10 or later.

```
pip install -r requirements.txt
```

## Run order

Run every command from the repository root. Outputs are written to the root
and to `results/`; both are git-ignored.

```
# 0. Remove student information from raw exports (run once, before anything else).
#    Reads every .xlsx in the current folder and writes cleaned copies to
#    cleaned_files/; the originals are not changed. Put the cleaned copies in data/.
cd <folder with raw exports> && python <repo>/src/clean_greenbean.py

# 1. 2025–26 logs -> milk per drink -> daily totals -> walk-forward splits
python src/parse_greenbean_logs.py
python src/aggregate_daily_totals.py --logs-dir data
python src/make_loo_splits.py            # add --overwrite to rebuild

# 2. Moving-average comparison
python src/evaluate_moving_average.py --windows 7 14 21 --weekday-weeks 1 2 3

# 3. Fall 2026 test
python src/parse_greenbean_logs.py --input-dir data_fall2026 --output-dir outputs_fall2026
python src/aggregate_daily_totals.py --input outputs_fall2026/greenbean_milk_usage.csv \
    --output outputs_fall2026/greenbean_daily_totals.csv --logs-dir data_fall2026
python src/calendar_features.py
python src/fall2026_test.py predict      # trains on 2025-26, freezes predictions
python src/fall2026_test.py score        # scores once; refuses to re-run
python src/fall2026_recent_dow3.py

# 4. Supplier orders, calibration, order replay
python src/parse_invoices.py
python src/parse_lad_emails.py
python src/calibrate_from_orders.py
python src/suggest_orders.py --build-safety-table
python src/simulate_orders.py

# 5. Tests
python tests/test_parser_rules.py        # 52 hand-built receipts
python tests/test_order_engine.py        # 9 order-engine tests
```

For an order suggestion on a given day:
`python src/suggest_orders.py --date 2026-04-16 --stock whole=900,nonfat=900,heavy_cream=300,oat=1200`
(see `python src/suggest_orders.py --help`).

## Data

The transaction logs belong to Occidental College Campus Dining and contain
student information before redaction, so they are not public. Supplier invoices
and order emails are private business records. The placeholder READMEs in
`data/`, `data_fall2026/` and `order_records/` describe the expected files.
Weather data is from the [Open-Meteo](https://open-meteo.com/) historical
weather API (CC BY 4.0).
