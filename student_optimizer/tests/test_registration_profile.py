"""One-click planning from registration eligibility and optional settings."""
import unittest

from test_planner import section, timetable
from test_review_fixes import with_activity

from student_optimizer import parse_request, plan
from student_optimizer.core.checker import verify


class RegistrationProfile(unittest.TestCase):
    def setUp(self):
        self.table = timetable(section("A", 1, 1, 540, 600), section("B", 1, 1, 540, 600),
                               section("C", 1, 2, 540, 600), section("D", 1, 3, 540, 600))
        self.row = dict(eligible_courses=["A", "B", "C", "OFF"], previously_enrolled=["C", "D"])
        self.settings = dict(credit_limits={"min": 3, "max": 9})

    def test_automatic_target_and_eligible_retake(self):
        result = plan(self.table, parse_request(self.row, self.settings))
        schedule, = result["options"]
        selected = {s["code"] for s in schedule["sections"]}
        self.assertEqual(result["total_credits"], 6)
        self.assertIn("C", selected)
        self.assertIn(selected, [{"C", "A"}, {"C", "B"}])
        info = result["enrollment"]
        self.assertEqual(info["previously_enrolled"], ["C", "D"])
        self.assertEqual(info["eligible_courses"], ["A", "B", "C", "OFF"])
        self.assertEqual(info["offered_eligible_courses"], ["A", "B", "C"])

    def test_settings_pin_a_course_and_automatically_fill_term(self):
        req = parse_request(self.row, dict(self.settings, requested_courses=["B"]))
        result = plan(self.table, req)
        self.assertEqual([s["code"] for s in result["options"][0]["sections"]], ["B", "C"])
        for invalid in [("A", "C"), ("B", "D"), ("B", "B")]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                verify(self.table, req, [self.table.sections[c][0] for c in invalid])

    def test_preferences_choose_between_courses_and_target_is_soft(self):
        cfg = dict(self.settings, target_credits=8,
                   preferences=[dict(kind="days_off", days=[2])])
        result = plan(self.table, parse_request(dict(eligible_courses=list("ABCD")), cfg))
        self.assertEqual(result["total_credits"], 9)
        cfg["target_credits"] = 6
        schedule, = plan(self.table, parse_request(dict(eligible_courses=list("ABCD")), cfg))[
            "options"]
        self.assertNotIn("C", [s["code"] for s in schedule["sections"]])

    def test_conflicting_ineligible_and_unoffered_pins(self):
        cfg = dict(self.settings, requested_courses=["A", "B", "C"])
        conflict = plan(self.table, parse_request(self.row, cfg))["conflict"]
        self.assertEqual(set(conflict["courses"]), {"A", "B"})
        self.assertIn("تتداخل", conflict["explanation"])
        cfg["requested_courses"] = ["D"]
        with self.assertRaisesRegex(ValueError, "D"):
            parse_request(self.row, cfg)
        cfg["requested_courses"] = ["OFF"]
        self.assertEqual(plan(self.table, parse_request(self.row, cfg))["conflict"]["courses"],
                         ["OFF"])

    def test_under_minimum_empty_pool_and_invalid_target(self):
        # A and B meet at the same time: only 3 hours fit, under the minimum of 6.
        result = plan(self.table, parse_request(dict(self.row, eligible_courses=["A", "B"])))
        self.assertEqual(result["options"], [])
        self.assertIn("6–15", result["conflict"]["explanation"])
        req = parse_request(dict(eligible_courses=[]), dict(credit_limits=dict(min=0, max=18)))
        self.assertEqual(plan(self.table, req)["status"], "infeasible")
        with self.assertRaises(ValueError):
            parse_request(self.row, dict(self.settings, target_credits=12))

    def test_pinning_training_always_gives_a_standalone_term(self):
        with_activity(self.table, "FT", "field_training")
        req = parse_request(dict(eligible_courses=["FT", "A"]), dict(requested_courses=["FT"]))
        schedule, = plan(self.table, req)["options"]
        self.assertEqual([s["code"] for s in schedule["sections"]], ["FT"])
