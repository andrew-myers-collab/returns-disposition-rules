"""Command line entry for retdisp."""
import argparse
import sys

from . import coverage, diff, engine, lint, report
from .data import DataError, load_lots, load_returns, parse_date
from .rules import RuleFileError, load


def _as_of(text):
    d = parse_date(text)
    if d is None:
        raise argparse.ArgumentTypeError("as-of must be a valid YYYY-MM-DD date")
    return d


def _parser():
    p = argparse.ArgumentParser(prog="retdisp", description="Decide return dispositions from a rule file.")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("decide", help="decide a batch of return lines")
    d.add_argument("--rules", required=True)
    d.add_argument("--returns", required=True)
    d.add_argument("--lots", required=True)
    d.add_argument("--as-of", required=True, type=_as_of)
    d.add_argument("--out")
    d.add_argument("--format", choices=("text", "json", "csv"), default="text")
    d.add_argument("--explain", metavar="RETURN_ID:LINE")
    li = sub.add_parser("lint", help="check a rule file")
    li.add_argument("--rules", required=True)
    li.add_argument("--format", choices=("text", "json"), default="text")
    c = sub.add_parser("coverage", help="list rule coverage")
    c.add_argument("--rules", required=True)
    c.add_argument("--format", choices=("text", "csv"), default="text")
    f = sub.add_parser("diff", help="compare two rule files")
    f.add_argument("--old", required=True)
    f.add_argument("--new", required=True)
    f.add_argument("--returns", required=True)
    f.add_argument("--lots", required=True)
    f.add_argument("--as-of", required=True, type=_as_of)
    f.add_argument("--format", choices=("text", "json"), default="text")
    return p


def _decide(a):
    rs = load(a.rules)
    decisions = engine.decide(rs, load_returns(a.returns), load_lots(a.lots), a.as_of)
    explain_lines = None
    if a.explain:
        rid, _, line = a.explain.rpartition(":")
        found = [d for d in decisions if d.return_id == rid and d.line == line]
        if not found:
            raise DataError("explain: line %s not found in returns" % a.explain)
        explain_lines = engine.explain(rs, found[0])
    if a.out:
        try:
            with open(a.out, "w", newline="", encoding="utf-8") as f:
                f.write(report.to_csv(rs, decisions))
        except OSError as e:
            raise DataError("cannot write %s: %s" % (a.out, e.strerror or e))
    if a.format == "csv" and explain_lines:
        print("\n".join(explain_lines), file=sys.stderr)  # keep CSV on stdout clean
        explain_lines = None
    sys.stdout.write(report.render(rs, decisions, a.format, a.as_of, explain_lines))
    return 1 if any(d.is_sys for d in decisions) else 0


def _diff(a):
    old, new = load(a.old), load(a.new)
    result = diff.compare(old, new, load_returns(a.returns), load_lots(a.lots), a.as_of)
    sys.stdout.write(diff.render(old, new, result, a.format))
    return 1 if result["changed_disposition"] or result["changed_rule_only"] else 0


def main(argv=None):
    a = _parser().parse_args(argv)  # argparse exits with 2 on a usage error
    try:
        if a.cmd == "decide":
            return _decide(a)
        if a.cmd == "diff":
            return _diff(a)
        rs = load(a.rules, strict=False)
        if a.cmd == "lint":
            found = lint.run(rs)
            sys.stdout.write(lint.render(rs, found, a.format))
            return 1 if any(f.severity == "error" for f in found) else 0
        load(a.rules)  # coverage needs a sound rule file
        sys.stdout.write(coverage.render(rs, a.format))
        return 0
    except (RuleFileError, DataError) as e:
        print("error: %s" % e, file=sys.stderr)
        return 2
