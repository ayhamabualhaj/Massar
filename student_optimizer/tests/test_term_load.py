"""Term-load rules: whole-term limits and the scheduled and college shares."""
import unittest
from dataclasses import replace

from massar_data.testing import SETTINGS
from student_optimizer import parse_request, plan
from student_optimizer.core.load import load_limits, outside_suggestion, resolve_load
from student_optimizer.core.planner import _credit_rule
from test_planner import section, timetable


def profile(settings=None, **fields):
    return parse_request({"program_id": "CS", "previously_enrolled": [], **SETTINGS, **(settings or {}), **fields})


def shape(load):
    return load.term, load.scheduled, load.college, load.college_target, load.rule


class TermLoad(unittest.TestCase):
    def test_first_year_term_is_nine_to_twelve_with_six_college_hours(self):
        self.assertEqual(shape(load_limits("medium", completed=0)),
                         ((9, 12, 12), (3, 12, 6), (3, 9), True, "first_year"))
        self.assertEqual(load_limits("hard", completed=23).rule, "first_year")

    def test_regular_term_hours_follow_the_pace(self):
        # easy 9-12, medium 13-15, hard 16-18, each aiming at the top. At least 6 college hours,
        # aiming 3 below the term target to leave room for one university course.
        self.assertEqual(shape(load_limits("easy", completed=60)),
                         ((9, 12, 12), (6, 12, 9), (6, 12), True, "regular"))
        self.assertEqual(shape(load_limits("medium", completed=60)),
                         ((13, 15, 15), (6, 15, 12), (6, 15), True, "regular"))
        self.assertEqual(shape(load_limits("hard", completed=60)),
                         ((16, 18, 18), (6, 18, 15), (6, 18), True, "regular"))
        self.assertEqual(load_limits("easy", completed=60, remaining=40).rule, "regular")
        # Chosen university hours shrink the scheduled part; the college share stays.
        self.assertEqual(load_limits("medium", 60, outside=3).scheduled, (10, 12, 12))
        self.assertEqual(load_limits("medium", 60, outside=3).college, (6, 15))
        self.assertEqual(load_limits("medium", 60, outside=12).college, (3, 15))

    def test_the_level_does_not_change_first_year_or_final_term(self):
        for level in ("easy", "medium", "hard"):
            self.assertEqual(load_limits(level, completed=0).term, (9, 12, 12))
        self.assertEqual(load_limits("hard", 111, remaining=21).term, (9, 21, 21))

    def test_too_few_courses_for_the_level_says_so(self):
        hard = resolve_load(profile({"difficulty": "hard"}), completed=60)
        short = dict(status="ok", total_credits=9, enrollment=dict(university_hours_available=0))
        _credit_rule(short, hard)
        self.assertEqual(short["credit_rule"]["university_hours"], 0)
        self.assertIn("تكفي 9 ساعة فقط، أقل من الحد الأدنى 16", short["credit_rule"]["explanation"])
        full = dict(status="ok", total_credits=15, enrollment=dict(university_hours_available=9))
        _credit_rule(full, hard)
        self.assertEqual(full["credit_rule"]["university_hours"], 3)
        self.assertNotIn("تكفي", full["credit_rule"]["explanation"])
        self.assertIn("16–18", full["credit_rule"]["explanation"])

    def test_final_term_has_no_college_cap(self):
        self.assertIsNone(load_limits("medium", 111, remaining=21).college)

    def test_final_term_targets_every_remaining_hour(self):
        for level in ("medium", "hard"):
            self.assertEqual(load_limits(level, 111, remaining=21).term, (9, 21, 21))
        self.assertEqual(load_limits("medium", 120, remaining=6).term, (6, 6, 6))
        # Final term wins even if earned hours look like a first year.
        self.assertEqual(load_limits("medium", 0, remaining=12).rule, "final_term")

    def test_easy_final_term_takes_nine_to_twelve(self):
        self.assertEqual(load_limits("easy", 111, remaining=21).term, (9, 12, 12))
        self.assertEqual(load_limits("easy", 122, remaining=10).term, (9, 10, 10))
        self.assertEqual(load_limits("easy", 125, remaining=7).term, (7, 7, 7))

    def test_university_hours_take_their_share_of_the_term(self):
        self.assertEqual(load_limits("medium", 0, outside=3).scheduled, (6, 9, 9))
        self.assertEqual(load_limits("medium", 0, outside=6).scheduled, (3, 6, 6))
        self.assertEqual(load_limits("medium", 0, outside=6).college, (3, 9))
        self.assertEqual(load_limits("medium", 111, remaining=21, outside=6).scheduled,
                         (3, 15, 15))
        with self.assertRaises(ValueError):
            load_limits("medium", 0, outside=12)

    def test_suggested_university_hours_fill_the_term(self):
        first = resolve_load(profile(), completed=0)
        self.assertEqual([outside_suggestion(first, c) for c in (3, 6, 9, 12)], [9, 6, 3, 0])
        regular = resolve_load(profile(), completed=60)
        # Medium is 13-15: 13 scheduled hours already fit, and one more 3-hour course would pass 15.
        self.assertEqual([outside_suggestion(regular, c) for c in (9, 13, 15, 16, 18)],
                         [6, 0, 0, 0, 0])
        chosen = resolve_load(profile(outside_hours=3), completed=0)
        self.assertEqual(outside_suggestion(chosen, 9), 3)

    def test_resolve_uses_earned_hours_and_checks_target(self):
        req = resolve_load(profile(), completed=0)
        self.assertEqual((req.min_credits, req.max_credits, req.target_credits), (3, 12, 6))
        self.assertEqual((req.college_limits, req.college_target), ((3, 9), True))
        req = resolve_load(profile(remaining_hours=18), completed=114)
        self.assertEqual((req.min_credits, req.max_credits, req.target_credits), (9, 18, 18))
        req = resolve_load(profile({"target_credits": 12}, remaining_hours=21), completed=111)
        self.assertEqual(req.target_credits, 12)
        with self.assertRaisesRegex(ValueError, "3–9"):
            resolve_load(profile({"target_credits": 12}), completed=0)

    def test_first_year_retakes_a_failed_related_course(self):
        table = timetable(section("A", 1, 1, 500, 560), section("B", 1, 2, 500, 560),
                          section("R", 1, 3, 500, 560))
        table = replace(table, course_types={"R": "related"})
        def courses(history):
            result = plan(table, parse_request({"program_id": "T", "previously_enrolled": history, **SETTINGS}))
            return {s["code"] for s in result["options"][0]["sections"]}
        self.assertEqual(courses([]), {"A", "B"})  # A new student: related only when requested.
        self.assertEqual(courses([{"course_code": "R", "status": "failed"}]), {"A", "B", "R"})

    def test_explicit_limits_override_the_rules(self):
        req = profile({"credit_limits": {"min": 12, "max": 18}}, remaining_hours=21)
        self.assertIs(resolve_load(req, completed=111), req)
        # A withdrawal is recorded as "failed"; there is no separate status.
        withdrawn = [{"course_code": "0612112", "status": "withdrawn"}]
        for bad in (dict(remaining_hours=0), dict(outside_hours=-1),
                    dict(previously_enrolled=withdrawn)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                profile(**bad)
        with self.assertRaises(ValueError):
            profile({"credit_limits": {"min": 9, "max": 18}}, outside_hours=3)


if __name__ == "__main__":
    unittest.main()
