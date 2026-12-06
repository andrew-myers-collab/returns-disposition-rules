import json

from retdisp import coverage, lint
from retdisp.rules import load
from tests.common import DEFAULT, Base, doc, rule, sample

REL = {"lot_status_in": ["released"]}


class Lint(Base):
    def codes(self, rules, **kw):
        rs = load(self.rules_file(rules, **kw), strict=False)
        return [f.code for f in lint.run(rs)]

    def test_rul001_unknown_key(self):
        self.assertIn("RUL001", self.codes([rule("R-1", {"colour_in": ["x"]}, "SCRAP"), DEFAULT]))
        bad = dict(rule("R-1", {}, "SCRAP"), extra=1)
        self.assertIn("RUL001", self.codes([bad, DEFAULT]))

    def test_rul001_value_not_in_vocab(self):
        self.assertIn("RUL001", self.codes([rule("R-1", {"reason_in": ["LOST"]}, "SCRAP"), DEFAULT]))
        self.assertIn("RUL001", self.codes([rule("R-1", {}, "DISCARD"), DEFAULT]))

    def test_rul002_duplicate_id(self):
        self.assertIn("RUL002", self.codes([rule("R-1", {"package_in": ["sealed"]}, "SCRAP"),
                                           rule("R-1", {"package_in": ["opened"]}, "SCRAP"), DEFAULT]))

    def test_rul003_default_problems(self):
        r1 = rule("R-1", {"package_in": ["sealed"]}, "SCRAP")
        self.assertIn("RUL003", self.codes([r1]))                       # missing
        self.assertIn("RUL003", self.codes([DEFAULT, r1]))              # not last
        self.assertIn("RUL003", self.codes([rule("DEFAULT", {"package_in": ["sealed"]}, "SCRAP")]))

    def test_rul004_shadowed_rule(self):
        rules = [rule("R-1", {"package_in": ["sealed", "opened"]}, "SCRAP"),
                 rule("R-2", {"package_in": ["sealed"], "age_days": {"max": 5}}, "REWORK"), DEFAULT]
        rs = load(self.rules_file(rules), strict=False)
        msgs = [f.message for f in lint.run(rs) if f.code == "RUL004"]
        self.assertEqual(msgs, ["R-2 is shadowed by R-1"])

    def test_shadow_stays_quiet_when_b_is_not_inside_a(self):
        for a, b in (({"package_in": ["sealed"]}, {"package_in": ["sealed", "opened"]}),
                     ({"age_days": {"max": 30}}, {"age_days": {"max": 45}}),
                     ({"age_days": {"max": 30}}, {"package_in": ["sealed"]}),  # B lacks A's key
                     ({"age_days": {"min": 5}}, {"age_days": {"min": 1, "max": 9}})):
            rules = [rule("R-1", a, "SCRAP"), rule("R-2", b, "REWORK"), DEFAULT]
            self.assertNotIn("RUL004", self.codes(rules), (a, b))

    def test_rul005_unsafe_restock(self):
        self.assertIn("RUL005", self.codes([rule("R-1", {"package_in": ["sealed"]}, "RESTOCK"), DEFAULT]))
        both = {"lot_status_in": ["released", "on_hold"]}
        self.assertIn("RUL005", self.codes([rule("R-1", both, "RESTOCK"), DEFAULT]))
        self.assertNotIn("RUL005", self.codes([rule("R-1", REL, "RESTOCK"), DEFAULT]))

    def test_rul006_range_and_never_match(self):
        found = self.codes([rule("R-1", {"age_days": {"min": 9, "max": 3}}, "SCRAP"), DEFAULT])
        self.assertIn("RUL006", found)
        self.assertIn("RUL006", self.codes([rule("R-1", {"reason_in": []}, "SCRAP"), DEFAULT]))
        self.assertIn("RUL006", self.codes([rule("R-1", {"temp_controlled": True,
                                                         "item_class_in": ["standard"]}, "SCRAP"), DEFAULT]))

    def test_rul007_default_only_combination(self):
        rs = load(self.rules_file([rule("R-1", {"package_in": ["sealed"]}, "SCRAP"), DEFAULT]), strict=False)
        found = [f for f in lint.run(rs) if f.code == "RUL007"]
        self.assertEqual(len(found), 20 + 1)  # 30 combinations: 20 listed plus a count line
        self.assertEqual(found[-1].message, "10 more combinations reach only DEFAULT")
        self.assertEqual({f.severity for f in found}, {"info"})

    def test_clean_v1_has_no_error(self):
        code, out, _ = self.run_cli("lint", "--rules", sample("rules_v1.json"))
        self.assertEqual(code, 0)
        self.assertNotIn(" error ", out)

    def test_rules_bad_has_the_planted_findings(self):
        code, out, _ = self.run_cli("lint", "--rules", sample("rules_bad.json"), "--format", "json")
        codes = {f["code"] for f in json.loads(out)["findings"]}
        self.assertEqual(code, 1)
        self.assertTrue({"RUL002", "RUL003", "RUL004", "RUL005"} <= codes)


class CoverageAndExplain(Base):
    def test_combination_count_is_product_of_vocab_sizes(self):
        rs = load(sample("rules_v1.json"))
        self.assertEqual(len(coverage.rows(rs)), 5 * 3 * 3)

    def test_default_only_rows(self):
        rs = load(sample("rules_v1.json"))
        only = [(r["reason"], r["package"], r["lot_status"]) for r in coverage.rows(rs) if r["default_only"]]
        self.assertEqual(only, [("NOT_NEEDED", "opened", "released")])

    def test_coverage_shows_ranges_and_csv(self):
        code, out, _ = self.run_cli("coverage", "--rules", sample("rules_v1.json"))
        self.assertEqual(code, 0)
        self.assertIn("R-060 if age_days [..30], shelf_life_days [180..]", out)
        code, out, _ = self.run_cli("coverage", "--rules", sample("rules_v1.json"), "--format", "csv")
        self.assertEqual(out.splitlines()[0], "reason,package,lot_status,rules,default_only")
        self.assertEqual(len(out.splitlines()), 46)

    def test_explain_shows_first_failed_condition(self):
        rules = [rule("R-1", {"package_in": ["opened"], "age_days": {"max": 30}}, "SCRAP"),
                 rule("R-2", {"package_in": ["sealed"], "age_days": {"max": 5}}, "REWORK"),
                 rule("R-3", {"package_in": ["sealed"], "age_days": {"max": 30}}, "SCRAP"), DEFAULT]
        returns, lots = self.small_inputs()
        code, out, _ = self.run_cli("decide", "--rules", self.rules_file(rules), "--returns", returns,
                                    "--lots", lots, "--as-of", "2026-11-30", "--explain", "RET-1:1")
        self.assertEqual(code, 0)
        trace = out[out.index("explain RET-1:1"):]
        self.assertIn("no: package_in fails (value sealed)", trace)
        self.assertIn("no: age_days fails (value 10)", trace)
        self.assertIn("match -> SCRAP", trace)
        self.assertNotIn("DEFAULT", trace)  # the trace stops at the deciding rule

    def test_explain_of_unknown_line_exits_2(self):
        returns, lots = self.small_inputs()
        code, _, err = self.run_cli("decide", "--rules", sample("rules_v1.json"), "--returns", returns,
                                    "--lots", lots, "--as-of", "2026-11-30", "--explain", "RET-9:9")
        self.assertEqual(code, 2)
        self.assertIn("not found", err)


class Diff(Base):
    ARGS = ("--returns", sample("returns.csv"), "--lots", sample("lots.csv"), "--as-of", "2026-11-30")

    def test_no_change_on_same_file(self):
        code, out, _ = self.run_cli("diff", "--old", sample("rules_v1.json"), "--new",
                                    sample("rules_v1.json"), *self.ARGS)
        self.assertEqual(code, 0)
        self.assertIn("changed disposition: 0", out)

    def test_v1_to_v2_changes_are_listed(self):
        code, out, _ = self.run_cli("diff", "--old", sample("rules_v1.json"), "--new",
                                    sample("rules_v2.json"), *self.ARGS, "--format", "json")
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertTrue(data["changed_disposition"])
        self.assertTrue(all(e["old_disposition"] != e["new_disposition"] for e in data["changed_disposition"]))

    def test_pair_counts(self):
        _, out, _ = self.run_cli("diff", "--old", sample("rules_v1.json"), "--new",
                                 sample("rules_v2.json"), *self.ARGS, "--format", "json")
        data = json.loads(out)
        self.assertEqual(sum(data["pairs"].values()), len(data["changed_disposition"]))
        self.assertEqual(data["pairs"], {"QUARANTINE -> RESTOCK": 4, "QUARANTINE -> REWORK": 4})

    def test_rule_only_change_is_reported(self):
        a = [rule("R-1", {"package_in": ["sealed"]}, "SCRAP"), DEFAULT]
        b = [rule("R-9", {"package_in": ["sealed"]}, "SCRAP"), DEFAULT]
        returns, lots = self.small_inputs()
        code, out, _ = self.run_cli("diff", "--old", self.rules_file(a, "a.json"), "--new",
                                    self.rules_file(b, "b.json"), "--returns", returns, "--lots", lots,
                                    "--as-of", "2026-11-30", "--format", "json")
        data = json.loads(out)
        self.assertEqual((code, len(data["changed_disposition"]), len(data["changed_rule_only"])), (1, 0, 1))
