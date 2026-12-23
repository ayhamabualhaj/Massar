import os
import tempfile
import unittest
from collections import Counter
from datetime import date
from pathlib import Path

from exam_optimizer.adapters import outputs
from exam_optimizer.adapters.inputs import newer_than_confirmed, student_courses
from exam_optimizer.core import calendar, checker, rooms
from exam_optimizer.core.availability import free_rooms
from exam_optimizer.core.solver import NoSchedule, solve
from exam_optimizer.core.students import exam_lists
from exam_optimizer.models.exams import Exam, Lecture, Placement, Room, RoomShare, Slot
from massar_data.models.contract import ExamProfile

EXAMS = [Exam('A', 'a', 30), Exam('B', 'b', 30), Exam('C', 'c', 30)]
ROOMS = [Room('R1', 'room 1', 40), Room('R2', 'room 2', 40), Room('L1', 'lab 1', 30, lab=True)]


def slots(end_date='2027-01-11', **fields):
    """2027-01-10 is a Sunday: by default two days of 60-minute exams, 09:00 to 17:00."""
    return calendar.slots(
        ExamProfile.model_validate(
            dict(start_date='2027-01-10', end_date=end_date, duration_minutes=60, **fields)
        )
    )


def plan(exams, times, lists, free, max_per_day=2):
    found = solve(exams, times, lists, free, max_per_day=max_per_day, seconds=10)
    placements = rooms.seat([Placement(e, found.times[e.code]) for e in exams], free)
    return found, placements


class Solve(unittest.TestCase):
    def test_every_rule_holds(self):
        courses = {'s1': ['A', 'B', 'C'], 's2': ['A', 'B'], 's3': ['C', 'X']}
        lists = exam_lists(courses, EXAMS)
        self.assertEqual(lists['s3'], ('C',))  # X has no exam
        times = slots()
        free = free_rooms(times, ROOMS, None)
        found, placements = plan(EXAMS, times, lists, free)
        self.assertEqual(checker.problems(placements, EXAMS, lists, free, 2), [])
        # Three exams over two days with at most two a day: one pair of s1's exams shares a day.
        self.assertEqual(Counter(found.times[c].day for c in 'ABC').most_common(1)[0][1], 2)

    def test_spreads_over_days_when_it_can(self):
        times = slots()
        found, _ = plan(EXAMS[:2], times, {'s1': ('A', 'B')}, free_rooms(times, ROOMS, None))
        self.assertEqual(found.same_day_students, 0)
        self.assertNotEqual(found.times['A'].day, found.times['B'].day)

    def test_too_many_exams_for_the_days(self):
        times = slots('2027-01-10')
        with self.assertRaisesRegex(NoSchedule, '1 exam days x 2 a day'):
            solve(EXAMS, times, {'s1': ('A', 'B', 'C')}, free_rooms(times, ROOMS, None), max_per_day=2)

    def test_every_day_off(self):
        times = slots('2027-01-10', weekdays_off=[1])
        with self.assertRaisesRegex(NoSchedule, 'no exam days'):
            solve(EXAMS, times, {}, free_rooms(times, ROOMS, None), max_per_day=2)

    def test_exam_larger_than_the_free_rooms(self):
        times = slots()
        with self.assertRaisesRegex(NoSchedule, 'seat at most 80'):
            solve([Exam('A', 'a', 90)], times, {}, free_rooms(times, ROOMS, None), max_per_day=2)


class SavedSchedule(unittest.TestCase):
    def setUp(self):
        self.times = slots()
        self.free = free_rooms(self.times, ROOMS, None)

    def test_saved_times_are_kept(self):
        # Both on one day is worse for s1, but the dates are already announced.
        keep = {'A': self.times[1], 'B': self.times[3]}
        found = solve(EXAMS, self.times, {'s1': ('A', 'B')}, self.free, max_per_day=2, keep=keep, seconds=10)
        self.assertEqual({c: found.times[c] for c in 'AB'}, keep)
        self.assertEqual((found.moved, found.same_day_students), ((), 1))

    def test_only_the_exam_that_breaks_a_rule_moves(self):
        keep = {'A': self.times[1], 'B': self.times[1], 'C': self.times[2]}
        found = solve(EXAMS, self.times, {'s1': ('A', 'B')}, self.free, max_per_day=2, keep=keep, seconds=10)
        self.assertEqual(len(found.moved), 1)
        self.assertEqual(found.times['C'], self.times[2])

    def test_a_time_no_longer_in_the_period_moves(self):
        found = solve(EXAMS[:1], self.times, {}, self.free, max_per_day=2, keep={'A': None}, seconds=10)
        self.assertEqual(found.moved, ('A',))

    def test_written_schedule_is_read_back(self):
        _, placements = plan(EXAMS, self.times, {}, self.free)
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(outputs.saved_times('final', Path(folder)), {})
            path = outputs.write_schedule('final', placements, Path(folder))
            self.assertEqual(path.name, 'exam_schedule.csv')
            self.assertEqual(path.stat().st_mode & 0o777, 0o644)
            self.assertEqual(
                outputs.saved_times('final', Path(folder)),
                {p.exam.code: (p.slot.day.isoformat(), calendar.clock(p.slot.start)) for p in placements},
            )


class Checker(unittest.TestCase):
    def test_overlapping_times_are_found(self):
        day = date(2027, 1, 10)
        early, late = Slot(0, day, 540, 600), Slot(1, day, 570, 630)
        room = Room('R1', 'r1', 40)
        exams = EXAMS[:2]
        placed = [
            Placement(exam, slot, (RoomShare('R1', 'r1', 30),))
            for exam, slot in zip(exams, (early, late), strict=True)
        ]
        found = checker.problems(placed, exams, {'s1': ('A', 'B')}, {0: [room], 1: [room]}, 2)
        self.assertEqual(len(found), 2)
        self.assertIn('two exams at the same time', found[0])
        self.assertIn('room R1 has overlapping exams', found[1])


class Freshness(unittest.TestCase):
    def test_a_source_changed_after_the_check_is_named(self):
        with tempfile.TemporaryDirectory() as folder:
            check, old, new = (Path(folder) / name for name in ('check', 'old', 'new'))
            for path, when in ((old, 100), (check, 200), (new, 300)):
                path.touch()
                os.utime(path, (when, when))
            self.assertEqual(newer_than_confirmed(check, [old, new]), [new])


class Rooms(unittest.TestCase):
    def test_computer_exams_in_labs_and_paper_exams_in_classrooms(self):
        exams = [Exam('P', 'paper', 30), Exam('C', 'computer', 25, computer=True)]
        times = slots()
        free = free_rooms(times, ROOMS, None)
        _, placements = plan(exams, times, {}, free)
        by_code = {p.exam.code: p for p in placements}
        self.assertEqual({s.room_id for s in by_code['C'].rooms}, {'L1'})
        self.assertNotIn('L1', {s.room_id for s in by_code['P'].rooms})
        self.assertEqual(checker.problems(placements, exams, {}, free, 2), [])

    def test_computer_exam_larger_than_the_labs(self):
        times = slots()
        with self.assertRaisesRegex(NoSchedule, 'free labs seat at most 30'):
            solve(
                [Exam('C', 'c', 31, computer=True)], times, {}, free_rooms(times, ROOMS, None), max_per_day=2
            )

    def test_rooms_with_a_lecture_are_not_used(self):
        # Every room has a lecture on Sunday all day: the exam must go to Monday.
        lectures = [Lecture(room.room_id, 1, 8 * 60, 18 * 60) for room in ROOMS]
        times = slots()
        free = free_rooms(times, ROOMS, lectures)
        self.assertEqual(free[0], [])
        found, placements = plan([Exam('A', 'a', 30)], times, {}, free)
        self.assertEqual(calendar.weekday(found.times['A'].day), 2)
        self.assertEqual(checker.problems(placements, [Exam('A', 'a', 30)], {}, free, 2), [])

    def test_a_lecture_takes_the_room_only_while_it_runs(self):
        times = slots('2027-01-10')
        free = free_rooms(times, ROOMS, [Lecture('R1', 1, 9 * 60 + 30, 10 * 60 + 30)])
        at = {calendar.clock(s.start): {r.room_id for r in free[s.index]} for s in times}
        self.assertNotIn('R1', at['09:00'])
        self.assertNotIn('R1', at['10:00'])
        self.assertIn('R1', at['11:00'])

    def test_several_exams_share_a_time_and_a_room(self):
        slot = slots()[0]
        free = {slot.index: [Room('R1', 'r1', 40)]}
        placed = rooms.seat([Placement(Exam('A', 'a', 25), slot), Placement(Exam('B', 'b', 15), slot)], free)
        self.assertEqual({p.rooms[0].room_id for p in placed}, {'R1'})
        self.assertEqual(checker.problems(placed, [p.exam for p in placed], {}, free, 2), [])

    def test_large_exam_is_split_and_small_fits_in_one_room(self):
        slot = slots()[0]
        free = {slot.index: [Room('R1', 'r1', 40), Room('R2', 'r2', 40), Room('R3', 'r3', 10)]}
        placed = rooms.seat(
            [Placement(Exam('BIG', 'big', 70), slot), Placement(Exam('SMALL', 's', 5), slot)], free
        )
        by_code = {p.exam.code: p for p in placed}
        self.assertEqual(len(by_code['BIG'].rooms), 2)
        self.assertEqual(len(by_code['SMALL'].rooms), 1)


class RenamedSchedule(unittest.TestCase):
    def test_an_old_schedule_keeps_its_times_until_it_is_replaced(self):
        slot = slots()[0]
        placements = [Placement(EXAMS[0], slot, (RoomShare('R1', 'room 1', 30),))]
        with tempfile.TemporaryDirectory() as folder:
            new = outputs.write_schedule('final', placements, Path(folder))
            saved = outputs.saved_times('final', Path(folder))
            old = new.rename(new.with_name('schedule.csv'))  # as written before the rename
            self.assertEqual(outputs.saved_times('final', Path(folder)), saved)
            self.assertIn('A', saved)
            outputs.write_schedule('final', placements, Path(folder))
            self.assertTrue(new.is_file())
            self.assertFalse(old.exists())


class StudentCourses(unittest.TestCase):
    def test_reads_the_confirmed_courses(self):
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
