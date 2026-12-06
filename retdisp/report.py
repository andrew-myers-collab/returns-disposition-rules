"""Format decisions as text, JSON or CSV, and sum values."""
import csv
import io
import json
from decimal import Decimal

from .rules import DISPOSITIONS

COLUMNS = ["return_id", "line", "item", "lot", "disposition", "rule_id", "rule_set", "rule_version",
           "rules_sha256", "age_days", "shelf_life_days", "facts", "qty", "value"]
SYS_CODES = ("SYS-NOLOT", "SYS-BADDATA", "SYS-GUARD")


def _blank(x):
    return "" if x is None else x


def record(rs, d):
    """Return the decision record as a dict of text and number values."""
    return {"return_id": d.return_id, "line": d.line, "item": d.item, "lot": d.lot,
            "disposition": d.disposition, "rule_id": d.rule_id, "rule_set": rs.name,
            "rule_version": rs.version, "rules_sha256": rs.sha256, "age_days": d.age_days,
            "shelf_life_days": d.shelf_life_days, "facts": d.facts, "qty": d.qty,
            "value": format(d.value, "f")}


def to_csv(rs, decisions):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(COLUMNS)
    for d in decisions:
        r = record(rs, d)
        w.writerow([_blank(r[c]) for c in COLUMNS])
    return buf.getvalue()


def summarize(rs, decisions):
    """Sum count and value per disposition and per rule. Values use Decimal, 2 places."""
    by_disp = {k: [0, Decimal("0.00")] for k in DISPOSITIONS}
    by_rule = {}
    for d in decisions:
        by_disp[d.disposition][0] += 1
        by_disp[d.disposition][1] += d.value
        slot = by_rule.setdefault(d.rule_id, [0, Decimal("0.00")])
        slot[0] += 1
        slot[1] += d.value
    order = [r["id"] for r in rs.rules] + list(SYS_CODES)
    fmt = lambda s: {"count": s[0], "value": format(s[1], "f")}
    return {"by_disposition": {k: fmt(v) for k, v in by_disp.items()},
            "by_rule": {k: fmt(by_rule[k]) for k in order if k in by_rule},
            "system_decisions": {c: sum(1 for d in decisions if d.rule_id == c) for c in SYS_CODES}}


def text_line(d):
    note = " (%s)" % d.note if d.note else ""
    return "%s:%s  %s  %s  rule %s%s  value %s" % (d.return_id, d.line, d.item, d.disposition,
                                                   d.rule_id, note, format(d.value, "f"))


def render(rs, decisions, fmt, as_of, explain_lines=None):
    """Return the stdout text for decide. Explain goes inside JSON, or after the text."""
    s = summarize(rs, decisions)
    if fmt == "csv":
        return to_csv(rs, decisions)
    if fmt == "json":
        out = {"rule_set": rs.name, "rule_version": rs.version, "rules_sha256": rs.sha256,
               "as_of": as_of.isoformat(), "decisions": [record(rs, d) for d in decisions],
               "summary": s}
        if explain_lines is not None:
            out["explain"] = explain_lines
        return json.dumps(out, sort_keys=True, indent=2) + "\n"
    lines = [text_line(d) for d in decisions]
    lines.append("")
    for k in DISPOSITIONS:
        lines.append("%s %d  value %s" % (k, s["by_disposition"][k]["count"], s["by_disposition"][k]["value"]))
    sysd = ", ".join("%s %d" % (c, n) for c, n in s["system_decisions"].items() if n)
    lines.append("system decisions: " + (sysd or "none"))
    lines.append("rule set %s  version %s  sha256 %s" % (rs.name, rs.version, rs.sha256))
    lines.append("by rule:")
    for k, v in s["by_rule"].items():
        lines.append("  %s  %d  value %s" % (k, v["count"], v["value"]))
    if explain_lines:
        lines.append("")
        lines.extend(explain_lines)
    return "\n".join(lines) + "\n"
