"""Write synthetic sample files to samples/. All data is fake. Run: python tools/gen_samples.py"""
import copy
import csv
import json
import os
import random
import sys
from datetime import date, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)  # lets this script import retdisp from the project root

from retdisp import engine, report  # noqa: E402
from retdisp.data import load_lots, load_returns  # noqa: E402
from retdisp.rules import load  # noqa: E402

OUT = os.path.join(ROOT, "samples")
AS_OF = date(2026, 11, 30)
VOCAB = {
    "reason": ["DAMAGED_IN_TRANSIT", "WRONG_ITEM", "NOT_NEEDED", "DEFECT_CLAIM", "EXPIRED"],
    "package": ["sealed", "opened", "damaged"],
    "lot_status": ["released", "on_hold", "recalled"],
    "item_class": ["standard", "fragile", "temp_controlled"],
}
GUARD = {"lot_status_in": ["on_hold", "recalled"]}


def rule(rid, note, when, then):
    return {"id": rid, "note": note, "when": when, "then": then}


DEFAULT = rule("DEFAULT", "hold for review", {}, "QUARANTINE")
REL = {"lot_status_in": ["released"]}

V1_RULES = [
    rule("R-010", "lot recalled", {"lot_status_in": ["recalled"]}, "QUARANTINE"),
    rule("R-020", "expired reason, scrap", dict(REL, reason_in=["EXPIRED"]), "SCRAP"),
    rule("R-030", "temp controlled and unsafe, scrap",
         dict(REL, temp_controlled=True, package_in=["opened", "damaged"],
              reason_in=["DAMAGED_IN_TRANSIT", "DEFECT_CLAIM"]), "SCRAP"),
    rule("R-040", "lot on hold", {"lot_status_in": ["on_hold"]}, "QUARANTINE"),
    rule("R-050", "damaged package, scrap", dict(REL, package_in=["damaged"]), "SCRAP"),
    rule("R-060", "sealed, recent, long life, restock",
         dict(REL, package_in=["sealed"], age_days={"max": 30}, shelf_life_days={"min": 180}), "RESTOCK"),
    rule("R-070", "opened wrong item, rework", dict(REL, package_in=["opened"], reason_in=["WRONG_ITEM"]), "REWORK"),
    rule("R-080", "defect claim, inspect", dict(REL, reason_in=["DEFECT_CLAIM"]), "QUARANTINE"),
    DEFAULT,
]


def rules_doc(version, rules, guard=GUARD, name="demo-returns"):
    return {"rule_set": name, "version": version, "vocab": VOCAB, "never_restock_when": guard, "rules": rules}


def make_v2():
    rules = copy.deepcopy(V1_RULES)
    rules[5]["when"]["age_days"] = {"max": 45}
    rules.insert(6, rule("R-065", "aged sealed stock, rework",
                         dict(REL, package_in=["sealed"], age_days={"min": 46, "max": 90},
                              shelf_life_days={"min": 180}), "REWORK"))
    return rules_doc("1.3", rules)


BAD_RULES = [
    rule("R-010", "restock with no lot status condition", {"package_in": ["sealed"]}, "RESTOCK"),
    rule("R-020", "broad quarantine", {"package_in": ["sealed", "opened"]}, "QUARANTINE"),
    rule("R-030", "shadowed by R-010", {"package_in": ["sealed"], "reason_in": ["NOT_NEEDED"]}, "SCRAP"),
    rule("R-040", "recalled", {"lot_status_in": ["recalled"]}, "QUARANTINE"),
    DEFAULT,
    rule("R-040", "duplicate ID after DEFAULT", {"lot_status_in": ["on_hold"]}, "QUARANTINE"),
]

# Test rule file: a restock rule with no lot status condition, so the guard must fire.
GUARD_RULES = [
    rule("R-010", "restock sealed recent", {"package_in": ["sealed"], "age_days": {"max": 30}}, "RESTOCK"),
    DEFAULT,
]

ITEMS = ["DEMO-%d" % (1001 + i) for i in range(10)]
CLASS = dict(zip(ITEMS, ["standard"] * 6 + ["fragile"] * 2 + ["temp_controlled"] * 2))
# lot, item, status, expiry
LOTS = [
    ("LOT-A100", ITEMS[0], "released", "2027-09-30"), ("LOT-A101", ITEMS[0], "released", "2027-03-15"),
    ("LOT-B200", ITEMS[1], "released", "2028-01-31"), ("LOT-B201", ITEMS[1], "on_hold", "2027-12-31"),
    ("LOT-C300", ITEMS[2], "released", "2027-08-31"), ("LOT-C301", ITEMS[2], "released", "2026-10-31"),
    ("LOT-D400", ITEMS[3], "released", "2027-11-30"), ("LOT-D401", ITEMS[3], "recalled", "2027-06-30"),
    ("LOT-E500", ITEMS[4], "released", "2028-02-29"), ("LOT-E501", ITEMS[4], "released", "2027-02-28"),
    ("LOT-F600", ITEMS[5], "released", "2027-10-31"), ("LOT-G700", ITEMS[6], "on_hold", "2027-09-15"),
    ("LOT-H800", ITEMS[7], "released", "2027-12-15"), ("LOT-J900", ITEMS[8], "released", "2027-07-31"),
    ("LOT-K000", ITEMS[9], "released", "2027-05-31"),
]
HEADER = ["return_id", "line", "item", "item_class", "reason", "package", "lot", "qty",
          "unit_value", "ship_date", "received_date"]


def make_returns(rng):
    rows = []
    n, line = 1, 1
    while len(rows) < 60:
        lot, item, _, _ = rng.choice(LOTS)
        received = date(2026, 9, 20) + timedelta(days=rng.randint(0, 66))
        ship = received - timedelta(days=rng.randint(2, 60))
        rows.append([("RET-%04d" % n), line, item, CLASS[item], rng.choice(VOCAB["reason"]),
                     rng.choices(VOCAB["package"], weights=[5, 3, 2])[0], lot, rng.randint(1, 12),
                     "%d.%02d" % (rng.randint(2, 250), rng.choice([0, 25, 50, 99])),
                     ship.isoformat(), received.isoformat()])
        if line == 1 and rng.random() < 0.4:
            line = 2
        else:
            n, line = n + 1, 1
    # Planted lines
    rows[9][6] = "LOT-ZZ99"                                   # SYS-NOLOT
    rows[24][9], rows[24][10] = "2026-11-10", "2026-11-02"    # SYS-BADDATA: received before ship
    rows[39][4] = "LOST"                                      # SYS-BADDATA: reason not in vocab
    r = rows[4]                                               # sealed, recent, on-hold lot
    r[2], r[3], r[4], r[5], r[6] = ITEMS[1], CLASS[ITEMS[1]], "NOT_NEEDED", "sealed", "LOT-B201"
    r[9], r[10] = "2026-11-01", "2026-11-06"
    return rows


def write_csv(name, header, rows):
    with open(os.path.join(OUT, name), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def write_json(name, doc):
    with open(os.path.join(OUT, name), "w", newline="\n", encoding="utf-8") as f:
        json.dump(doc, f, indent=2)
        f.write("\n")


def main():
    os.makedirs(OUT, exist_ok=True)
    rng = random.Random(2026)
    write_json("rules_v1.json", rules_doc("1.2", V1_RULES))
    write_json("rules_v2.json", make_v2())
    write_json("rules_bad.json", rules_doc("0.1", BAD_RULES, name="demo-returns-bad"))
    write_json("rules_guard.json", rules_doc("0.1", GUARD_RULES, name="demo-returns-guard"))
    write_csv("returns.csv", HEADER, make_returns(rng))
    write_csv("lots.csv", ["lot", "item", "status", "expiry_date"], LOTS)
    rs = load(os.path.join(OUT, "rules_v1.json"))
    dec = engine.decide(rs, load_returns(os.path.join(OUT, "returns.csv")),
                        load_lots(os.path.join(OUT, "lots.csv")), AS_OF)
    with open(os.path.join(OUT, "expected_v1.csv"), "w", newline="", encoding="utf-8") as f:
        f.write(report.to_csv(rs, dec))
    print("wrote samples to", OUT)


if __name__ == "__main__":
    main()
