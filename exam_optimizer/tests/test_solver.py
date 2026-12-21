import tempfile
import unittest
from collections import Counter
from pathlib import Path

from exam_optimizer.adapters.inputs import student_courses
from exam_optimizer.core import calendar, checker, rooms
from exam_optimizer.core.solver import NoSchedule, solve
from exam_optimizer.core.students import exam_lists
from exam_optimizer.models.exams import Exam, Placement, Room
from massar_data.models.contract import MidtermPeriod

EXAMS = [Exam('A', 'a', 30), Exam('B', 'b', 30), Exam('C', 'c', 30)]
ROOMS = [Room('R1', 'room 1', 40), Room('R2', 'room 2', 40)]


def slots(end_date='2027-01-11', **fields):
    return calendar.slots(
        MidtermPeriod.model_validate(dict(start_date='2027-01-10', end_date=end_date, **fields))
    )


class Solve(unittest.TestCase):
    def test_every_rule_holds(self):
        courses = {'s1': ['A', 'B', 'C'], 's2': ['A', 'B'], 's3': ['C', 'X']}
        lists = exam_lists(courses, EXAMS)
        self.assertEqual(lists['s3'], ('C',))  # X has no exam
        found = solve(EXAMS, slots(), lists, max_per_day=2, seats=80, seconds=10)
        placements = rooms.seat([Placement(e, found.times[e.code]) for e in EXAMS], ROOMS)
        self.assertEqual(checker.problems(placements, EXAMS, lists, ROOMS, 2), [])
        # Three exams over two days with at most two a day: one pair of s1's exams shares a day.
        self.assertEqual(Counter(found.times[c].day for c in 'ABC').most_common(1)[0][1], 2)

    def test_spreads_over_days_when_it_can(self):
        lists = {'s1': ('A', 'B')}
        found = solve(EXAMS[:2], slots(), lists, max_per_day=2, seats=80, seconds=10)
        self.assertEqual(found.same_day_students, 0)
        self.assertNotEqual(found.times['A'].day, found.times['B'].day)

    def test_too_many_exams_for_the_days(self):
        lists = {'s1': ('A', 'B', 'C')}
        with self.assertRaisesRegex(NoSchedule, '1 exam days x 2 a day'):
            solve(EXAMS, slots('2027-01-10'), lists, max_per_day=2, seats=80)

    def test_every_day_off(self):
        with self.assertRaisesRegex(NoSchedule, 'no exam days'):
            solve(EXAMS, slots('2027-01-10', weekdays_off=[1]), {}, max_per_day=2, seats=80)

    def test_exam_larger_than_every_room_together(self):
        with self.assertRaisesRegex(NoSchedule, 'seat 50'):
            solve([Exam('A', 'a', 60)], slots(), {}, max_per_day=2, seats=50)


class Seating(unittest.TestCase):
    def test_large_exam_is_split_and_small_fits_in_one_room(self):
        slot = slots()[0]
        placed = rooms.seat(
            [Placement(Exam('BIG', 'big', 70), slot), Placement(Exam('SMALL', 's', 5), slot)],
            [Room('R1', 'r1', 40), Room('R2', 'r2', 40), Room('R3', 'r3', 10)],
        )
        by_code = {p.exam.code: p for p in placed}
        self.assertEqual(sum(s.students for s in by_code['BIG'].rooms), 70)
        self.assertEqual(len(by_code['SMALL'].rooms), 1)
        self.assertEqual(len(by_code['BIG'].rooms), 2)


class StudentCourses(unittest.TestCase):
    def test_reads_the_timetable_check(self):
        rows = (
            'student,program,status,wanted_courses,problem_courses,reason,full_with_swaps,dropped_courses,added_courses\n'
            's1,AI,full,A; B,,,no,,\n'
            's2,AI,no schedule,A; B; C,C,why,yes,C,D\n'
            's3,AI,missing courses,A; B,B,why,no,,\n'
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'check.csv'
            path.write_text(rows, encoding='utf-8-sig')
            self.assertEqual(student_courses(path), {'s1': ['A', 'B'], 's2': ['A', 'B', 'D'], 's3': ['A']})


if __name__ == '__main__':
    unittest.main()
