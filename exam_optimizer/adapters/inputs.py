"""Read what the exam planner needs from massar_data.

- ``input/exams.json``: the exam profiles (dates, days off, exam length, computer exams...);
- ``input/courses.json`` and ``input/rooms.json``: course names and kinds, the rooms;
- ``output/college/timetable.csv``: the courses that run this term (each gets an exam) and the
  rooms their lectures take each week;
- ``output/student/confirmed_courses.csv``: each student's courses this term (who sits which exam).
"""

import csv
from collections import defaultdict
from pathlib import Path

from exam_optimizer.core.calendar import minutes
from exam_optimizer.models.exams import Exam, Lecture, Room
from massar_data import (
    DEMAND_FILES,
    OUTPUT_FOLDER,
    InputError,
    input_folder,
    load_exams,
    load_input,
    output_folder,
)
from massar_data.models.contract import ExamProfile

COLLEGE_TIMETABLE = output_folder('college') / 'timetable.csv'
CONFIRMED_COURSES = output_folder('student') / 'confirmed_courses.csv'
PROJECT = OUTPUT_FOLDER.parents[1]
STUDENT_CODE = PROJECT / 'student_optimizer'
CONFIRM_COMMAND = PROJECT / 'scripts/exam/confirmed_courses.py'
NO_EXAM_KINDS = ('field_training', 'graduation_project')
"""Courses with no written exam."""
LAB_TYPE = 'computer_lab'
"""The rooms.json type of the rooms computer exams are held in."""
WEEKDAYS = {
    'أحد': 1,
    'إثنين': 2,
    'اثنين': 2,
    'ثلاثاء': 3,
    'أربعاء': 4,
    'اربعاء': 4,
    'خميس': 5,
    'جمعة': 6,
    'سبت': 7,
}


def profile_names() -> list[str]:
    return list(load_exams())


def profile(name: str) -> ExamProfile:
    """One profile of exams.json by name. Raises InputError for an unknown name."""
    profiles = load_exams()
    if name not in profiles:
        raise InputError(f'exams.json has no profile {name!r}; profiles: {", ".join(profiles)}.')
    return profiles[name]


def rooms() -> list[Room]:
    return [
        Room(room.room_id, room.name, room.capacity, room.type == LAB_TYPE) for room in load_input().rooms
    ]


def lectures(timetable: Path = COLLEGE_TIMETABLE) -> list[Lecture]:
    """Every weekly lecture in a college room, from the published timetable. Rows with no room
    (online, projects) or a room not in rooms.json take no room."""
    by_name = {room.name: room.room_id for room in load_input().rooms}
    found = []
    for row in _rows(timetable):
        room_id = by_name.get(row['القاعة'].strip())
        if room_id is None:
            continue
        start, end = minutes(row['من']), minutes(row['إلى'])
        for day in row['الأيام'].split('،'):
            if day.strip() not in WEEKDAYS:
                raise ValueError(f'{timetable}: unknown day {day!r} for {row["رقم المادة"]}.')
            found.append(Lecture(room_id, WEEKDAYS[day.strip()], start, end))
    return found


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


def student_courses(confirmed: Path = CONFIRMED_COURSES) -> dict[str, list[str]]:
    """Each student's courses this term, from the student side's confirmed courses.

    A student who got their full list takes it; one who got a full term only with swaps takes
    the list after the swaps; any other student takes the courses the timetable allowed
    (their list without the courses that stopped them).
    """
    if not confirmed.exists():
        raise FileNotFoundError(
            f'{confirmed} is missing. Run python scripts/exam/run_exam.py, which makes it first.'
        )
    courses = {}
    for row in _rows(confirmed):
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


def _confirmed_sources() -> list[Path]:
    """What the confirmed courses are worked out from: the timetable, the input files and the
    student planner's own rules (its code and the command)."""
    files = [COLLEGE_TIMETABLE, CONFIRM_COMMAND, *(input_folder() / name for name in DEMAND_FILES)]
    for folder in ('core', 'models', 'adapters'):
        files += sorted((STUDENT_CODE / folder).rglob('*.py'))
    return files


def newer_than_confirmed(
    confirmed: Path = CONFIRMED_COURSES, sources: list[Path] | None = None
) -> list[Path]:
    """The sources changed after the courses were confirmed. Any means the course lists may be out of date."""
    ran = confirmed.stat().st_mtime
    return [p for p in (_confirmed_sources() if sources is None else sources) if p.stat().st_mtime > ran]


def exams(
    student_courses: dict[str, list[str]], computer_exams: list[str], timetable: Path = COLLEGE_TIMETABLE
) -> list[Exam]:
    """One exam per course in the timetable that has a written exam and at least one student.
    The courses in ``computer_exams`` are on computers; the rest on paper."""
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
        result.append(Exam(code, course.name, counts[code], code in computer_exams))
    return result
