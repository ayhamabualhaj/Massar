"""The college optimizer's door to ``massar_input/data/``: the data the university database supplies.

Every function reads the checked input (:func:`massar_input.load_input`) and returns it in the
shape the planning code already uses, so nothing past this module knows where the data came
from. Department choices (rules, meeting patterns, the intake forecast) stay in ``settings/``
and ``data/``.
"""

import massar_input
from massar.config.project_data import read_data
from massar.core.errors import InputError
from massar.models.records import Record
from massar_input.core import views

# Department rule: base teaching load (نصاب) by rank, plus at most six extra hours.
RANK_BASE_HOURS = {'مدرس': 15, 'دكتور': 12, 'أستاذ دكتور': 9}
DEFAULT_MAX_EXTRA_HOURS = 6


def _input() -> massar_input.InputData:
    """The checked input (``massar_input/data/``, or ``$MASSAR_INPUT``); read once per folder."""
    try:
        return massar_input.load_input()
    except massar_input.InputError as error:
        raise InputError(str(error)) from None


def fingerprint() -> str:
    """SHA-256 of the input files this run read."""
    return _input().fingerprint


def curriculum() -> dict:
    """The study plans: one record per program and course (see :func:`massar_input.core.views.curriculum`)."""
    return views.curriculum(_input())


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


def external_settings() -> dict:
    """The courses other faculties teach (from ``massar_input/data/``) and their estimated rooms (``data/external.json``)."""
    return dict(courses=views.outside_courses(_input()), rooms=read_data('external.json')['rooms'])


def room_inventory() -> dict[str, Record]:
    """Every IT room with its name, type, capacity and optional building."""
    rooms = {}
    for room in _input().rooms:
        rooms[room.room_id] = dict(id=room.room_id, name_ar=room.name, type=room.type, capacity=room.capacity)
        for field in ('building', 'capacity_status'):
            if getattr(room, field):
                rooms[room.room_id][field] = getattr(room, field)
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


def teachers(rules: dict) -> dict:
    """The active teachers, the courses each may teach, and the load rules from ``rules.csv``."""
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
        source='massar_input/data/teachers.json',
    )
