"""The shapes of the records passed between the stages.

Inputs and results are saved as JSON and fingerprinted, so they stay plain dictionaries.
The classes below only describe which fields each kind of dictionary has (``TypedDict``):
they change nothing when the program runs, but say what a section, a group or a room
holds, and let the editor complete and check field names. ``NotRequired`` marks a field
that only some records have (for example, only forecast groups have ``program_id``).

The fixed words some fields hold (``status``, the demand source) are in ``constants.py``.
"""

from typing import Any, NotRequired, TypedDict

Data = dict[str, Any]
"""Scheduling input: rooms, patterns, sections, student groups, teachers and department rules."""

Context = dict[str, Any]
"""``Data`` checked and indexed for the solver by :func:`college_optimizer.core.shared.validation.prepare`."""

Result = dict[str, Any]
"""Solver result: status, assignments, validation, planned sections and diagnostics."""

Record = dict[str, Any]
"""Any other record: a degree-plan course, a timetable row, a record still to be checked."""


class TimeBlock(TypedDict):
    """A stretch of one weekday, in minutes after midnight (510 = 8:30)."""

    day: int  # 1 = Sunday ... 7 = Saturday
    start: int
    end: int


class Pattern(TypedDict):
    """A meeting pattern (``Data['patterns']`` maps its id to it): which days, how long, when it may start."""

    days: list[int]
    duration: int  # minutes per meeting
    starts: list[int]  # allowed start times, minutes after midnight


class Room(TypedDict):
    id: str
    name_ar: str
    type: str  # classroom, computers, ...
    capacity: int
    capacity_status: str
    blackouts: list[TimeBlock]  # times the room cannot be used
    capacity_note: NotRequired[str]
    previous_capacity: NotRequired[int]


class Teacher(TypedDict):
    id: str
    name_ar: str
    rank: str
    base_weekly_minutes: int  # the teacher's base load
    max_extra_minutes: int  # extra teaching allowed on top of the base load
    max_weekly_minutes: int
    blackouts: list[TimeBlock]  # times the teacher cannot teach


class Section(TypedDict):
    """One section of a course: its students, its meeting pattern, its room type and teachers."""

    id: str
    course_code: str  # a string, keeping leading zeros
    name_ar: str
    section_number: int
    status: str  # constants.SCHEDULED, or constants.NO_MEETING_DAYS (no class times)
    students: int | None
    room_requirement: str | None  # the room type it needs, or None for no room
    assumptions: list[str]  # what was estimated rather than given
    pattern_id: NotRequired[str | None]
    delivery: NotRequired[str | None]  # in_person or online
    teacher_ids: NotRequired[list[str]]  # teachers who may teach it
    enrollment_status: NotRequired[str]  # where its student number came from
    unmodeled_student_count: NotRequired[int]
    # Graduation projects and field training: no class times and no room.
    room_free_activity: NotRequired[bool]
    activity_type: NotRequired[str]  # constants.GRADUATION_PROJECT or constants.FIELD_TRAINING
    # Where the section came from in the teaching reference (data/massar_section_templates.json).
    audience: NotRequired[str]
    source: NotRequired[dict[str, Any]]
    source_room: NotRequired[str | None]
    source_start: NotRequired[int | None]
    sources: NotRequired[list[dict[str, Any]]]
    teacher_source: NotRequired[str]
    meeting_pattern_status: NotRequired[str]
    room_requirement_status: NotRequired[str]
    room_requirement_evidence: NotRequired[str]


class Group(TypedDict):
    """Students who take the same courses and must be able to attend them all."""

    id: str
    students: int
    course_codes: list[str]
    section_ids: list[str]  # the sections of those courses they may be placed in
    status: str  # where the group came from (course requests or the forecast)
    splittable: NotRequired[bool]  # its students may go to different sections
    # Forecast groups only: the cohort and study year the group was projected from.
    program_id: NotRequired[str]
    program_name: NotRequired[str]
    cohort_id: NotRequired[str]
    parent_cohort_id: NotRequired[str]
    study_path_id: NotRequired[str]
    study_year: NotRequired[int]
    study_semester: NotRequired[int]
    intake_year: NotRequired[int]
    intake_semester: NotRequired[int]
    progression_offset: NotRequired[int]
    prerequisite_level: NotRequired[int]
    credit_hours: NotRequired[int]
    assumed_completed_course_codes: NotRequired[list[str]]
    course_evidence: NotRequired[list[dict[str, Any]]]
    requirements_source: NotRequired[str]
    basis: NotRequired[str]


class ClashPair(TypedDict):
    """Two courses in different requests that share students (keep them at different times)."""

    course_codes: list[str]
    students: int


class CourseRequest(TypedDict):
    """Students mode: the courses one student, or several with the same list, ask for."""

    id: str
    students: int
    course_codes: list[str]
    pool_source_ids: NotRequired[dict[str, str]]  # course -> the reference section whose pool to use
    avoid_clash_with: NotRequired[list[ClashPair]]


class Assignment(TypedDict):
    """Where and when one section meets in a timetable, and who teaches it."""

    event_id: str
    source_ids: list[str]
    start: int
    room_id: str | None
    meetings: list[TimeBlock]
    teacher_id: NotRequired[str | None]


class Supervision(TypedDict):
    """One teacher supervising one graduation-project team."""

    section_id: str
    teacher_id: str
    weekly_minutes: int
