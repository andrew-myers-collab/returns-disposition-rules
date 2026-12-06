import os
from decimal import Decimal

from retdisp import engine, report
from retdisp import rules as R
from retdisp.data import parse_date
from tests.common import AS_OF, DEFAULT, HEADER, Base, row, rule

F = {"reason": "WRONG_ITEM", "package": "opened", "lot_status": "released", "item_class": "fragile",
     "age_days": 30, "shelf_life_days": 100, "temp_controlled": False}


class RuleMatching(Base):
    def test_list_conditions_true_and_false(self):
        for key, hit, miss in (("reason_in", "WRONG_ITEM", "EXPIRED"), ("package_in", "opened", "sealed"),
                               ("lot_status_in", "released", "on_hold"),
                               ("item_class_in", "fragile", "standard")):
            self.assertTrue(R.holds(key, [hit], F), key)
            self.assertFalse(R.holds(key, [miss], F), key)

    def test_range_is_inclusive(self):
        for key in ("age_days", "shelf_life_days"):
            v = F[key]
            self.assertTrue(R.holds(key, {"min": v, "max": v}, F))
            self.assertFalse(R.holds(key, {"min": v + 1}, F))
            self.assertFalse(R.holds(key, {"max": v - 1}, F))

    def test_absent_side_of_range(self):
        self.assertTrue(R.holds("age_days", {"min": 0}, F))
        self.assertTrue(R.holds("age_days", {"max": 999}, F))
        self.assertTrue(R.holds("age_days", {}, F))

    def test_temp_controlled_true_and_false(self):
        self.assertTrue(R.holds("temp_controlled", False, F))
        self.assertFalse(R.holds("temp_controlled", True, F))

    def test_list_is_or(self):
        self.assertTrue(R.holds("reason_in", ["EXPIRED", "WRONG_ITEM"], F))

    def test_conditions_in_one_rule_are_and(self):
        rules = [rule("R-1", {"reason_in": ["NOT_NEEDED"], "package_in": ["opened"]}, "SCRAP"), DEFAULT]
        self.assertEqual(self.decide(rules, package="sealed").rule_id, "DEFAULT")
        self.assertEqual(self.decide(rules, package="opened").rule_id, "R-1")

    def test_first_match_wins(self):
        rules = [rule("R-1", {"package_in": ["sealed"]}, "SCRAP"),
                 rule("R-2", {"package_in": ["sealed"]}, "REWORK"), DEFAULT]
        d = self.decide(rules)
        self.assertEqual((d.rule_id, d.disposition), ("R-1", "SCRAP"))

    def test_default_is_reached(self):
        d = self.decide([rule("R-1", {"package_in": ["damaged"]}, "SCRAP"), DEFAULT])
        self.assertEqual((d.rule_id, d.disposition), ("DEFAULT", "QUARANTINE"))

    def test_facts_text_lists_tested_facts_sorted(self):
        rules = [rule("R-1", {"reason_in": ["NOT_NEEDED"], "age_days": {"max": 30}}, "REWORK"), DEFAULT]
        self.assertEqual(self.decide(rules).facts, "age_days=10;reason=NOT_NEEDED")

    def test_unknown_condition_key_is_refused_at_load(self):
        with self.assertRaises(R.RuleFileError):
            self.rs([rule("R-1", {"colour_in": ["red"]}, "SCRAP"), DEFAULT])


class FactsAndData(Base):
    def test_age_days(self):
        self.assertEqual(self.decide([DEFAULT]).age_days, 10)

    def test_shelf_life_is_negative_after_expiry(self):
        self.assertEqual(self.decide([DEFAULT], expiry="2026-11-20").shelf_life_days, -10)

    def test_join_on_lot_and_item(self):
        rs = self.rs([DEFAULT])
        lots = {("LOT-1", "DEMO-2"): ("released", "2027-12-31")}  # same lot, other item
        d = engine.decide(rs, [row()], lots, AS_OF)[0]
        self.assertEqual(d.rule_id, "SYS-NOLOT")

    def test_missing_column_exits_2(self):
        bad = self.write("bad.csv", "return_id,line\nRET-1,1\n")
        _, lots = self.small_inputs()
        rules = self.rules_file([DEFAULT])
        code, _, err = self.run_cli("decide", "--rules", rules, "--returns", bad, "--lots", lots,
                                    "--as-of", "2026-11-30")
        self.assertEqual(code, 2)
        self.assertIn("missing column", err)

    def test_value_sum_uses_decimal(self):
        rows = [row(return_id="RET-%d" % i, qty="3", unit_value="0.10") for i in range(1, 4)]
        rs = self.rs([DEFAULT])
        lots = {("LOT-1", "DEMO-1"): ("released", "2027-12-31")}
        dec = engine.decide(rs, rows, lots, AS_OF)
        self.assertIsInstance(dec[0].value, Decimal)
        self.assertEqual(report.summarize(rs, dec)["by_disposition"]["QUARANTINE"],
                         {"count": 3, "value": "0.90"})

    def test_temp_controlled_is_derived_from_item_class(self):
        rules = [rule("R-1", {"temp_controlled": True}, "SCRAP"), DEFAULT]
        self.assertEqual(self.decide(rules, item_class="temp_controlled").rule_id, "R-1")
        self.assertEqual(self.decide(rules, item_class="standard").rule_id, "DEFAULT")

    def test_parse_date_accepts_only_iso_day_format(self):
        self.assertIsNotNone(parse_date("2026-02-28"))
        for bad in ("2026-02-30", "20261001", "2026-1-1", "", "10/01/2026"):
            self.assertIsNone(parse_date(bad), bad)


class SystemDecisions(Base):
    RESTOCK = [rule("R-1", {"package_in": ["sealed"]}, "RESTOCK"), DEFAULT]

    def test_sys_nolot(self):
        rs = self.rs([DEFAULT])
        d = engine.decide(rs, [row()], {}, AS_OF)[0]
        self.assertEqual((d.rule_id, d.disposition), ("SYS-NOLOT", "QUARANTINE"))

    def test_sys_baddata_date_order(self):
        d = self.decide(self.RESTOCK, ship_date="2026-10-11", received_date="2026-10-01")
        self.assertEqual((d.rule_id, d.disposition), ("SYS-BADDATA", "QUARANTINE"))
        self.assertIn("received_before_ship", d.facts)

    def test_sys_baddata_vocab_dates_and_qty(self):
        for field, value in (("reason", "LOST"), ("package", "crushed"), ("ship_date", ""),
                             ("received_date", "2026-13-01"), ("qty", "0"), ("qty", "2.5"), ("qty", "-1")):
            d = self.decide(self.RESTOCK, **{field: value})
            self.assertEqual(d.rule_id, "SYS-BADDATA", (field, value))
            self.assertEqual(d.disposition, "QUARANTINE")

    def test_sys_guard_records_blocked_rule(self):
        d = self.decide(self.RESTOCK, status="on_hold")
        self.assertEqual((d.rule_id, d.disposition), ("SYS-GUARD", "QUARANTINE"))
        self.assertIn("blocked_rule=R-1", d.facts)

    def test_guard_cannot_be_overridden_by_rule_order(self):
        rules = [rule("R-1", {"lot_status_in": ["recalled"]}, "RESTOCK"), DEFAULT]
        self.assertEqual(self.decide(rules, status="recalled").rule_id, "SYS-GUARD")

    def test_sample_lines_never_restock_a_guarded_lot(self):
        from retdisp.data import load_lots, load_returns
        from retdisp.rules import load
        lots = load_lots(os.path.join(os.path.dirname(__file__), "..", "samples", "lots.csv"))
        returns = load_returns(os.path.join(os.path.dirname(__file__), "..", "samples", "returns.csv"))
        guarded = 0
        for name in ("rules_v1.json", "rules_v2.json", "rules_guard.json"):
            rs = load(os.path.join(os.path.dirname(__file__), "..", "samples", name))
            for d in engine.decide(rs, returns, lots, AS_OF):
                status = lots.get((d.lot, d.item), ("",))[0]
                if status in rs.guard_status:
                    guarded += 1
                    self.assertNotEqual(d.disposition, "RESTOCK", (name, d.return_id, d.line))
        self.assertGreater(guarded, 0)

    def test_planted_sample_lines_give_expected_system_codes(self):
        from retdisp.data import load_lots, load_returns
        from retdisp.rules import load
        base = os.path.join(os.path.dirname(__file__), "..", "samples")
        lots = load_lots(os.path.join(base, "lots.csv"))
        returns = load_returns(os.path.join(base, "returns.csv"))
        codes = [d.rule_id for d in engine.decide(load(os.path.join(base, "rules_v1.json")), returns, lots, AS_OF)
                 if d.is_sys]
        self.assertEqual(sorted(codes), ["SYS-BADDATA", "SYS-BADDATA", "SYS-NOLOT"])
        guard_codes = [d.rule_id for d in engine.decide(load(os.path.join(base, "rules_guard.json")),
                                                        returns, lots, AS_OF) if d.is_sys]
        self.assertIn("SYS-GUARD", guard_codes)


class DuplicateLine(Base):
    def test_duplicate_return_line_is_baddata(self):
        rs = self.rs([DEFAULT])
        lots = {("LOT-1", "DEMO-1"): ("released", "2027-12-31")}
        dec = engine.decide(rs, [row(), row()], lots, AS_OF)
        self.assertEqual([d.rule_id for d in dec], ["DEFAULT", "SYS-BADDATA"])
        self.assertTrue(HEADER.startswith("return_id"))
