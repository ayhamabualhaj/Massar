"""The college optimizer's door to ``massar_data/input/``: the data the university database supplies.

Every function reads the checked input (:func:`massar_data.load_input`) and returns it in the
shape the planning code already uses, so nothing past this module knows where the data came
from. The college's own choices (rules, students per major) are in ``massar_data/input/`` too;
the section templates, meeting patterns and shared settings stay in ``college_optimizer/data/``
(read by :mod:`college_optimizer.adapters.project_data`), the forecast's own files in ``data/forecast/``.
"""

from pathlib import Path

import massar_data
from college_optimizer.core.shared.errors import InputError
from college_optimizer.models.records import Room
from massar_data.core import views

# Department rule: base teaching load (نصاب) by rank, plus at most six extra hours.
RANK_BASE_HOURS = {'مدرس': 15, 'دكتور': 12, 'أستاذ دكتور': 9}
DEFAULT_MAX_EXTRA_HOURS = 6


def _input() -> massar_data.InputData:
    """The checked input (``massar_data/input/``, or ``$MASSAR_INPUT``); read once per folder."""
    try:
        return massar_data.load_input()
    except massar_data.InputError as error:
        raise InputError(str(error)) from None


COURSE_REQUESTS = massar_data.output_folder('student') / 'course_requests.json'
"""The course demand from the student records, written by the student side's demand step."""
BUILD_DEMAND = 'From the top folder, run python scripts/college/run_college.py, which builds it first'


def saved_course_requests() -> Path:
    """The saved course demand, for students mode. The college only reads it: a missing file, or one
    older than the student data, stops the run instead of planning from old demand."""
    if not COURSE_REQUESTS.is_file():
        raise InputError(f'demand_source is students, but {COURSE_REQUESTS} is missing. {BUILD_DEMAND}')
    newer = massar_data.newer_inputs(COURSE_REQUESTS, massar_data.DEMAND_FILES)
    if newer:
        raise InputError(
            f'{COURSE_REQUESTS} is out of date: {newer[0].name} changed after it was written. {BUILD_DEMAND}'
        )
    return COURSE_REQUESTS


def fingerprint() -> str:
    """SHA-256 of the input files this run read."""
    return _input().fingerprint


def curriculum() -> dict:
    """The study plans: one record per program and course (see :func:`massar_data.core.views.curriculum`)."""
    return views.curriculum(_input())


def elective_credits() -> dict[str, int]:
    """The elective hours every degree needs (``programs.json``): ``major_elective_credits`` and
    ``university_elective_credits``.

    The forecast builds every major's study paths with one value of each, so every program
    must give the same numbers.
    """
    per_program = views.elective_credits(_input())
    values = {tuple(hours.items()) for hours in per_program.values()}
    if len(values) != 1:
        raise InputError(
            'massar_data/input/programs.json: the college forecast needs the same major_elective_credits '
            f'and university_elective_credits in every program, not {per_program}.'
        )
    return dict(values.pop())


def catalog_codes() -> set[str]:
    """Every course code in the study plans."""
    return {course.code for course in _input().courses}


def course_kinds() -> dict[str, str]:
    """Course code -> lab, field_training or graduation_project."""
    return views.course_kinds(_input())


def college_courses() -> list:
    """The courses the college timetables (the old ``courses.csv`` list), in file order."""
    return views.college_courses(_input())


def course_switches() -> dict[str, bool]:
    """Course code -> offered this term, for every course the college timetables."""
    return {course.code: course.offered for course in college_courses()}


def course_rooms() -> dict[str, str]:
    """Course code -> classroom, lab, both, online or no_room; courses with no room choice are left out."""
    return {course.code: course.room for course in college_courses() if course.room}


def room_inventory() -> dict[str, Room]:
    """Every IT room with its name, type, capacity and capacity status."""
    rooms = {}
    for room in _input().rooms:
        rooms[room.room_id] = dict(id=room.room_id, name_ar=room.name, type=room.type, capacity=room.capacity)
        if room.capacity_status:
            rooms[room.room_id]['capacity_status'] = room.capacity_status
    return rooms


def room_names() -> dict[str, str]:
    return {room.room_id: room.name for room in _input().rooms}


def teacher_names() -> dict[str, str]:
    return {teacher.teacher_id: teacher.name for teacher in _input().teachers}


def _faculty_codes() -> list[str]:
    """The college's own courses, the ones its teachers teach, grouped by course name.

    Codes that share a name stand together (as one course did in the old teacher list).
    """
    by_name: dict[str, list[str]] = {}
    for course in college_courses():
        by_name.setdefault(' '.join(course.name.split()), []).append(course.code)
    return [code for codes in by_name.values() for code in sorted(codes)]


def rules() -> dict:
    """The college's rules (``massar_data/input/rules.json``): time limit, term,
    load switches, demand source, fill percents."""
    return views.rules(_input())


def major_totals() -> dict[str, int]:
    """Students per major (``massar_data/input/major_students.json``)."""
    return views.major_totals(_input())


def teachers(rules: dict) -> dict:
    """The active teachers, the courses each may teach, and the two load switches of ``rules``."""
    active = {}
    for teacher in _input().teachers:
        if not teacher.active:
            continue
        base = (
            RANK_BASE_HOURS[teacher.rank] if teacher.base_weekly_hours is None else teacher.base_weekly_hours
        )
        extra = DEFAULT_MAX_EXTRA_HOURS if teacher.max_extra_hours is None else teacher.max_extra_hours
        if not teacher.wants_extra_hours:
            extra = 0
        active[teacher.teacher_id] = dict(
            id=teacher.teacher_id,
            name_ar=teacher.name,
            rank=teacher.rank,
            blackouts=[],
            base_weekly_minutes=round(base * 60),
            max_extra_minutes=round(extra * 60),
            max_weekly_minutes=round((base + extra) * 60),
        )
    qualifications = {code: [] for code in _faculty_codes()}
    for teacher in _input().teachers:
        if teacher.teacher_id in active:
            for code in teacher.courses:
                qualifications[code].append(teacher.teacher_id)
    unrestricted = {code for code, ids in qualifications.items() if set(ids) == active.keys()}
    return dict(
        teachers=list(active.values()),
        qualifications=qualifications,
        extra_after_base=rules['extra_only_after_every_base_load_is_full'],
        shared_evenly=rules['extra_hours_shared_evenly'],
        unrestricted_courses=sorted(unrestricted),
        source='massar_data/input/teachers.json',
    )
