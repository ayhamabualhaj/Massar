"""Choosing every student's courses for the college timetable, and checking a timetable."""
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from student_planner.check import FULL, NONE, NOTHING, check_student
from student_planner.demand import (
    DEFAULT_STUDENTS,
    choose_courses,
    course_requests,
    load_catalog,
    read_students,
)
from student_planner.eligibility import assess
from student_planner.request import parse_request
from student_planner.university import load_university_timetable, write_university_timetable

ELECTIVE = "تخصص اختياري"


def record(program, passed=(), failed=()):
    return {"program_id": program, "previously_enrolled":
            [{"course_code": c, "status": "passed"} for c in passed]
            + [{"course_code": c, "status": "failed"} for c in failed]}


class CourseChoice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = load_catalog()
        cls.cs = cls.catalog.table.programs["CS"]
        cls.training = next(c for c in cls.cs if cls.catalog.kinds.get(c) == "field_training")
        cls.project = next(c for c in cls.cs if cls.catalog.kinds.get(c) == "graduation_project")
        electives, hours = [], 0
        for code in sorted(c for c, row in cls.cs.items() if row["category"] == ELECTIVE):
            if hours >= cls.catalog.elective_credits:
                break
            electives.append(code)
            hours += cls.cs[code]["credit_hours"]
        cls.electives = electives

    def choose(self, row, counts=None):
        return choose_courses(self.catalog, parse_request(row),
                              Counter() if counts is None else counts)

    def required_except(self, *codes):
        return [c for c, row in self.cs.items()
                if row["category"].endswith("إجباري") and c not in codes]

    def test_a_new_student_takes_six_college_hours(self):
        choice = self.choose(record("CS"))
        self.assertEqual(choice.rule, "first_year")
        types = self.catalog.table.course_types
        self.assertEqual(sum(self.catalog.table.credits[c] for c in choice.courses
                             if types.get(c, "college") == "college"), 6)

    def test_a_failed_course_comes_first(self):
        chosen = self.choose(record("CS")).courses
        academic = assess(self.catalog.table, parse_request(record("CS")))
        spare = next(c for c in academic.eligible if c not in chosen
                     and c in self.catalog.timetable_courses and not academic.concurrent[c])
        self.assertIn(spare, self.choose(record("CS", failed=[spare])).courses)

    def test_final_term_takes_what_is_left_and_training_waits(self):
        choice = self.choose(record("CS", self.required_except(self.training, self.project)
                                    + self.electives))
        self.assertEqual(choice.rule, "final_term")
        self.assertIn(self.project, choice.courses)
        self.assertNotIn(self.training, choice.courses)

    def test_field_training_is_taken_alone_once_nothing_else_is_left(self):
        choice = self.choose(record("CS", self.required_except(self.training) + self.electives))
        self.assertEqual(choice.courses, (self.training,))

    def test_electives_spread_over_students(self):
        row = record("CS", self.required_except(self.training))
        counts = Counter()
        first, second = self.choose(row, counts).courses, self.choose(row, counts).courses
        self.assertTrue(first and second)
        self.assertFalse(set(first) & set(second))

    def test_students_with_the_same_courses_share_one_request(self):
        requests, choices = course_requests(self.catalog, [("a", record("CS")), ("b", record("CS"))])
        self.assertEqual(len(choices), 2)
        self.assertEqual([r["students"] for r in requests], [2])

    def test_every_mock_student_gets_offered_courses_with_their_labs(self):
        students = read_students(DEFAULT_STUDENTS)
        self.assertEqual(len(students), 891)
        _, choices = course_requests(self.catalog, students)
        types = self.catalog.table.course_types
        for name, (_, request, choice, _) in choices.items():
            with self.subTest(student=name):
                academic = assess(self.catalog.table, request)
                for code in choice.courses:
                    self.assertTrue(types.get(code, "college") != "college"
                                    or code in self.catalog.timetable_courses)
                    self.assertLessEqual(set(academic.concurrent.get(code, ())), set(choice.courses))


class TimetableCheck(unittest.TestCase):
    def test_a_course_without_sections_is_named(self):
        catalog = load_catalog()
        off = next(c for c, row in catalog.table.programs["CS"].items()
                   if row["category"].endswith("إجباري") and c not in catalog.timetable_courses
                   and catalog.table.course_types.get(c, "college") == "college")
        with tempfile.TemporaryDirectory() as work:
            table = load_university_timetable(write_university_timetable(Path(work) / "u.csv"))
        self.assertEqual(check_student(table, record("CS"), ()), (NOTHING, (), ""))
        status, missing, reason = check_student(table, record("CS"), [off])
        self.assertEqual((status, missing), (NONE, (off,)))
        self.assertTrue(reason)
        first = choose_courses(catalog, parse_request(record("CS")), Counter()).courses
        self.assertEqual(check_student(table, record("CS"), first)[0], FULL)


if __name__ == "__main__":
    unittest.main()
