"""Shared helpers for the tests."""
import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from datetime import date

from retdisp import cli, engine
from retdisp.rules import load

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.path.join(ROOT, "samples")
AS_OF = date(2026, 11, 30)
VOCAB = {
    "reason": ["DAMAGED_IN_TRANSIT", "WRONG_ITEM", "NOT_NEEDED", "DEFECT_CLAIM", "EXPIRED"],
    "package": ["sealed", "opened", "damaged"],
    "lot_status": ["released", "on_hold", "recalled"],
    "item_class": ["standard", "fragile", "temp_controlled"],
}
GUARD = {"lot_status_in": ["on_hold", "recalled"]}
HEADER = "return_id,line,item,item_class,reason,package,lot,qty,unit_value,ship_date,received_date\n"


def sample(name):
    return os.path.join(SAMPLES, name)


def rule(rid, when, then, note=""):
    return {"id": rid, "note": note, "when": when, "then": then}


DEFAULT = rule("DEFAULT", {}, "QUARANTINE", "hold")


def doc(rules, guard=GUARD, vocab=VOCAB):
    return {"rule_set": "t", "version": "1", "vocab": vocab, "never_restock_when": guard, "rules": rules}


def row(**kw):
    base = {"return_id": "RET-1", "line": "1", "item": "DEMO-1", "item_class": "standard",
            "reason": "NOT_NEEDED", "package": "sealed", "lot": "LOT-1", "qty": "2",
            "unit_value": "10.00", "ship_date": "2026-10-01", "received_date": "2026-10-11"}
    base.update(kw)
    return base


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def path(self, name):
        return os.path.join(self.tmp, name)

    def write(self, name, text):
        with open(self.path(name), "w", newline="", encoding="utf-8") as f:
            f.write(text)
        return self.path(name)

    def rules_file(self, rules, name="r.json", **kw):
        return self.write(name, json.dumps(doc(rules, **kw)))

    def rs(self, rules, **kw):
        return load(self.rules_file(rules, **kw))

    def decide(self, rules, status="released", expiry="2027-12-31", guard=GUARD, **kw):
        rs = self.rs(rules, guard=guard)
        lots = {("LOT-1", "DEMO-1"): (status, expiry)}
        return engine.decide(rs, [row(**kw)], lots, AS_OF)[0]

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main(list(argv))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()

    def small_inputs(self, rows=None):
        returns = self.write("ret.csv", HEADER + "".join(
            ",".join(r) + "\n" for r in (rows or [list(row().values())])))
        lots = self.write("lots.csv", "lot,item,status,expiry_date\nLOT-1,DEMO-1,released,2027-12-31\n")
        return returns, lots
