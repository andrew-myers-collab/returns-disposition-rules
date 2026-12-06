"""Enumerated coverage: reason x package x lot status, and the rules that catch each."""
import csv
import io
import itertools

from . import rules as R

_ENUM = ("reason_in", "package_in", "lot_status_in")


def _range_text(v):
    return "[%s..%s]" % (v.get("min", ""), v.get("max", ""))


def residual_text(when):
    """Describe the conditions that the enumerated values do not decide."""
    parts = []
    if "item_class_in" in when:
        parts.append("item_class in " + "|".join(when["item_class_in"]))
    for key in R.RANGE_KEYS:
        if key in when:
            parts.append("%s %s" % (key, _range_text(when[key])))
    if "temp_controlled" in when:
        parts.append("temp_controlled=%s" % str(when["temp_controlled"]).lower())
    return ", ".join(parts)


def rows(rs):
    """Return one row per combination. Rule text ends at the first unconditional rule."""
    v = rs.vocab
    out = []
    for combo in itertools.product(v["reason"], v["package"], v["lot_status"]):
        caught = []
        for rule in rs.rules:
            when = rule["when"]
            if R.never_matches(when):
                continue
            if any(k in when and c not in when[k] for k, c in zip(_ENUM, combo)):
                continue
            rest = residual_text(when)
            caught.append((rule["id"], rest))
            if not rest:
                break
        out.append({"reason": combo[0], "package": combo[1], "lot_status": combo[2],
                    "rules": ["%s if %s" % (i, t) if t else i for i, t in caught],
                    "default_only": len(caught) == 1 and caught[0][0] == "DEFAULT"})
    return out


def render(rs, fmt):
    data = rows(rs)
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(["reason", "package", "lot_status", "rules", "default_only"])
        for r in data:
            w.writerow([r["reason"], r["package"], r["lot_status"], " | ".join(r["rules"]),
                        str(r["default_only"]).lower()])
        return buf.getvalue()
    lines = ["coverage for %s %s: %d combinations" % (rs.name, rs.version, len(data))]
    for r in data:
        lines.append("%s / %s / %s  ->  %s%s" % (r["reason"], r["package"], r["lot_status"],
                                                "; ".join(r["rules"]),
                                                "  [DEFAULT only]" if r["default_only"] else ""))
    return "\n".join(lines) + "\n"
