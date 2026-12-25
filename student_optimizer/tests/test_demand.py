"""Choosing every student's courses for the college timetable, and checking a timetable."""
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from massar_data.testing import copy_input, using_input
from student_optimizer.adapters.university import load_university_timetable, write_university_timetable
from student_optimizer.adapters.students import load_catalog, read_students
from student_optimizer.core.course_demand import (
    COLLEGE_TARGET_SHARES,
    MAX_REQUEST_HOURS,
    OUTSIDE_HOURS_SHARES,
    choose_courses,
    college_target,
    course_requests,
    outside_hours,
)
from student_optimizer.core.timetable_check import FULL, NONE, NOTHING, check_student, swap_student
from student_optimizer.core.eligibility import assess
from student_optimizer.core.request import neutral_request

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
            if hours >= cls.catalog.elective_credits["CS"]:
                break
            electives.append(code)
            hours += cls.cs[code]["credit_hours"]
        cls.electives = electives

    def choose(self, row, counts=None):
        return choose_courses(self.catalog, neutral_request(row),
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
        academic = assess(self.catalog.table, neutral_request(record("CS")))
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

    def test_random_loads_are_repeatable_and_follow_the_shares(self):
        for draw, shares in ((college_target, COLLEGE_TARGET_SHARES),
                             (outside_hours, OUTSIDE_HOURS_SHARES)):
            with self.subTest(draw=draw.__name__):
                self.assertEqual(draw("2006_CS_010"), draw("2006_CS_010"))
                drawn = Counter(draw(f"student_{n}") for n in range(2000))
                self.assertEqual(set(drawn), set(shares))
                for hours, share in shares.items():
                    self.assertAlmostEqual(drawn[hours] / 2000, share / 100, delta=0.04)

    def test_regular_students_take_nine_to_fifteen_college_hours(self):
        _, choices = course_requests(self.catalog, read_students())
        types, credits = self.catalog.table.course_types, self.catalog.table.credits
        regular = 0
        for name, (_, request, choice, _) in choices.items():
            if choice.rule != "regular":
                continue
            regular += 1
            college = sum(credits[c] for c in choice.courses if types.get(c, "college") == "college")
            with self.subTest(student=name):
                self.assertLessEqual(college, 15)
                self.assertLessEqual(choice.hours - college, outside_hours(name))
                self.assertLessEqual(choice.hours, 18)
                if college < 9:
                    # Under 9 only when no required college course is left to take.
                    plan = self.catalog.table.programs[request.program_id]
                    left = [c for c in assess(self.catalog.table, request).eligible
                            if c not in choice.courses and c in self.catalog.timetable_courses
                            and plan[c]["category"].endswith("إجباري")
                            and self.catalog.kinds.get(c) != "field_training"]
                    self.assertEqual(left, [])
        self.assertGreater(regular, 400)

    def test_requests_give_every_course_the_students_whose_list_holds_it(self):
        students = [(f"s{n}", record("CS")) for n in range(20)]
        requests, choices = course_requests(self.catalog, students)
        self.assertEqual(len(choices), 20)
        seats = Counter()
        for r in requests:
            self.assertTrue(r["id"].startswith("CS_year1_"))
            self.assertLessEqual(sum(self.catalog.table.credits[c] for c in r["course_codes"]),
                                 MAX_REQUEST_HOURS)
            for code in r["course_codes"]:
                seats[code] += r["students"]
        listed = Counter(c for *_, timetable in choices.values() for c in timetable)
        self.assertTrue(seats)
        self.assertEqual(seats, listed)

    def test_field_training_is_requested_for_every_student_who_has_only_it_left(self):
        done = record("CS", self.required_except(self.training) + self.electives)
        for count in (1, 3, 7):
            with self.subTest(students=count):
                requests, _ = course_requests(self.catalog, [(f"s{n}", done) for n in range(count)])
                training = [r for r in requests if r["course_codes"] == [self.training]]
                self.assertEqual([r["students"] for r in training], [count])

    def test_every_mock_student_gets_offered_courses_with_their_labs(self):
        students = read_students()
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
        first = choose_courses(catalog, neutral_request(record("CS")), Counter()).courses
        self.assertEqual(check_student(table, record("CS"), first)[0], FULL)
        # With swaps, the course without sections is dropped and the term still fills.
        wanted = [*first, off]
        _, missing, _ = check_student(table, record("CS"), wanted)
        dropped, added = swap_student(table, record("CS"), wanted, missing)
        self.assertEqual(dropped, (off,))
        self.assertNotIn(off, added)


if __name__ == "__main__":
    unittest.main()


class ElectiveHoursFromPrograms(unittest.TestCase):
    """The elective hours every degree needs come from massar_data/input/programs.json, per program."""

    def test_each_program_has_its_own_elective_hours(self):
        def edit(name, items):
            if name == "programs.json":
                for program in items:
                    if program["program_id"] == "CS":
                        program["major_elective_credits"] = 12
            return items

        before = load_catalog()
        with tempfile.TemporaryDirectory() as folder, using_input(copy_input(folder, edit)):
            after = load_catalog()
        self.assertEqual(before.elective_credits["CS"], 9)
        self.assertEqual(after.elective_credits["CS"], 12)
        self.assertEqual(after.elective_credits["SE"], 9)
        self.assertEqual(after.table.plan_hours["CS"], before.table.plan_hours["CS"] + 3)
        self.assertEqual(after.table.plan_hours["SE"], before.table.plan_hours["SE"])
