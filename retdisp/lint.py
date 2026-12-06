"""Lint a rule file: RUL001 to RUL007."""
import json

from . import coverage
from . import rules as R

MAX_RUL007 = 20


def _inside(key, b, a):
    """True when condition b of a later rule lies inside condition a of an earlier rule."""
    if key in R.LIST_VOCAB:
        return set(b) <= set(a)
    if key == "temp_controlled":
        return a == b
    lo = "min" not in a or ("min" in b and a["min"] <= b["min"])
    hi = "max" not in a or ("max" in b and a["max"] >= b["max"])
    return lo and hi


def _shadowed(rules):
    out = []
    live = [r for r in rules if not R.never_matches(r["when"])]
    for i, b in enumerate(live):
        for a in live[:i]:
            if all(k in b["when"] and _inside(k, b["when"][k], v) for k, v in a["when"].items()):
                out.append(R.Finding("RUL004", "warning", b["id"],
                                     "%s is shadowed by %s" % (b["id"], a["id"])))
                break
    return out


def run(rs):
    """Return the list of findings for a loaded rule set."""
    found = R.validate(rs.data)
    if any(f.code == "RUL001" for f in found):
        return found  # shape problems make the other checks unreliable
    found += _shadowed(rs.rules)
    for r in rs.rules:
        if r["then"] == "RESTOCK" and rs.guard_status:
            have = r["when"].get("lot_status_in")
            if have is None or set(have) & set(rs.guard_status):
                found.append(R.Finding("RUL005", "error", r["id"],
                                       "RESTOCK rule can match a lot status in never_restock_when"))
        for m in R.range_problems(r["when"]):
            found.append(R.Finding("RUL006", "warning", r["id"], m))
        why = R.never_matches(r["when"])
        if why and not R.range_problems(r["when"]):
            found.append(R.Finding("RUL006", "warning", r["id"], "rule can never match: " + why))
    only = [c for c in coverage.rows(rs) if c["default_only"]]
    for c in only[:MAX_RUL007]:
        found.append(R.Finding("RUL007", "info", "DEFAULT",
                               "reason=%s package=%s lot_status=%s reaches only DEFAULT"
                               % (c["reason"], c["package"], c["lot_status"])))
    if len(only) > MAX_RUL007:
        found.append(R.Finding("RUL007", "info", "DEFAULT",
                               "%d more combinations reach only DEFAULT" % (len(only) - MAX_RUL007)))
    return sorted(found, key=lambda f: f.code)  # stable: keeps rule order inside a code


def render(rs, found, fmt):
    errors = sum(1 for f in found if f.severity == "error")
    if fmt == "json":
        return json.dumps({"rule_set": rs.name, "version": rs.version, "errors": errors,
                           "findings": [f._asdict() for f in found]}, sort_keys=True, indent=2) + "\n"
    lines = ["%s %s  %s  %s" % (f.code, f.severity, f.rule_id or "-", f.message) for f in found]
    lines.append("lint %s %s: %d errors, %d findings" % (rs.name, rs.version, errors, len(found)))
    return "\n".join(lines) + "\n"
