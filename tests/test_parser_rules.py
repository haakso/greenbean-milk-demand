"""
Rule tests for parse_greenbean_logs.py: hand-built receipts with the oz each
milk rule should produce. Run from the project folder:

    python tests/test_parser_rules.py

Each case: (receipt items in order, expected rows as (drink, qty, dairy_oz,
non_dairy_oz, heavy_cream_oz, temperature), expected review reasons).
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from parse_greenbean_logs import GreenbeanParser
def it(*names): 
    out=[]
    for n in names:
        q, _, rest = n.partition(" ") if n[0].isdigit() else ("1", " ", n)
        out.append({"qty": int(q), "name": rest if n[0].isdigit() else n, "price": 1.0})
    return out
cases = [  # (receipt, expected list of (drink, qty, dairy, nd, cream, temp), expected review reasons)
 (["Latte"], [("Latte",1,5,0,0,"temp_inferred")], []),
 (["Latte","Latte","Size Upgrade","Size Upgrade","Non Dairy Milk","Non Dairy Milk"], [("Latte",2,0,12,0,"temp_inferred")], []),
 (["Chai Latte","Chai Latte","Size Upgrade","Size Upgrade","Size Upgrade"], [("Chai Latte",2,10,0,0,"mixed")], []),
 (["Matcha Latte","Matcha Latte","Non Dairy Milk","Einspanner"], [("Matcha Latte",2,5,5,3,"mixed")], []),
 (["Cold Brew","Non Dairy Milk"], [("Cold Brew",1,0,0.5,0,"no_milk_drink")], []),
 (["Cold Brew","Cold Brew","Non Dairy Milk","Non Dairy Milk"], [("Cold Brew",2,0,1.0,0,"no_milk_drink")], []),
 (["Cold Brew","Size Upgrade"], [], []),
 (["Bottle/Can Tea","Non Dairy Milk"], [("Bottle/Can Tea",1,0,0.5,0,"no_milk_drink")], []),
 (["Cold Brew","Einspanner"], [("Cold Brew",1,0,0,3,"no_milk_drink")], []),
 (["Latte","Lemonade","Size Upgrade","Size Upgrade"], [("Latte",1,5,0,0,"temp_inferred")], []),
 (["Latte","Fundraiser Drink","Non Dairy Milk","Einspanner"], [("Latte",1,5,0,0,"temp_inferred")], []),
 (["Fundraiser Drink","Size Upgrade"], [], []),
 (["Italian Soda","Einspanner"], [("Italian Soda",1,0,0,3,"no_milk_drink")], []),
 (["Cold Brew","Non Dairy Milk","Non Dairy Milk"], [("Cold Brew",1,0,0.5,0,"no_milk_drink")], []),
 (["Latte","Syrup","Size Upgrade","Size Upgrade"], [("Latte",1,9,0,0,"cold")], []),
 (["Size Upgrade","Latte"], [("Latte",1,6,0,0,"temp_inferred")], []),
 (["Size Upgrade","Size Upgrade","Latte","Latte"], [("Latte",2,12,0,0,"temp_inferred")], []),
 (["Syrup","Size Upgrade","Latte","Non Dairy Milk"], [("Latte",1,0,6,0,"temp_inferred")], []),
 (["Size Upgrade","Cold Brew","Latte"], [("Latte",1,5,0,0,"temp_inferred")], []),
 (["Barebell's Bar","Size Upgrade"], [], []),
 (["Barebell's Bar","Non Dairy Milk"], [], []),
 (["Barebell's Bar","Einspanner"], [("(orphan) Einspanner",1,0,0,3,"orphan")], []),
 (["Einspanner","Einspanner","Non Dairy Milk","Non Dairy Milk"], [("(orphan) Einspanner",1,0,0,3,"orphan"),("(orphan) Einspanner",1,0,0,3,"orphan")], []),
 (["Tea Latte","Size Upgrade"], [("Tea Latte",1,8,0,0,"hot")], []),
 (["Tea Latte","Size Upgrade","Size Upgrade"], [("Tea Latte",1,6,0,0,"cold")], []),
 (["Hot Chocolate","Size Upgrade","Size Upgrade","Non Dairy Milk"], [("Hot Chocolate",1,0,12,0,"cold")], []),
 (["Tea Latte","Einspanner"], [("Tea Latte",1,6,0,3,"hot")], []),
 (["Cappucino","Size Upgrade","Size Upgrade","Size Upgrade"], [("Cappuccino",1,10,0,0,"hot")], []),
 (["Latte","Size Upgrade","Size Upgrade","Size Upgrade","Size Upgrade"], [("Latte",1,9,0,0,"cold")], []),
 (["Smoothie","Size Upgrade","Size Upgrade","Size Upgrade","Size Upgrade","Smoothie"], [("Smoothie",1,0,0,0,"blended"),("Smoothie",1,0,0,0,"blended")], []),
 (["Matcha Latte","Size Upgrade","Size Upgrade","Syrup","Size Upgrade","Size Upgrade","Latte","Non Dairy Milk"], [("Matcha Latte",1,9,0,0,"cold"),("Latte",1,0,9,0,"cold")], []),
 (["Size Upgrade","Size Upgrade","Latte","Non Dairy Milk","Size Upgrade","Size Upgrade","Latte","Non Dairy Milk"], [("Latte",1,0,9,0,"cold"),("Latte",1,0,9,0,"cold")], []),
 (["Size Upgrade","Size Upgrade","Size Upgrade","Size Upgrade","Caramel Macchiato","Cold Brew"], [("Caramel Macchiato",1,9,0,0,"cold")], []),
 (["Latte","Latte","Matcha Latte","Size Upgrade","Size Upgrade","Non Dairy Milk","Non Dairy Milk","Non Dairy Milk"], [("Latte",2,0,10,0,"temp_inferred"),("Matcha Latte",1,0,9,0,"cold")], []),
 (["Hot Chocolate","Hot Chocolate","Hot Tea","Non Dairy Milk","Non Dairy Milk","Non Dairy Milk"], [("Hot Chocolate",2,0,24,0,"hot"),("Hot Tea",1,0,0.5,0,"hot")], []),
 (["Matcha Latte","Size Upgrade","Einspanner","Einspanner","Einspanner"], [("Matcha Latte",1,6,0,9,"cold")], []),
 (["Iced Tea","Einspanner","Einspanner","Einspanner"], [("Iced Tea",1,0,0,9,"cold")], []),
 (["Latte","Non Dairy Milk","Non Dairy Milk","Non Dairy Milk"], [("Latte",1,0,5,0,"temp_inferred")], []),
 (["Latte","Latte","Non Dairy Milk","Non Dairy Milk","Non Dairy Milk"], [("Latte",2,0,10,0,"temp_inferred")], []),
 (["Latte","Matcha Latte","Non Dairy Milk","Non Dairy Milk"], [("Latte",1,0,5,0,"temp_inferred"),("Matcha Latte",1,0,5,0,"temp_inferred")], []),
 (["Latte","Non Dairy Milk","Matcha Latte","Non Dairy Milk","Non Dairy Milk"], [("Latte",1,0,5,0,"temp_inferred"),("Matcha Latte",1,0,5,0,"temp_inferred")], []),
 (["Cold Brew","Latte","Non Dairy Milk","Non Dairy Milk"], [("Cold Brew",1,0,0.5,0,"no_milk_drink"),("Latte",1,0,5,0,"temp_inferred")], []),
 (["Cappucino","Size Upgrade","Size Upgrade"], [("Cappuccino",1,10,0,0,"hot")], []),
 (["Macchiato","Einspanner"], [("Macchiato",1,6,0,3,"hot")], []),
 (["Latte","Non Dairy Milk","Non Dairy Milk"], [("Latte",1,0,5,0,"temp_inferred")], []),
 (["Smoothie","Non Dairy Milk"], [("Smoothie",1,0,3.5,0,"blended")], []),
 (["Latte","Cold Brew","Non Dairy Milk"], [("Latte",1,5,0,0,"temp_inferred"),("Cold Brew",1,0,0.5,0,"no_milk_drink")], []),
 (["Hot Tea","Non Dairy Milk"], [("Hot Tea",1,0,0.5,0,"hot")], []),
 (["Latte","Size Upgrade","Size Upgrade","Einspanner"], [("Latte",1,9,0,3,"cold")], []),
 (["2 Latte","2 Size Upgrade"], [("Latte",2,12,0,0,"temp_inferred")], []),
 (["Latte","Size Upgrade","Size Upgrade","Size Upgrade"], [("Latte",1,9,0,0,"cold")], []),
 (["Latte","Espresso Shot","Non Dairy Milk"], [("Latte",1,0,5,0,"temp_inferred")], []),
]
fails = 0
for i,(rcpt, exp, exp_rev) in enumerate(cases):
    p = GreenbeanParser(date="2026-01-01"); p.process_transaction(f"8/{i}", it(*rcpt), "09:00")
    got = [(d["drink_name"], d["qty"], d["dairy_oz"], d["non_dairy_oz"], d["heavy_cream_oz"], d["temperature"]) for d in p.drinks]
    rev = sorted(r for c in p.review for r in c["reasons"].split(";") if r)
    ok = got == exp and rev == sorted(exp_rev)
    fails += not ok
    print("PASS" if ok else "FAIL", rcpt, "" if ok else f"\n   got {got} {rev}\n   exp {exp} {exp_rev}")
print(f"{len(cases) - fails}/{len(cases)} passed")
sys.exit(1 if fails else 0)
