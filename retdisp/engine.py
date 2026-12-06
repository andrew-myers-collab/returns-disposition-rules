"""Decide one disposition per return line."""
import re
from dataclasses import dataclass, field
from decimal import Decimal

from . import rules as R
from .data import parse_date

TWO = Decimal("0.01")
_INT = re.compile(r"^\d+$")
_MONEY = re.compile(r"^\d+(\.\d+)?$")

SYS_NOTES = {
    "SYS-NOLOT": "lot and item not in lots file",
    "SYS-BADDATA": "bad or missing data",
    "SYS-GUARD": "restock blocked by never_restock_when",
}


@dataclass
class Decision:
    return_id: str
    line: str
    item: str
    lot: str
    disposition: str
    rule_id: str
    note: str
    age_days: object
    shelf_life_days: object
    facts: str
    qty: str
    value: Decimal
    all_facts: dict = field(default=None, repr=False)

    @property
    def is_sys(self):
        return self.rule_id.startswith("SYS-")


def _clean(text):
    return str(text).replace(";", "_").replace("=", "_")


def _value(row):
    """Return qty x unit_value as a 2-place Decimal, or 0.00 when either is bad."""
    if _INT.match(row["qty"]) and _MONEY.match(row["unit_value"]):
        return (Decimal(row["qty"]) * Decimal(row["unit_value"])).quantize(TWO, rounding="ROUND_HALF_UP")
    return Decimal("0.00")


def _sys(row, code, facts, age=None, shelf=None, all_facts=None, note=None):
    return Decision(row["return_id"], row["line"], row["item"], row["lot"], "QUARANTINE", code,
                    note or SYS_NOTES[code], age, shelf, facts, row["qty"], _value(row), all_facts)


def decide_line(rs, row, lots, as_of, seen):
    """Apply fail-safe checks, then the rules, then the restock guard."""
    key = (row["return_id"], row["line"])
    duplicate = key in seen
    seen.add(key)
    lot = lots.get((row["lot"], row["item"]))
    if lot is None:
        return _sys(row, "SYS-NOLOT", "item=%s;lot=%s" % (_clean(row["item"]), _clean(row["lot"])))
    status, expiry_text = lot
    ship = parse_date(row["ship_date"])
    recv = parse_date(row["received_date"])
    expiry = parse_date(expiry_text)
    age = (recv - ship).days if ship and recv else None
    shelf = (expiry - as_of).days if expiry else None
    problems = []
    if ship is None:
        problems.append("bad_ship_date")
    if recv is None:
        problems.append("bad_received_date")
    if expiry is None:
        problems.append("bad_expiry_date")
    if age is not None and age < 0:
        problems.append("received_before_ship")
    if not _INT.match(row["qty"]) or int(row["qty"]) <= 0:
        problems.append("qty_not_positive_integer")
    if not _MONEY.match(row["unit_value"]):
        problems.append("bad_unit_value")
    for name, val in (("reason", row["reason"]), ("package", row["package"]),
                      ("item_class", row["item_class"]), ("lot_status", status)):
        if val not in rs.vocab[name]:
            problems.append("%s_not_in_vocab" % name)
    if duplicate:
        problems.append("duplicate_line")
    if problems:
        return _sys(row, "SYS-BADDATA", "problem=" + ",".join(problems), age, shelf)
    facts = {"reason": row["reason"], "package": row["package"], "lot_status": status,
             "item_class": row["item_class"], "age_days": age, "shelf_life_days": shelf,
             "temp_controlled": row["item_class"] == "temp_controlled"}
    rule = R.match(rs.rules, facts)
    if rule is None:  # load() requires a DEFAULT rule, so this stays a safety net
        return _sys(row, "SYS-BADDATA", "problem=no_rule_matched", age, shelf, facts)
    if rule["then"] == "RESTOCK" and status in rs.guard_status:
        return _sys(row, "SYS-GUARD", "blocked_rule=%s;lot_status=%s" % (rule["id"], status),
                    age, shelf, facts)
    return Decision(row["return_id"], row["line"], row["item"], row["lot"], rule["then"], rule["id"],
                    rule.get("note", ""), age, shelf, R.facts_tested(rule["when"], facts),
                    row["qty"], _value(row), facts)


def decide(rs, returns, lots, as_of):
    """Return one Decision per return line, in input order."""
    seen = set()
    return [decide_line(rs, row, lots, as_of, seen) for row in returns]


def explain(rs, d):
    """Return text lines that show how the rules treated one decided line."""
    head = ["explain %s:%s  %s  lot %s" % (d.return_id, d.line, d.item, d.lot)]
    if d.rule_id in ("SYS-NOLOT", "SYS-BADDATA") or d.all_facts is None:
        return head + ["  system decision %s (%s): %s" % (d.rule_id, d.note, d.facts),
                       "  rules were not evaluated"]
    f = d.all_facts
    head.append("  facts: " + ";".join("%s=%s" % (k, str(f[k]).lower() if isinstance(f[k], bool) else f[k])
                                        for k in sorted(f)))
    for rule in rs.rules:
        fail = R.first_failure(rule["when"], f)
        label = "  %s  %s  " % (rule["id"], rule.get("note", ""))
        if fail is None:
            head.append(label + "match -> %s" % rule["then"])
            break
        v = fail[1]
        head.append(label + "no: %s fails (value %s)" % (fail[0], str(v).lower() if isinstance(v, bool) else v))
    if d.rule_id == "SYS-GUARD":
        head.append("  guard: never_restock_when blocks RESTOCK (%s) -> SYS-GUARD QUARANTINE" % d.facts)
    return head
