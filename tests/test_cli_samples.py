import csv
import hashlib
import json

from retdisp import engine, report
from retdisp.data import load_lots, load_returns
from retdisp.rules import load
from tests.common import AS_OF, Base, sample

ARGS = ("--returns", sample("returns.csv"), "--lots", sample("lots.csv"), "--as-of", "2026-11-30")


def _sorted_keys(pairs):
    keys = [k for k, _ in pairs]
    assert keys == sorted(keys), keys
    return dict(pairs)


class Cli(Base):
    def test_exit_0_when_no_system_decision(self):
        returns, lots = self.small_inputs()
        code, out, _ = self.run_cli("decide", "--rules", sample("rules_v1.json"), "--returns", returns,
                                    "--lots", lots, "--as-of", "2026-11-30")
        self.assertEqual(code, 0)
        self.assertIn("system decisions: none", out)

    def test_exit_1_when_system_decision_exists(self):
        code, out, _ = self.run_cli("decide", "--rules", sample("rules_v1.json"), *ARGS)
        self.assertEqual(code, 1)
        self.assertIn("system decisions: SYS-NOLOT 1, SYS-BADDATA 2", out)
        self.assertIn("rule set demo-returns  version 1.2  sha256 ", out)

    def test_exit_2_on_usage_rule_file_and_missing_file(self):
        self.assertEqual(self.run_cli("decide")[0], 2)
        self.assertEqual(self.run_cli("decide", "--rules", sample("rules_v1.json"), *ARGS[:4],
                                      "--as-of", "2026-02-30")[0], 2)
        self.assertEqual(self.run_cli("decide", "--rules", self.path("nope.json"), *ARGS)[0], 2)
        self.assertEqual(self.run_cli("lint", "--rules", self.path("nope.json"))[0], 2)
        broken = self.write("broken.json", "{not json")
        self.assertEqual(self.run_cli("decide", "--rules", broken, *ARGS)[0], 2)
        self.assertEqual(self.run_cli("decide", "--rules", sample("rules_bad.json"), *ARGS)[0], 2)

    def test_text_line_format(self):
        _, out, _ = self.run_cli("decide", "--rules", sample("rules_v1.json"), *ARGS)
        self.assertIn("RET-0005:1  DEMO-1002  QUARANTINE  rule R-040 (lot on hold)  value 289.00", out)

    def test_json_parses_with_sorted_keys(self):
        _, out, _ = self.run_cli("decide", "--rules", sample("rules_v1.json"), *ARGS, "--format", "json")
        data = json.loads(out, object_pairs_hook=_sorted_keys)
        self.assertEqual(len(data["decisions"]), 60)

    def test_csv_has_the_documented_header_and_out_file(self):
        out_file = self.path("dec.csv")
        _, out, _ = self.run_cli("decide", "--rules", sample("rules_v1.json"), *ARGS,
                                 "--format", "csv", "--out", out_file)
        header = ("return_id,line,item,lot,disposition,rule_id,rule_set,rule_version,rules_sha256,"
                  "age_days,shelf_life_days,facts,qty,value")
        self.assertEqual(out.splitlines()[0], header)
        with open(out_file, newline="", encoding="utf-8") as f:
            self.assertEqual(f.read(), out)

    def test_same_input_gives_identical_bytes(self):
        a, b = self.path("a.csv"), self.path("b.csv")
        for target in (a, b):
            self.run_cli("decide", "--rules", sample("rules_v1.json"), *ARGS, "--out", target)
        with open(a, "rb") as fa, open(b, "rb") as fb:
            self.assertEqual(fa.read(), fb.read())

    def test_rules_sha256_matches_hashlib_and_every_row_has_rule_and_hash(self):
        with open(sample("rules_v1.json"), "rb") as f:
            want = hashlib.sha256(f.read()).hexdigest()
        _, out, _ = self.run_cli("decide", "--rules", sample("rules_v1.json"), *ARGS, "--format", "csv")
        rows = list(csv.DictReader(out.splitlines()))
        self.assertEqual(len(rows), 60)
        for r in rows:
            self.assertEqual(r["rules_sha256"], want)
            self.assertTrue(r["rule_id"])


class Samples(Base):
    def test_v1_decisions_equal_expected_file(self):
        rs = load(sample("rules_v1.json"))
        dec = engine.decide(rs, load_returns(sample("returns.csv")), load_lots(sample("lots.csv")), AS_OF)
        got = list(csv.reader(report.to_csv(rs, dec).splitlines()))
        with open(sample("expected_v1.csv"), newline="", encoding="utf-8") as f:
            want = list(csv.reader(f))
        # Compare every column except the hash; check the hash against the file itself.
        sha_col = want[0].index("rules_sha256")
        strip = lambda rows: [r[:sha_col] + r[sha_col + 1:] for r in rows]
        self.assertEqual(strip(got), strip(want))
        self.assertTrue(all(r[sha_col] == rs.sha256 for r in got[1:]))
