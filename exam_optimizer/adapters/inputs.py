"""Read what the exam planner needs from massar_data.

- ``input/exams.json``: the period (dates, days off, exam length);
- ``input/courses.json`` and ``input/rooms.json``: course names and kinds, the rooms;
- ``output/college/timetable.csv``: the courses that run this term (each gets an exam);
- ``output/student/timetable_check.csv``: each student's courses this term (who sits which exam).
"""

import csv
from collections import defaultdict
from pathlib import Path

from exam_optimizer.models.exams import Exam, Room
from massar_data import InputError, load_exams, load_input, output_folder
from massar_data.models.contract import ExamPeriod

COLLEGE_TIMETABLE = output_folder('college') / 'timetable.csv'
TIMETABLE_CHECK = output_folder('student') / 'timetable_check.csv'
NO_EXAM_KINDS = ('field_training', 'graduation_project')
"""Courses with no written exam."""


def period(kind: str) -> ExamPeriod:
    """The midterm or final period from exams.json. Raises InputError when it has no dates yet."""
    found = getattr(load_exams(), kind)
    if found is None:
        raise InputError(f'exams.json: the {kind} period has no dates yet.')
    return found


def rooms() -> list[Room]:
    return [Room(room.room_id, room.name, room.capacity) for room in load_input().rooms]


def _rows(path: Path) -> list[dict]:
    try:
        with path.open(encoding='utf-8-sig', newline='') as stream:
            return list(csv.DictReader(stream))
    except FileNotFoundError:
        raise FileNotFoundError(f'{path} is missing.') from None


def offered_courses(timetable: Path = COLLEGE_TIMETABLE) -> list[str]:
    """The course codes in the published college timetable, in order of first appearance."""
    return list(dict.fromkeys(row['رقم المادة'] for row in _rows(timetable)))


def _codes(text: str) -> list[str]:
    return [code.strip() for code in text.split(';') if code.strip()]


def student_courses(check: Path = TIMETABLE_CHECK) -> dict[str, list[str]]:
    """Each student's courses this term, from the timetable check.

    A student who got their full list takes it; one who got a full term only with swaps takes
    the list after the swaps; any other student takes the courses the timetable allowed
    (their list without the courses that stopped them).
    """
    if not check.exists():
        raise FileNotFoundError(
            f'{check} is missing. Run the timetable check first: python -m student_optimizer.cli.check'
        )
    courses = {}
    for row in _rows(check):
        wanted = _codes(row['wanted_courses'])
        if row['full_with_swaps'] == 'yes':
            dropped = set(_codes(row['dropped_courses']))
            own = [code for code in wanted if code not in dropped] + _codes(row['added_courses'])
        elif row['status'] == 'full':
            own = wanted
        else:
            problem = set(_codes(row['problem_courses']))
            own = [code for code in wanted if code not in problem]
        courses[row['student']] = own
    return courses


def check_is_older_than_timetable() -> bool:
    """True when the timetable was published after the check ran, so the check may be out of date."""
    return TIMETABLE_CHECK.exists() and TIMETABLE_CHECK.stat().st_mtime < COLLEGE_TIMETABLE.stat().st_mtime


def exams(student_courses: dict[str, list[str]], timetable: Path = COLLEGE_TIMETABLE) -> list[Exam]:
    """One exam per course in the timetable that has a written exam and at least one student."""
    catalog = {course.code: course for course in load_input().courses}
    counts = defaultdict(int)
    for own in student_courses.values():
        for code in set(own):
            counts[code] += 1
    result = []
    for code in offered_courses(timetable):
        course = catalog.get(code)
        if course is None or course.kind in NO_EXAM_KINDS or not counts[code]:
            continue
        result.append(Exam(code, course.name, counts[code]))
    return result
