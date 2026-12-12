#!/usr/bin/env python3
"""
Parse Greenbean XLSX logs and generate, in the output folder:
1. greenbean_raw.csv          - every parsed line, labeled (drink / modifier / skipped)
2. greenbean_milk_usage.csv   - one row per milk drink (or group of identical
                                drinks) with oz by category
3. parser_review_cases.csv    - receipts that conflict with the milk rules, for
                                manual review (see manual_overrides.csv below)

Temperature column values:
  cold          - known cold (2+ size upgrades, or Einspanner, or Iced Tea)
  temp_inferred - hot/cold drink with no cold signal; COLD ounces are used
  hot           - drink only comes hot (Type: HOT in the milk rules)
  blended       - blended drinks
  no_milk_drink - a no-milk drink (Cold Brew, Lemonade, ...) with a non-dairy
                  splash or Einspanner cream
  mixed         - a group whose units differ (e.g. one of two drinks upgraded)
  orphan        - Einspanner on a receipt with no drink (+3 oz cream)

Review cases and overrides
--------------------------
Every drink row and review case is identified by (date, trn_id, item_pos):
item_pos is the 1-based position of the drink's line within its receipt
(the first drink's line, for a group). It stays the same when parser rules
change, unlike order_num, which renumbers every drink in the file.

Review cases still get a provisional oz value (written to the CSVs) so daily
totals are complete before review. Decisions go in manual_overrides.csv in the
output folder, with columns:
    date, trn_id, item_pos, action, dairy_oz, non_dairy_oz, heavy_cream_oz, note
action = "set" (replace the oz; adds a row if the case had no milk row, e.g.
an orphan modifier), "drop" (remove the row), or blank (undecided; the
provisional value is kept). Extra columns (drink, reasons, receipt_items, ...)
are ignored, so the file can double as the review worksheet. Overrides are
applied on every run; the parser stops if an override matches nothing.

Usage:
  python parse_greenbean_logs.py                    # data/ -> project folder
  python parse_greenbean_logs.py --input-dir data_fall2026 --output-dir outputs_fall2026
"""

import argparse
import re
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd

PROJECT_DIR = Path(__file__).resolve().parent.parent   # repo root

# ---------------------------------------------------------------------------
# Milk rules. Size lists are indexed by number of size upgrades
# (0 = Small, 1 = Medium, 2 = Large). HOT drinks have two sizes.
# ---------------------------------------------------------------------------
MILK_RULES = {
    "Latte":             {"type": "HOT/COLD", "hot": [12, 14], "cold": [5, 6, 9]},
    "Caramel Macchiato": {"type": "HOT/COLD", "hot": [12, 14], "cold": [5, 6, 9]},
    "Matcha Latte":      {"type": "HOT/COLD", "hot": [12, 14], "cold": [5, 6, 9]},
    "Mocha":             {"type": "HOT/COLD", "hot": [12, 14], "cold": [5, 6, 9]},
    "Chai Latte":        {"type": "HOT/COLD", "hot": [4, 5],   "cold": [3, 4, 6]},
    "Cappuccino":        {"type": "HOT", "hot": [8, 10]},
    "Macchiato":         {"type": "HOT", "hot": [6]},          # one size only
    "Steamer":           {"type": "HOT", "hot": [12, 16]},
    # Hot-only by default; 2+ upgrades can only be a Large iced drink
    # (decision F): 24 oz cup - 12 oz ice = 12 oz; tea latte is half milk.
    "Tea Latte":         {"type": "HOT", "hot": [6, 8], "iced_large": 6},
    "Hot Chocolate":     {"type": "HOT", "hot": [12, 16], "iced_large": 12},
    "Green Dynamite":    {"type": "BLENDED", "blended": [6, 8, 12]},
    # No base milk; Non Dairy Milk ADDS oz instead of replacing dairy
    "Smoothie":          {"type": "BLENDED", "blended": [0, 0, 0], "non_dairy_add": 3.5},
    "Hot Tea":           {"type": "HOT", "hot": [0, 0], "non_dairy_add": 0.5},
    "Iced Tea":          {"type": "COLD", "cold": [0, 0, 0], "non_dairy_add": 0.5},
}

# POS spellings that differ from the rule names
NAME_ALIASES = {"Cappucino": "Cappuccino"}

# Drinks with no base milk. They still "own" the modifiers that follow
# them, so those modifiers are NOT credited to the previous milk drink.
# On any of them, Non Dairy Milk adds a splash and Einspanner adds cream
# (decisions 3 and 7). Lemonade through Coconut Water were added on
# 2026-10-07 because they get Size Upgrades that leaked onto earlier drinks.
NO_MILK_DRINKS = {
    "Cold Brew", "Americano", "Bottle/Can Coffee", "Bottle/Can Tea",
    "Pour Over", "Blended",
    "Lemonade", "La Croix", "Soda", "Soda - SM", "Soda - MED", "Italian Soda",
    "Liquid IV", "Olipop", "Coconut Water", "Coconut Water (LARGE)",
}
SPLASH_NON_DAIRY_OZ = 0.5

# Drinks whose milk is deliberately not tracked (Sophie's decision). They own
# the modifiers after them (so nothing leaks), but count no oz at all.
UNTRACKED_DRINKS = {"Fundraiser Drink"}

EINSPANNER_CREAM_OZ = 3

# The POS sometimes lists identical drinks back to back and then all their
# modifiers together ("Latte, Latte, Size Upgrade, Size Upgrade, Non Dairy
# Milk, Non Dairy Milk"). When True (decision 1), such a run is one group and
# its modifiers are split evenly across it; uneven splits become review cases.
# This applies to no-milk drinks too ("Cold Brew, Cold Brew, Non Dairy Milk,
# Non Dairy Milk" is two splashes), since it only affects modifier attribution.
# When False, every modifier goes to the last drink above it.
GROUP_IDENTICAL_DRINKS = True

# Flags that send a drink to parser_review_cases.csv. Other flags (e.g.
# grouped_2_identical) are informational only.
# Review rules A-G (Sophie, 2026-10-07). These conflicts are resolved by rule
# and only flagged: uneven group splits and partial group modifiers (one drink
# gets the extra modifier), too many upgrades (largest size), duplicate Non
# Dairy / Einspanner (counted once), Einspanner on a hot-only drink (hot oz +
# cream), orphan Einspanner (+3 oz cream). Rule G follow-ups (2026-10-07):
# 4+ upgrades and 3+ Non Dairy on one drink are spread over the receipt's other
# drinks (see _redistribute); 3+ Einspanner = extra cream for every charge.
# Orphan Non Dairy (no drink on the receipt) counts 0 oz (Sophie, 2026-10-07;
# paper limitation). Nothing is left for manual review by default; add a flag
# here to send its cases to parser_review_cases.csv again.
REVIEW_FLAGS: set = set()

# A drink with more than this many Non Dairy charges per unit gives the extra
# charges to other drinks on the receipt (one per drink; if every drink already
# has one, the extra is counted once, rule C); with more than this
# many Size Upgrades per unit, the upgrades beyond its largest size go to other
# drinks that have room, or are discarded (e.g. a canned drink put in a larger
# cup). Einspanner charges beyond this many per unit each add cream.
NON_DAIRY_SPREAD_ABOVE = 1   # rule C, revised 2026-10-07 (was 2)
UPGRADES_SPREAD_ABOVE = 3
EXTRA_EINSPANNER_ABOVE = 2


def _upgrade_capacity(d: Dict) -> int:
    """Most Size Upgrades a drink (all its units) can use."""
    if not d["milk"]:
        return 2 * d["qty"]          # cups come in three sizes
    rule = MILK_RULES[d["name"]]
    if rule["type"] == "HOT/COLD":
        n_sizes = len(rule["cold"])
    elif "iced_large" in rule:
        n_sizes = 3                  # Small, Medium hot; Large iced
    else:
        n_sizes = len(rule.get("hot") or rule.get("cold") or rule.get("blended"))
    return (n_sizes - 1) * d["qty"]


def _norm(name: str) -> str:
    return re.sub(r"\s+", " ", name.replace("-", " ")).strip().lower()


_RULE_LOOKUP = {_norm(k): k for k in MILK_RULES}
_RULE_LOOKUP.update({_norm(k): v for k, v in NAME_ALIASES.items()})
_NO_MILK_LOOKUP = {_norm(k): k for k in NO_MILK_DRINKS | UNTRACKED_DRINKS}

TRN_LINE = re.compile(
    r"TRN (\d+/\d+)\s+([A-Z]{3})(\d{1,2})'(\d{4})(?:\s+(\d{1,2}):(\d{2})([AP]M))?")
ITEM_LINE = re.compile(r"\s*(\d+)\s+(.+?)\s+(-?\d+\.\d+)$")


def classify_modifier(name: str) -> Optional[str]:
    n = _norm(name)
    if "size upgrade" in n:
        return "size_upgrade"
    if "non dairy" in n:
        return "non_dairy"
    if "einspanner" in n:
        return "einspanner"
    return None


def _parse_trn_line(cell: str):
    """Return (trn_id, 'YYYY-MM-DD', 'HH:MM' or None) for a TRN header line."""
    m = TRN_LINE.search(cell)
    if not m:
        return None, None, None
    trn_id, mon, day, year, hh, mm, ampm = m.groups()
    date = datetime.strptime(f"{mon} {day} {year}", "%b %d %Y").strftime("%Y-%m-%d")
    time = None
    if hh:
        time = datetime.strptime(f"{hh}:{mm}{ampm}", "%I:%M%p").strftime("%H:%M")
    return trn_id, date, time


class GreenbeanParser:
    def __init__(self, xlsx_path: Optional[str] = None, date: Optional[str] = None):
        self.xlsx_path = Path(xlsx_path) if xlsx_path else None
        self.date = date
        self.raw_items: List[Dict] = []
        self.drinks: List[Dict] = []
        self.review: List[Dict] = []
        self.audit = Counter()
        self.skipped_names = Counter()

    # ------------------------------------------------------------------ XLSX
    def parse(self):
        df = pd.read_excel(str(self.xlsx_path), sheet_name=0, header=None)
        cells = [str(v).strip() if pd.notna(v) else "" for v in df.iloc[:, 0]]

        # The whole file gets the date of its first transaction
        if self.date is None:
            for cell in cells:
                if cell.startswith("TRN "):
                    _, self.date, _ = _parse_trn_line(cell)
                    if self.date:
                        break
        if self.date is None:
            return

        current = None
        i = 0
        while i < len(cells):
            cell = cells[i]
            if cell.startswith("TRN "):
                if current:
                    self._finish_transaction(current)
                trn_id, _, time = _parse_trn_line(cell)
                current = {"trn_id": trn_id, "time": time, "items": [], "saw_dine_in": False}
            elif current and "Dine In" in cell:
                current["saw_dine_in"] = True
                i += 1
                while i < len(cells):
                    c = cells[i]
                    if not c or "Subtotal" in c or "Payment" in c:
                        break
                    m = ITEM_LINE.match(c)
                    if m:
                        qty, name, price = m.groups()
                        if "meal plan" not in name.lower():
                            current["items"].append(
                                {"qty": int(qty), "name": name.strip(), "price": float(price)})
                    i += 1
                i -= 1
            elif "No Sale" in cell or "Power Cycle" in cell:
                current = None
            i += 1
        if current:
            self._finish_transaction(current)
        self._assign_order_numbers()

    def _finish_transaction(self, trn: Dict):
        if not trn["saw_dine_in"]:
            self.audit["trn_without_dine_in_line"] += 1
        elif not trn["items"]:
            self.audit["trn_with_no_items"] += 1
        self.process_transaction(trn["trn_id"], trn["items"], trn.get("time"))

    # ------------------------------------------------------ core logic
    def process_transaction(self, trn_id: str, items: List[Dict], time: Optional[str] = None):
        """items: ordered list of {"qty", "name", "price"} for one receipt."""
        receipt = " | ".join(f"{it.get('qty', 1)} {it['name']}" for it in items)
        ctx = {"date": self.date, "time": time, "trn_id": trn_id, "receipt": receipt}
        current = None  # the most recent drink (milk or no-milk) above
        drinks = []     # every drink on the receipt, finalized at the end
        # Modifiers rung before any drink (e.g. "Size Upgrade | Latte"). They
        # attach to the first drink below them (decision 8).
        pending = []

        for pos, item in enumerate(items, start=1):
            name, qty, price = item["name"], item.get("qty", 1), item.get("price")
            n = _norm(name)
            base = {"date": self.date, "time": time, "trn_id": trn_id, "item_pos": pos,
                    "qty": qty, "price": price}

            if price is not None and price < 0:
                self.audit["negative_price_lines"] += 1
                self.raw_items.append({**base, "item": f"[NEGATIVE] {name}", "drink_ref": None})
                continue

            if n in _RULE_LOOKUP or n in _NO_MILK_LOOKUP:
                identical_run = (current is not None and current["pos_name"] == name
                                 and current["n_mods"] == 0)
                if identical_run and GROUP_IDENTICAL_DRINKS:
                    current["qty"] += qty
                    current["grouped"] = True
                    self.raw_items.append({**base, "item": name, "drink_ref": current["ref"]})
                    continue
                if current is not None:
                    drinks.append(current)
                is_milk = n in _RULE_LOOKUP
                current = {
                    **ctx, "milk": is_milk,
                    "name": _RULE_LOOKUP[n] if is_milk else _NO_MILK_LOOKUP[n],
                    "pos_name": name, "item_pos": pos, "qty": qty,
                    "size_upgrades": 0, "non_dairy": 0, "einspanner": 0,
                    "n_mods": 0, "grouped": False, "ref": len(self.raw_items),
                    "extra_flags": ["identical_drinks_share_modifiers"] if identical_run else [],
                }
                label = name if is_milk else f"[NO-MILK] {name}"
                self.raw_items.append({**base, "item": label, "drink_ref": current["ref"]})
                if pending:
                    # Not counted in n_mods, so an identical drink right after
                    # still groups ("Size Upgrade, Size Upgrade, Latte, Latte").
                    for mod_key, mod_qty, raw_idx in pending:
                        current[mod_key] += mod_qty
                        self.raw_items[raw_idx]["drink_ref"] = current["ref"]
                    current["extra_flags"].append("leading_modifier")
                    self.audit["leading_modifiers_attached"] += len(pending)
                    pending = []
                continue

            mod = classify_modifier(name)
            if mod:
                key = {"size_upgrade": "size_upgrades", "non_dairy": "non_dairy",
                       "einspanner": "einspanner"}[mod]
                if current is None:
                    pending.append((key, qty, len(self.raw_items)))
                    self.raw_items.append({**base, "item": f"[LEADING] → {name}",
                                           "drink_ref": None, "_pos": pos, "_mod": mod})
                    continue
                current[key] += qty
                current["n_mods"] += 1
                self.raw_items.append({**base, "item": f"  → {name}", "drink_ref": current["ref"]})
                continue

            # Anything else (food, syrups, shots, discounts): no milk, and does
            # not change which drink later modifiers attach to.
            self.skipped_names[name] += 1
            self.raw_items.append({**base, "item": f"[SKIPPED] {name}", "drink_ref": None})

        if current is not None:
            drinks.append(current)
        self._redistribute(drinks)
        for d in drinks:
            self._finalize_drink(d)

        # Modifiers on a receipt with no drink at all (decision 9, rule E).
        # Size Upgrade: no milk effect, audit only. Einspanner: +3 oz cream.
        # Non Dairy: 0 oz, flagged in the review CSV only if "orphan_non_dairy"
        # is in REVIEW_FLAGS. 4+ orphan lines on a receipt: informational flag.
        n_milk_orphans = sum(1 for _, _, i in pending if self.raw_items[i]["_mod"] != "size_upgrade")
        for _, mod_qty, raw_idx in pending:
            row = self.raw_items[raw_idx]
            row["item"] = row["item"].replace("[LEADING]", "[ORPHAN]")
            mod = row["_mod"]
            self.audit[f"orphan_{mod}"] += 1
            if mod == "size_upgrade":
                continue
            label = f"(orphan) {row['item'].split('→ ', 1)[1]}"
            flags = ["orphan_non_dairy"] if mod == "non_dairy" else ["orphan_einspanner"]
            if n_milk_orphans >= 4:
                flags.append("many_orphan_modifiers")   # informational
            if mod == "einspanner":
                orphan = {**ctx, "item_pos": row["_pos"], "name": label, "size_upgrades": 0,
                          "non_dairy": 0, "einspanner": mod_qty, "ref": raw_idx}
                row["drink_ref"] = raw_idx
                self._add_drink_row(orphan, mod_qty, size=None, temperature="orphan",
                                    dairy=0.0, non_dairy=0.0,
                                    cream=EINSPANNER_CREAM_OZ * mod_qty, flags=flags)
            elif any(f in REVIEW_FLAGS for f in flags):
                self._add_review(ctx, row["_pos"], label, flags, 0, 0, 0)

    def _redistribute(self, drinks: List[Dict]):
        """Spread excess modifiers over the receipt's other drinks (rule G)."""
        for d in drinks:
            # Nearest drinks on the receipt first; for Non Dairy, milk drinks first
            others = sorted((o for o in drinks if o is not d),
                            key=lambda o: abs(o["item_pos"] - d["item_pos"]))

            if d["size_upgrades"] > UPGRADES_SPREAD_ABOVE * d["qty"]:
                excess = d["size_upgrades"] - _upgrade_capacity(d)
                d["size_upgrades"] -= excess
                for o in others:
                    take = min(excess, max(_upgrade_capacity(o) - o["size_upgrades"], 0))
                    if take:
                        o["size_upgrades"] += take
                        o["extra_flags"].append("received_excess_upgrades")
                        excess -= take
                d["extra_flags"].append("excess_upgrades_spread")
                if excess:
                    d["extra_flags"].append("excess_upgrades_discarded")
                    self.audit["excess_upgrades_discarded"] += excess

            if d["non_dairy"] > NON_DAIRY_SPREAD_ABOVE * d["qty"]:
                excess = d["non_dairy"] - d["qty"]
                d["non_dairy"] = d["qty"]
                for o in sorted(others, key=lambda o: not o["milk"]):
                    take = min(excess, max(o["qty"] - o["non_dairy"], 0))
                    if take:
                        o["non_dairy"] += take
                        o["extra_flags"].append("received_excess_non_dairy")
                        excess -= take
                d["extra_flags"].append("excess_non_dairy_spread")
                if excess:
                    # More charges than drinks: counted once per drink (rule C)
                    self.audit["excess_non_dairy_dropped"] += excess

            if d["einspanner"] > EXTRA_EINSPANNER_ABOVE * d["qty"]:
                # Customer asked for extra Einspanner: cream for every charge
                d["extra_einspanner"] = d["einspanner"] - d["qty"]
                d["extra_flags"].append("extra_einspanner")

    def _add_review(self, d: Dict, item_pos: int, drink: str, flags: List[str],
                    dairy: float, non_dairy: float, cream: float, ref=None):
        self.review.append({
            "date": d["date"], "time": d["time"], "trn_id": d["trn_id"],
            "item_pos": item_pos, "order_num": None, "drink": drink,
            "reasons": ";".join(f for f in flags if f in REVIEW_FLAGS),
            "receipt_items": d["receipt"],
            "assigned_dairy_oz": dairy, "assigned_non_dairy_oz": non_dairy,
            "assigned_heavy_cream_oz": cream, "_ref": ref,
        })

    def _finalize_drink(self, d: Dict):
        if d["milk"]:
            self._finalize_milk_drink(d)
        else:
            self._finalize_no_milk_drink(d)

    def _finalize_no_milk_drink(self, d: Dict):
        qty, nd, ein = max(d["qty"], 1), d["non_dairy"], d["einspanner"]
        if d["size_upgrades"]:
            # Size upgrades on coffee/tea are normal and have no milk effect
            self.audit["size_upgrade_on_no_milk_drink"] += d["size_upgrades"]
        if d["name"] in UNTRACKED_DRINKS:
            if nd or ein:
                self.audit["modifiers_on_untracked_drink"] += nd + ein
            return
        flags = list(d["extra_flags"])
        if d["grouped"]:
            flags.append(f"grouped_{qty}_identical")
        if nd > qty:
            flags.append("duplicate_non_dairy")
        if ein > qty and not d.get("extra_einspanner"):
            flags.append("duplicate_einspanner")
        non_dairy_oz = SPLASH_NON_DAIRY_OZ * min(nd, qty)
        cream_oz = EINSPANNER_CREAM_OZ * (min(ein, qty) + d.get("extra_einspanner", 0))
        if non_dairy_oz or cream_oz:
            self._add_drink_row(d, qty, size=None, temperature="no_milk_drink",
                                dairy=0.0, non_dairy=non_dairy_oz, cream=cream_oz, flags=flags)

    def _finalize_milk_drink(self, d: Dict):
        rule = MILK_RULES[d["name"]]
        qty = max(d["qty"], 1)
        flags = list(d["extra_flags"])
        if d["grouped"]:
            flags.append(f"grouped_{qty}_identical")

        # Split modifiers across the qty units as evenly as possible. When they
        # don't divide evenly the split is provisional and the row is reviewed.
        ups_base, ups_rem = divmod(d["size_upgrades"], qty)
        unit_ups = [ups_base + (1 if u < ups_rem else 0) for u in range(qty)]
        if ups_rem:
            flags.append("upgrades_split_unevenly")
        nd_units, ein_units = d["non_dairy"], d["einspanner"]
        if nd_units > qty:
            flags.append("duplicate_non_dairy")
            nd_units = qty
        if ein_units > qty:
            if not d.get("extra_einspanner"):
                flags.append("duplicate_einspanner")
            ein_units = qty
        if qty > 1 and (0 < nd_units < qty or 0 < ein_units < qty):
            flags.append("modifiers_on_part_of_group")

        t = rule["type"]
        dairy = non_dairy = cream = 0.0
        unit_sizes, unit_temps = [], []
        for u in range(qty):
            ups, has_nd, has_ein = unit_ups[u], u < nd_units, u < ein_units
            if t == "HOT/COLD":
                sizes = rule["cold"]
                temp = "cold" if (ups >= 2 or has_ein) else "temp_inferred"
            elif t == "HOT" and ups >= 2 and "iced_large" in rule:
                # Beyond the hot sizes: a Large iced drink (decision F)
                sizes, temp = [rule["iced_large"]], "cold"
                ups = 0
                flags.append("iced_large_hot_only_drink")
                if unit_ups[u] > 2:
                    flags.append("too_many_upgrades")
            elif t == "HOT":
                sizes, temp = rule["hot"], "hot"
                if has_ein:
                    flags.append("einspanner_on_hot_only_drink")
            elif t == "COLD":
                sizes, temp = rule["cold"], "cold"
            else:
                sizes, temp = rule["blended"], "blended"

            idx = ups
            if idx >= len(sizes):
                flags.append("too_many_upgrades")
                idx = len(sizes) - 1   # use the largest size the drink has
            base_oz = sizes[idx]

            # A Non Dairy Milk charge swaps dairy for non-dairy, or adds
            # non-dairy for Smoothie / plain tea.
            if "non_dairy_add" in rule:
                dairy += base_oz
                non_dairy += rule["non_dairy_add"] if has_nd else 0
            elif has_nd:
                non_dairy += base_oz
            else:
                dairy += base_oz
            cream += EINSPANNER_CREAM_OZ if has_ein else 0
            unit_sizes.append(unit_ups[u] if temp == "cold" and t == "HOT" else idx)
            unit_temps.append(temp)

        cream += EINSPANNER_CREAM_OZ * d.get("extra_einspanner", 0)
        size = unit_sizes[0] if len(set(unit_sizes)) == 1 else None
        temperature = unit_temps[0] if len(set(unit_temps)) == 1 else "mixed"
        self._add_drink_row(d, qty, size, temperature, dairy, non_dairy, cream,
                            list(dict.fromkeys(flags)))

    def _add_drink_row(self, d, qty, size, temperature, dairy, non_dairy, cream, flags):
        self.drinks.append({
            "date": d["date"], "time": d["time"], "order_num": None,
            "trn_id": d["trn_id"], "item_pos": d["item_pos"],
            "drink_name": d["name"], "qty": qty, "size": size,
            "size_upgrades": d["size_upgrades"], "temperature": temperature,
            "non_dairy_charges": d["non_dairy"], "einspanner_charges": d["einspanner"],
            "dairy_oz": dairy, "non_dairy_oz": non_dairy,
            "heavy_cream_oz": cream, "flags": ";".join(flags),
            "_ref": d["ref"],
        })
        if any(f in REVIEW_FLAGS for f in flags):
            self._add_review(d, d["item_pos"], d["name"], flags, dairy, non_dairy, cream,
                             ref=d["ref"])

    def _assign_order_numbers(self):
        ref_to_order = {}
        for n, drink in enumerate(self.drinks, start=1):
            drink["order_num"] = n
            ref_to_order[drink["_ref"]] = n
        for row in self.raw_items:
            row["order_num"] = ref_to_order.get(row["drink_ref"])
        for row in self.review:
            row["order_num"] = ref_to_order.get(row["_ref"])

    def to_raw_csv_rows(self) -> List[Dict]:
        return [{k: v for k, v in r.items() if k not in ("drink_ref", "_pos", "_mod")}
                for r in self.raw_items]

    def to_milk_csv_rows(self) -> List[Dict]:
        return [{k: v for k, v in d.items() if k != "_ref"} for d in self.drinks]

    def to_review_csv_rows(self) -> List[Dict]:
        return [{k: v for k, v in r.items() if k != "_ref"} for r in self.review]


GreenbeamParser = GreenbeanParser  # old (misspelled) name still works

KEY = ["date", "trn_id", "item_pos"]
OZ = ["dairy_oz", "non_dairy_oz", "heavy_cream_oz"]


def _keys(df: pd.DataFrame) -> pd.Series:
    return df["date"].astype(str) + "|" + df["trn_id"].astype(str) + "|" + \
        df["item_pos"].astype(int).astype(str)


def apply_overrides(milk_df: pd.DataFrame, review_df: pd.DataFrame,
                    overrides_path: Path) -> pd.DataFrame:
    """Apply manual_overrides.csv to the milk rows. Stops on unmatched keys."""
    milk_df["override"] = ""
    if not overrides_path.exists():
        print(f"ℹ️  No overrides file at {overrides_path}; none applied.")
        return milk_df
    ov = pd.read_csv(overrides_path, dtype={"date": str, "trn_id": str, "action": str,
                                            "note": str})
    if ov.empty:
        print(f"ℹ️  {overrides_path} has no rows; none applied.")
        return milk_df
    ov["action"] = ov["action"].fillna("").str.strip().str.lower()
    ov["note"] = ov["note"].fillna("") if "note" in ov else ""
    n_pending = int((ov["action"] == "").sum())
    if n_pending:
        print(f"⏳ {n_pending} row(s) in {overrides_path} have no action yet "
              f"(undecided); their provisional values are kept.")
    ov = ov[ov["action"] != ""]
    if ov.empty:
        return milk_df
    bad = ov[~ov["action"].isin(["set", "drop"])]
    if len(bad):
        sys.exit(f"❌ {overrides_path}: action must be 'set' or 'drop':\n{bad.to_string()}")
    ov["_key"] = _keys(ov)
    dupes = ov[ov["_key"].duplicated(keep=False)]
    if len(dupes):
        sys.exit(f"❌ {overrides_path}: more than one override for the same drink:\n"
                 f"{dupes.to_string()}")

    milk_df["_key"] = _keys(milk_df)
    cases = review_df.assign(_key=_keys(review_df)).drop_duplicates("_key").set_index("_key") \
        if len(review_df) else pd.DataFrame()
    unmatched, new_rows, n_set, n_drop = [], [], 0, 0
    drop_keys = set()
    for _, o in ov.iterrows():
        k, hit = o["_key"], milk_df["_key"] == o["_key"]
        if hit.any():
            if o["action"] == "drop":
                drop_keys.add(k)
                n_drop += 1
            else:
                for c in OZ:
                    milk_df.loc[hit, c] = float(o[c])
                milk_df.loc[hit, "override"] = f"set: {o['note']}".strip()
                n_set += 1
        elif k in cases.index:
            if o["action"] == "set":
                case = cases.loc[k]
                new_rows.append({"date": case["date"], "time": case["time"],
                                 "trn_id": case["trn_id"], "item_pos": case["item_pos"],
                                 "drink_name": case["drink"], "qty": 1,
                                 "temperature": "override", "flags": case["reasons"],
                                 **{c: float(o[c]) for c in OZ},
                                 "override": f"set: {o['note']}".strip()})
                n_set += 1
            else:
                n_drop += 1   # case had no milk row; nothing to remove
        else:
            unmatched.append(k)
    if unmatched:
        sys.exit(f"❌ {len(unmatched)} override(s) in {overrides_path} match no drink or "
                 f"review case (date|trn_id|item_pos):\n   {unmatched}\n"
                 f"   Fix or remove them, then re-run.")
    milk_df = milk_df[~milk_df["_key"].isin(drop_keys)].drop(columns="_key")
    if new_rows:
        milk_df = pd.concat([milk_df, pd.DataFrame(new_rows)], ignore_index=True)
        milk_df = milk_df.sort_values(["date", "time", "trn_id", "item_pos"],
                                      kind="stable").reset_index(drop=True)
    print(f"✅ Applied {len(ov)} override(s) from {overrides_path}: "
          f"{n_set} set, {n_drop} drop, {len(new_rows)} added rows")
    return milk_df


def print_audit(milk_df: pd.DataFrame, review_df: pd.DataFrame,
                audit: Counter, skipped: Counter):
    print("\n🔎 AUDIT")
    print("\nTemperature by drink (rows):")
    print(pd.crosstab(milk_df["drink_name"], milk_df["temperature"]).to_string())
    flags = milk_df["flags"].fillna("").str.split(";").explode()
    flags = flags[flags != ""]
    if len(flags):
        print("\nFlags on milk rows:")
        print(flags.value_counts().to_string())
    if audit:
        print("\nOther counts:")
        for k, v in sorted(audit.items()):
            print(f"   {k}: {v}")
    print(f"\nReview cases: {len(review_df)}")
    if len(review_df):
        print(review_df["reasons"].str.split(";").explode().value_counts().to_string())
    print("\nSkipped item names (no milk tracked) — check none are milk drinks:")
    for name, c in skipped.most_common(60):
        print(f"   {c:6d}  {name}")
    if len(skipped) > 60:
        print(f"   ... and {len(skipped) - 60} more names (all in greenbean_raw.csv)")


def process_all_logs(input_dir: Path, output_dir: Path, overrides_path: Path):
    if not input_dir.exists():
        sys.exit(f"❌ Input folder not found: {input_dir}")
    xlsx_files = sorted(f for f in input_dir.glob("*.xlsx") if not f.name.startswith("~$"))
    if not xlsx_files:
        sys.exit(f"⚠️  No XLSX files found in {input_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)
    print(f"📊 Found {len(xlsx_files)} XLSX files in {input_dir}")
    print(f"   Will overwrite in {output_dir}: greenbean_raw.csv, "
          f"greenbean_milk_usage.csv, parser_review_cases.csv\n")

    all_raw, all_milk, all_review = [], [], []
    audit, skipped = Counter(), Counter()
    for f in xlsx_files:
        p = GreenbeanParser(str(f))
        p.parse()
        if not p.date:
            print(f"   ⚠️  {f.name}: could not extract date, skipping")
            continue
        if re.match(r"\d{4}-\d{2}-\d{2}", f.name) and not f.name.startswith(p.date):
            print(f"   ⚠️  {f.name}: first transaction is dated {p.date}")
        all_raw.extend(p.to_raw_csv_rows())
        all_milk.extend(p.to_milk_csv_rows())
        all_review.extend(p.to_review_csv_rows())
        audit.update(p.audit)
        skipped.update(p.skipped_names)
        print(f"📄 {f.name}: {len(p.drinks)} milk rows, {len(p.review)} review cases")

    raw_df = pd.DataFrame(all_raw)
    milk_df = pd.DataFrame(all_milk)
    review_df = pd.DataFrame(all_review)
    milk_df = apply_overrides(milk_df, review_df, overrides_path)

    raw_df.to_csv(output_dir / "greenbean_raw.csv", index=False)
    milk_df.to_csv(output_dir / "greenbean_milk_usage.csv", index=False)
    review_df.to_csv(output_dir / "parser_review_cases.csv", index=False)
    for name in ("greenbean_raw.csv", "greenbean_milk_usage.csv", "parser_review_cases.csv"):
        print(f"✅ Wrote {output_dir / name}")
    print_audit(milk_df, review_df, audit, skipped)


def main():
    ap = argparse.ArgumentParser(description="Parse Greenbean XLSX logs into milk usage CSVs.")
    ap.add_argument("--input-dir", type=Path, default=PROJECT_DIR / "data",
                    help="folder of YYYY-MM-DD.xlsx logs (default: data/)")
    ap.add_argument("--output-dir", type=Path, default=PROJECT_DIR,
                    help="folder for the output CSVs (default: project folder)")
    ap.add_argument("--overrides", type=Path, default=None,
                    help="manual overrides CSV (default: <output-dir>/manual_overrides.csv)")
    args = ap.parse_args()
    input_dir, output_dir = args.input_dir.resolve(), args.output_dir.resolve()

    # Keep fall 2026 (or any other input) from overwriting the 2025–26 outputs
    if input_dir != (PROJECT_DIR / "data").resolve() and output_dir == PROJECT_DIR.resolve():
        sys.exit(f"❌ Input is {input_dir}, but output is the project folder, which holds "
                 f"the 2025–26 outputs.\n   Pass --output-dir (e.g. outputs_fall2026).")
    overrides = args.overrides or output_dir / "manual_overrides.csv"
    process_all_logs(input_dir, output_dir, overrides)


if __name__ == "__main__":
    main()
