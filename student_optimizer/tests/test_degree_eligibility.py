"""Registration decisions against the actual five degree plans."""
import json
import unittest
from dataclasses import replace
from pathlib import Path

from test_io import reference_table

from massar_data.testing import SETTINGS
from student_optimizer import parse_request, plan
from student_optimizer.core.checker import verify
from student_optimizer.core.eligibility import assess

# Two fixed students for these tests, so they do not change when the students in massar_data do.
STUDENTS = Path(__file__).parent / "students"


def record(program="CS", passed=(), **fields):
    """A student of the program who passed these courses, with any earlier attempts after them."""
    attempts = [{"course_code": c, "status": "passed"} for c in passed]
    attempts += fields.pop("previously_enrolled", [])
    return parse_request(dict(program_id=program, previously_enrolled=attempts,
                              **{**SETTINGS, "credit_limits": {"min": 0, "max": 18}, **fields}))


class DegreeEligibility(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table = reference_table()

    def test_hours_left_come_from_the_plan_without_remaining_hours(self):
        # The database sends no remaining_hours: the planner works them out from the plan.
        req = parse_request({"program_id": "CS", "previously_enrolled": [], **SETTINGS})
        done = assess(self.table, req).completed_hours
        regular = plan(self.table, req)["credit_rule"]
        self.assertEqual(regular["rule"], "first_year")
        near_the_end = replace(self.table, plan_hours={"CS": done + 12})
        rule = plan(near_the_end, req)["credit_rule"]
        self.assertEqual((rule["rule"], rule["remaining_hours"]), ("final_term", 12))
        self.assertEqual(rule["term"], dict(min=9, max=12, target=12))

    def test_program_specific_rules_for_shared_lab(self):
        for major in ("CS", "AI", "CYBER", "CIS", "SE"):
            with self.subTest(major=major):
                eligibility = assess(self.table, record(major, ["0612117"]))
                self.assertEqual("0612118" in eligibility.eligible, major == "CS")

    def test_completed_courses_hours_and_repeated_attempts(self):
        req = record(previously_enrolled=[
            {"course_code": "0612112", "status": "failed"},
            {"course_code": "0612112", "status": "passed"},
            {"course_code": "0202099", "status": "passed"},
            {"course_code": "0303106", "status": "failed"},
            {"course_code": "0612102", "status": "unknown"}])
        info = assess(self.table, req)
        self.assertEqual(info.completed_hours, 3)
        self.assertNotIn("0612112", info.eligible)
        self.assertIn("0612117", info.eligible)
        # Zero-credit university prerequisite passed; English for IT has sections outside IT.
        self.assertIn("0202100", info.offered)
        self.assertNotIn("0612102", info.eligible)
        self.assertNotIn("0302131", info.eligible)
        self.assertNotIn("0302131", info.outside)
        self.assertIn("0303106", info.offered)  # Failed: retake.

    def test_three_course_types(self):
        types = self.table.course_types
        for code in ("0612117", "0613101", "0511336", "0512443"):
            self.assertEqual(types[code], "college", code)
        for code in ("0302106", "0303106", "0202100", "0511231"):
            self.assertEqual(types[code], "related", code)
        for code in ("0201101", "0250100", "0100106"):
            self.assertEqual(types[code], "university", code)
        info = assess(self.table, record())
        # Calculus has sections in the university timetable, so it is offered here.
        self.assertFalse(set(info.outside) & set(info.offered))
        self.assertIn("0302106", info.offered)
        self.assertEqual(info.outside["0250100"], "university")
        # Without sections, a related course is listed to register with its own department.
        college_only = replace(self.table, sections={
            c: s for c, s in self.table.sections.items() if types[c] != "related"})
        info = assess(college_only, record())
        self.assertFalse(set(info.outside) & set(info.offered))
        self.assertEqual(info.outside["0302106"], "related")

    def test_credit_threshold_uses_earned_hours_before_term(self):
        program = self.table.programs["CS"]
        for hours in (89, 90):
            passed, total = [], 0  # Courses passed in plan order, up to exactly these hours.
            for code, row in program.items():
                if code not in ("0612390", "0612490") and total + row["credit_hours"] <= hours:
                    passed.append(code)
                    total += row["credit_hours"]
            self.assertEqual(total, hours)
            info = assess(self.table, record(passed=passed))
            self.assertEqual("0612390" in info.eligible, hours >= 90)
            self.assertEqual("0612490" in info.eligible, hours >= 90)

    def test_lab_requires_concurrent_lecture_and_checker_enforces_it(self):
        req = record(passed=["0612112"], requested_courses=["0612118"], target_credits=3)
        result = plan(self.table, req)
        sections = result["options"][0]["sections"]
        self.assertEqual({s["code"] for s in sections}, {"0612118", "0612117"})
        with self.assertRaisesRegex(ValueError, "0612117"):
            verify(self.table, req, [self.table.sections["0612118"][0]])
        passed = record(passed=["0612112", "0612117"], requested_courses=["0612118"],
                        target_credits=1)
        result = plan(self.table, passed)
        self.assertEqual([s["code"] for s in result["options"][0]["sections"]], ["0612118"])

    def test_unoffered_concurrent_course_and_missing_strict_prerequisite(self):
        sections = dict(self.table.sections)
        sections.pop("0612117")
        table = replace(self.table, sections=sections)
        req = record(passed=["0612112"], requested_courses=["0612118"])
        result = plan(table, req)
        self.assertIn("0612118", result["enrollment"]["eligible_courses"])
        self.assertNotIn("0612118", result["enrollment"]["offered_eligible_courses"])
        self.assertIn("0612117", result["conflict"]["explanation"])
        blocked = plan(self.table, record(requested_courses=["0612117"]))
        self.assertIn("0612112", blocked["conflict"]["explanation"])

    def test_new_student_and_invalid_profile(self):
        result = plan(self.table, parse_request({"program_id": "CS", "previously_enrolled": [], **SETTINGS}))
        self.assertEqual(result["status"], "ok")
        rule = result["credit_rule"]
        self.assertEqual(rule["rule"], "first_year")
        self.assertEqual(rule["term"], dict(min=9, max=12, target=12))
        self.assertLessEqual(result["total_credits"], 9)
        self.assertEqual(rule["university_hours"], 12 - result["total_credits"])
        related = {c["code"] for c in result["enrollment"]["outside_eligible_courses"]}
        self.assertIn("0302106", result["enrollment"]["offered_eligible_courses"])
        self.assertNotIn("0250100", related)  # University courses are counted, not named.
        self.assertGreater(result["enrollment"]["university_hours_available"], 0)
        self.assertNotIn("0612117", result["enrollment"]["eligible_courses"])
        self.assertNotIn("0202098", result["enrollment"]["eligible_courses"])
        with self.assertRaisesRegex(ValueError, "XYZ"):
            plan(self.table, record("XYZ"))
        with self.assertRaises(ValueError):
            record(eligible_courses=["0612117"])


class RetakePriority(unittest.TestCase):
    """Failed courses are scheduled before the credit target and layout."""

    def test_retake_set_ignores_later_passes_and_unconfirmed_attempts(self):
        req = record(previously_enrolled=[
            {"course_code": "A", "status": "failed"},
            {"course_code": "A", "status": "passed"},
            {"course_code": "B", "status": "failed"},
            {"course_code": "C", "status": "failed"},
            {"course_code": "C", "status": "in_progress"},
            {"course_code": "D", "status": "failed"}])
        self.assertEqual(req.retake_courses, {"B", "D"})

    def test_the_level_sets_a_regular_term_hours(self):
        profile = json.loads((STUDENTS / "04_CS_year3.json").read_text())
        table = reference_table()
        for level, hours in [("easy", 12), ("medium", 15), ("hard", 18)]:
            result = plan(table, parse_request({**profile, **SETTINGS}, difficulty=level))
            rule = result["credit_rule"]
            self.assertEqual(rule["rule"], "regular")
            self.assertEqual(result["total_credits"] + rule["university_hours"], hours, level)

    def test_every_offered_retake_is_scheduled(self):
        table = reference_table()
        # Before retakes came first, this profile left three offered failed courses out.
        profile = STUDENTS / "07_CYBER_struggling.json"
        req = parse_request({**json.loads(profile.read_text()), **SETTINGS})
        result = plan(table, req)
        chosen = {s["code"] for s in result["options"][0]["sections"]}
        offered = set(result["enrollment"]["offered_eligible_courses"])
        self.assertTrue(req.retake_courses & offered)
        self.assertLessEqual(req.retake_courses & offered, chosen)
        self.assertEqual(result["enrollment"]["retake_courses"], sorted(req.retake_courses))
