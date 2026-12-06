"""Compare the decisions of two rule files on the same returns."""
import json
from collections import Counter

from . import engine


def compare(old_rs, new_rs, returns, lots, as_of):
    """Return changed lines, rule-only changes and pair counts."""
    old = engine.decide(old_rs, returns, lots, as_of)
    new = engine.decide(new_rs, returns, lots, as_of)
    new_by_key = {(d.return_id, d.line): d for d in new}
    changed, rule_only = [], []
    for o in old:
        n = new_by_key[(o.return_id, o.line)]
        entry = {"return_id": o.return_id, "line": o.line, "item": o.item,
                 "old_disposition": o.disposition, "new_disposition": n.disposition,
                 "old_rule": o.rule_id, "new_rule": n.rule_id}
        if o.disposition != n.disposition:
            changed.append(entry)
        elif o.rule_id != n.rule_id:
            rule_only.append(entry)
    pairs = Counter("%s -> %s" % (e["old_disposition"], e["new_disposition"]) for e in changed)
    return {"changed_disposition": changed, "changed_rule_only": rule_only, "pairs": dict(pairs)}


def render(old_rs, new_rs, result, fmt):
    ident = lambda rs: {"rule_set": rs.name, "version": rs.version, "rules_sha256": rs.sha256}
    if fmt == "json":
        out = dict(result, old=ident(old_rs), new=ident(new_rs))
        return json.dumps(out, sort_keys=True, indent=2) + "\n"
    lines = ["old: %s %s %s" % (old_rs.name, old_rs.version, old_rs.sha256),
             "new: %s %s %s" % (new_rs.name, new_rs.version, new_rs.sha256),
             "changed disposition: %d" % len(result["changed_disposition"])]
    for e in result["changed_disposition"]:
        lines.append("  %s:%s  %s  %s -> %s  rule %s -> %s" % (
            e["return_id"], e["line"], e["item"], e["old_disposition"], e["new_disposition"],
            e["old_rule"], e["new_rule"]))
    lines.append("changed rule only: %d" % len(result["changed_rule_only"]))
    for e in result["changed_rule_only"]:
        lines.append("  %s:%s  %s  %s  rule %s -> %s" % (
            e["return_id"], e["line"], e["item"], e["old_disposition"], e["old_rule"], e["new_rule"]))
    lines.append("disposition pairs:")
    for pair in sorted(result["pairs"]):
        lines.append("  %s  %d" % (pair, result["pairs"][pair]))
    return "\n".join(lines) + "\n"
