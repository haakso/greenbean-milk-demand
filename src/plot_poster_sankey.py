#!/usr/bin/env python3
"""
Poster Sankeys: how milk drinks pass through the parser's rules to milk
ounces, in several levels of detail.

Flow width = estimated milk oz per operating day (2025-26 mean over the 176
days in greenbean_daily_totals.csv, before calibration); the Milk nodes equal
mean daily dairy and non-dairy oz. Heavy cream (Einspanner) is left out, like
every poster chart. Drink labels also give drinks per day (only drinks that
carry milk; no-milk drinks without a splash are 0 oz and do not appear).
Ribbons under 1 oz/day are not drawn (still counted in node sizes).

Versions (results/poster/sankey_<name>.{png,pdf,svg} + _sankeymatic.txt):
  v1_simple        drink -> recipe rule -> milk
  v2_size          drink -> size upgrades -> temperature rule -> milk
  v3_recipe        drink -> temperature rule -> cup size -> Non Dairy rule -> milk
  v4_full          drink -> modifier attribution -> temperature rule -> cup size
                   -> Non Dairy rule -> milk
  v5_full_colored  v4 with every ribbon colored by the milk it ends as
  v4_full_poster   v4 drawn at 22.5 x 9.52 in, 16 pt minimum, short labels
Ribbons are grey until the Non Dairy rule (v3-v4) or the last segment (v1-v2),
then colored by milk; v5 colors every segment.
Also writes sankey_flows.csv (every path, all columns). Overwrites.
"""

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.patches import PathPatch, Rectangle
from matplotlib.path import Path as MPath

from plot_poster_fall_simple import TEXT, use_aptos

PROJECT_DIR = Path(__file__).resolve().parent.parent   # repo root
OUT = PROJECT_DIR / "results" / "poster"
MILK = {"dairy_oz": ("Dairy", "#4472C4"), "non_dairy_oz": ("Non-dairy", "#ED7D31")}
NODE_GREY, RIBBON_GREY = "#7F7F7F", "#BFBFBF"
MIN_DRAWN_OZ = 1.0
HOT_OR_ICED = ["Latte", "Matcha Latte", "Chai Latte", "Caramel Macchiato", "Mocha"]
HOT_ONLY = ["Hot Chocolate", "Tea Latte", "Cappuccino"]
OTHER = "Other (tea, smoothies, …)"
BASE_ZERO = {"Smoothie", "Hot Tea", "Iced Tea"}   # Non Dairy is added, not swapped

RULE = {"cold": "Iced\n(2 size upgrades or Einspanner)", "temp_inferred": "Hot or iced unknown\n(0–1 upgrades): iced recipe",
        "hot": "Hot-only drink:\nhot recipe", "blended": "Blended / other"}
TEMP = {"cold": "Iced (known):\n2+ upgrades or Einspanner", "temp_inferred": "Hot or iced unknown:\niced recipe used",
        "hot": "Hot-only drink", "blended": "Blended", "other": "Other\n(splash on no-milk drink, mixed group)"}
UPGRADES = {0: "No size upgrade", 1: "1 size upgrade", 2: "2 size upgrades", 3: "3+ upgrades\n(capped at largest size)"}
CUP = ["Iced · Large\n(e.g. Latte 9 oz)", "Iced · Medium\n(Latte 6 oz)", "Iced · Small\n(Latte 5 oz)",
       "Hot · Large\n(Latte 14 oz)", "Hot · Small\n(Latte 12 oz)", "Blended\n(Green Dynamite 6–12 oz)", "Other"]
NONDAIRY = ["No Non Dairy charge:\ndairy recipe", "Non Dairy Milk:\nreplaces dairy oz",
            "Non Dairy Milk: added\n(smoothie +3.5, tea/coffee +0.5 oz)"]
ATTRIB = ["Modifiers follow\nthe drink", "Modifiers rung\nbefore the drink", "Identical drinks grouped,\nmodifiers split",
          "Special-case rule\n(review rules A–G)"]
SPECIAL = ("too_many", "upgrades_split", "modifiers_on_part", "excess_", "received_", "duplicate_einspanner",
           "extra_einspanner", "einspanner_on_hot_only", "iced_large_hot_only")

# Short labels for the poster-size v4 (22.5 x 9.52 in, 16 pt minimum); tiny
# blended/other nodes merged so their labels fit.
SHORT = {OTHER: "Other",
         ATTRIB[0]: "Follows drink", ATTRIB[1]: "Rung before drink", ATTRIB[2]: "Grouped drinks",
         ATTRIB[3]: "Special-case rules",
         TEMP["cold"]: "Iced: 2+ upgrades\nor Einspanner", TEMP["temp_inferred"]: "Unknown →\niced recipe",
         TEMP["hot"]: "Hot-only", TEMP["blended"]: "Blended / other", TEMP["other"]: "Blended / other",
         CUP[0]: "Iced L (e.g. Latte 9 oz)", CUP[1]: "Iced M (6 oz)", CUP[2]: "Iced S (5 oz)", CUP[3]: "Hot L (14 oz)",
         CUP[4]: "Hot S (12 oz)", CUP[5]: "Blended / other", CUP[6]: "Blended / other",
         NONDAIRY[0]: "No Non-Dairy Charge → Dairy", NONDAIRY[1]: "Non Dairy: replaces", NONDAIRY[2]: "Non Dairy: added"}

VERSIONS = {  # name: (columns, titles, figsize, color every segment, font size[, short labels])
    "v1_simple": (["drink", "rule", "milk"], ["Drink", "Recipe rule", "Milk"], (13, 7), False, 10),
    "v2_size": (["drink", "upgrades", "temp", "milk"], ["Drink", "Size upgrades", "Temperature rule", "Milk"],
                (17, 8), False, 10),
    "v3_recipe": (["drink", "temp", "cup", "nondairy", "milk"],
                  ["Drink", "Temperature rule", "Cup size (recipe oz)", "Non Dairy rule", "Milk"], (22, 10), False, 12),
    "v4_full": (["drink", "attrib", "temp", "cup", "nondairy", "milk"],
                ["Drink", "Modifier attribution", "Temperature rule", "Cup size (recipe oz)", "Non Dairy rule",
                 "Milk"], (26, 11), False, 12),
    "v5_full_colored": (["drink", "attrib", "temp", "cup", "nondairy", "milk"],
                        ["Drink", "Modifier attribution", "Temperature rule", "Cup size (recipe oz)",
                         "Non Dairy rule", "Milk"], (26, 11), True, 12),
    "v4_full_poster": (["drink", "attrib", "temp", "cup", "nondairy", "milk"],
                       ["Drink", "Modifiers", "Temperature", "Cup size", "Non Dairy rule", "Milk"],
                       (22.5, 9.52), False, 16, SHORT),
}


def attribution(flags):
    f = flags if isinstance(flags, str) else ""
    if any(s in f for s in SPECIAL):
        return ATTRIB[3]
    if "grouped_" in f:
        return ATTRIB[2]
    if "leading_modifier" in f:
        return ATTRIB[1]
    return ATTRIB[0]


def cup(temp, size):
    if temp in ("cold", "temp_inferred") and size in (0, 1, 2):
        return CUP[2 - int(size)]
    if temp == "hot" and size in (0, 1):
        return CUP[4 - int(size)]
    if temp == "blended":
        return CUP[5]
    return CUP[6]


def flows():
    u = pd.read_csv(PROJECT_DIR / "greenbean_milk_usage.csv")
    days = pd.read_csv(PROJECT_DIR / "greenbean_daily_totals.csv")["date"]
    u = u[u["date"].isin(days)].copy()
    n_days = days.nunique()
    u["drink"] = u["drink_name"].where(u["drink_name"].isin(HOT_OR_ICED + HOT_ONLY), OTHER)
    u["rule"] = u["temperature"].map(RULE).fillna(RULE["blended"])
    t = u["temperature"].where(u["temperature"].isin(["cold", "temp_inferred", "hot", "blended"]), "other")
    u["temp"] = t.map(TEMP)
    u["upgrades"] = u["size_upgrades"].clip(upper=3).map(UPGRADES)
    u["cup"] = [cup(a, b) for a, b in zip(t, u["size"])]
    u["attrib"] = u["flags"].map(attribution)
    base_zero = u["drink_name"].isin(BASE_ZERO) | (u["temperature"] == "no_milk_drink")
    dims = ["drink", "rule", "temp", "upgrades", "cup", "attrib"]
    dairy = u[u["dairy_oz"] > 0][dims].assign(nondairy=NONDAIRY[0], milk="Dairy", oz=u["dairy_oz"])
    nd = u[u["non_dairy_oz"] > 0]
    nd = nd[dims].assign(nondairy=[NONDAIRY[2] if b else NONDAIRY[1] for b in base_zero[nd.index]],
                         milk="Non-dairy", oz=nd["non_dairy_oz"])
    long = pd.concat([dairy, nd], ignore_index=True)
    f = long.groupby(dims + ["nondairy", "milk"], as_index=False)["oz"].sum()
    f["oz_per_day"] = f["oz"] / n_days
    return f.drop(columns="oz"), u.groupby("drink")["qty"].sum() / n_days, n_days


def band(ax, x0, y0, x1, y1, h, color, alpha):
    xm = (x0 + x1) / 2
    verts = [(x0, y0), (xm, y0), (xm, y1), (x1, y1), (x1, y1 - h), (xm, y1 - h), (xm, y0 - h), (x0, y0 - h),
             (x0, y0)]
    codes = [MPath.MOVETO] + [MPath.CURVE4] * 3 + [MPath.LINETO] + [MPath.CURVE4] * 3 + [MPath.CLOSEPOLY]
    ax.add_patch(PathPatch(MPath(verts, codes), facecolor=color, edgecolor="none", alpha=alpha, lw=0))


def node_order(f, col):
    present = lambda names: [n for n in names if (f[col] == n).any()]
    if col == "drink":
        by_oz = lambda names: sorted(names, key=lambda d: -f.loc[f["drink"] == d, "oz_per_day"].sum())
        return by_oz(HOT_OR_ICED) + by_oz(HOT_ONLY) + [OTHER]
    return present({"rule": list(dict.fromkeys(RULE.values())), "temp": list(TEMP.values()),
                    "upgrades": list(UPGRADES.values()), "cup": CUP, "nondairy": NONDAIRY, "attrib": ATTRIB,
                    "milk": [m for m, _ in MILK.values()]}[col])


def draw(f, drinks_per_day, name, columns, titles, figsize, color_all, fs, short=None):
    order = {c: node_order(f, c) for c in columns}
    if short:   # relabel (and merge) nodes
        rel = lambda v: short.get(v, v)
        f = f.copy()
        for c in columns:
            f[c] = f[c].map(rel)
        order = {c: list(dict.fromkeys(rel(n) for n in names)) for c, names in order.items()}
        drinks_per_day = drinks_per_day.rename(index=rel).groupby(level=0).sum()
    total, gap = f["oz_per_day"].sum(), 0.045
    scale = (1 - gap * (max(len(v) for v in order.values()) - 1)) / total
    nodes = {}
    for col, names in order.items():
        sizes = [f.loc[f[col] == n, "oz_per_day"].sum() for n in names]
        y = 1 - (1 - sum(sizes) * scale - gap * (len(names) - 1)) / 2
        for n, s in zip(names, sizes):
            nodes[(col, n)] = (y - s * scale, y)
            y -= s * scale + gap
    rank = {(c, n): i for c in columns for i, n in enumerate(order[c])}
    color = {m: c for m, c in MILK.values()}
    xs = {c: i for i, c in enumerate(columns)}
    w = 0.025

    fig, ax = plt.subplots(figsize=figsize, dpi=150)
    for a, b in zip(columns, columns[1:]):
        colored = color_all or b in ("nondairy", "milk")
        keys = list(dict.fromkeys([a, b] + (["milk"] if colored else [])))
        seg = f.groupby(keys, as_index=False)["oz_per_day"].sum()
        seg["ar"], seg["br"] = seg[a].map(lambda v: rank[(a, v)]), seg[b].map(lambda v: rank[(b, v)])
        seg["mr"] = seg["milk"].map({"Dairy": 0, "Non-dairy": 1}) if colored else 0
        out_off = {n: nodes[(a, n)][1] for n in order[a]}
        in_off = {n: nodes[(b, n)][1] for n in order[b]}
        tgt = {}
        for r in seg.sort_values(["br", "ar", "mr"]).itertuples():
            tgt[r.Index] = in_off[getattr(r, b)]
            in_off[getattr(r, b)] -= r.oz_per_day * scale
        for r in seg.sort_values(["ar", "br", "mr"]).itertuples():
            s, h = getattr(r, a), r.oz_per_day * scale
            c, alpha = (color[r.milk], 0.5) if colored else (RIBBON_GREY, 0.55)
            if r.oz_per_day >= MIN_DRAWN_OZ:
                band(ax, xs[a] + w, out_off[s], xs[b], tgt[r.Index], h, c, alpha)
            out_off[s] -= h

    line_h = fs * 1.2 / 72 / (figsize[1] * 0.9) * 1.13   # one text line in data units (ylim span 1.13)
    lowest = 0.0
    for col in columns:
        labels = []
        for n in order[col]:
            y0, y1 = nodes[(col, n)]
            oz = f.loc[f[col] == n, "oz_per_day"].sum()
            ax.add_patch(Rectangle((xs[col], y0), w, max(y1 - y0, 0.002), edgecolor="none",
                                   facecolor=color[n] if col == "milk" else NODE_GREY))
            if col == "drink":
                text = f"{n}\n{drinks_per_day[n]:.0f} drinks · {oz:,.0f} oz/day"
            elif short and oz < 100:   # small nodes: one line keeps the label beside its node
                text = f"{n.replace(chr(10), ' ')} · {oz:,.0f} oz/day"
            else:
                text = f"{n}\n{oz:,.0f} oz/day"
            labels.append([text, (y0 + y1) / 2, text.count("\n") + 1])
        for prev, cur in zip(labels, labels[1:]):   # push labels down so they don't overlap
            cur[1] = min(cur[1], prev[1] - (prev[2] + cur[2]) / 2 * line_h - 0.004)
        right = col in ("milk", "nondairy")
        for text, ym, _ in labels:
            ax.text(xs[col] + (w + 0.02 if right else -0.02), ym, text, ha="left" if right else "right",
                    va="center", fontsize=fs + (1 if col == "milk" else 0), color=TEXT, linespacing=1.2,
                    fontweight="bold" if col == "milk" else "normal")
        lowest = min(lowest, labels[-1][1] - labels[-1][2] / 2 * line_h)
    for col, title in zip(columns, titles):
        ax.text(xs[col] + w / 2, 1.05, title, ha="center", va="bottom", fontsize=fs + 2, color=TEXT,
                fontweight="bold")
    ax.set_xlim(-0.85 if short else -0.62, len(columns) - (0.4 if short else 0.6))
    ax.set_ylim(min(-0.03, lowest - 0.01), 1.1)
    ax.axis("off")
    fig.tight_layout()
    for ext in ("png", "pdf", "svg"):
        fig.savefig(OUT / f"sankey_{name}.{ext}", dpi=300)
    plt.close(fig)

    flat = lambda s: s.replace("\n", " ")
    lines = []
    for a, b in zip(columns, columns[1:]):
        for r in f.groupby([a, b], as_index=False)["oz_per_day"].sum().itertuples():
            if r.oz_per_day >= 0.5:
                lines.append(f"{flat(getattr(r, a))} [{r.oz_per_day:.0f}] {flat(getattr(r, b))}")
    (OUT / f"sankey_{name}_sankeymatic.txt").write_text("\n".join(lines) + "\n")


def main():
    use_aptos()
    f, drinks_per_day, n_days = flows()
    OUT.mkdir(parents=True, exist_ok=True)
    for name, spec in VERSIONS.items():
        draw(f, drinks_per_day, name, *spec)
    flat = f.copy()
    for c in flat.columns:
        if flat[c].dtype == object:
            flat[c] = flat[c].str.replace("\n", " ")
    flat.round(3).to_csv(OUT / "sankey_flows.csv", index=False)
    print(f"{n_days} days; oz/day {f.groupby('milk')['oz_per_day'].sum().round(0).to_dict()}; "
          f"wrote sankey_{{{','.join(VERSIONS)}}}.(png|pdf|svg) + _sankeymatic.txt, sankey_flows.csv to {OUT}")
    for col in ("attrib", "temp", "cup", "nondairy"):
        print((f.groupby(col)["oz_per_day"].sum()).round(1).rename(lambda s: s.replace("\n", " ")).to_string(), "\n")


if __name__ == "__main__":
    main()
