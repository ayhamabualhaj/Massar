"""The input contract: the shape of every file in ``massar_input/data/``.

These models are the one definition of the data the database sends. The JSON Schemas in
``massar_input/schemas/`` are generated from them (``python -m massar_input schemas``), the check
(``python -m massar_input check``) validates with them, and both optimizers read through them.

Each file is one JSON object: ``{"schema_version": 1, "<items>": [...]}``.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

SCHEMA_VERSION = 1
"""Raise this when a change to the format would break older readers."""

CourseCode = Annotated[str, StringConstraints(pattern=r'^\d{7}$')]
"""Seven digits, kept as text so leading zeros survive: ``"0612102"``."""
Identifier = Annotated[str, StringConstraints(pattern=r'^[A-Za-z0-9_-]{1,64}$')]
"""An opaque ID: letters, digits, ``_`` and ``-``."""
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Hours = Annotated[float, Field(ge=0, le=60)]

PlanCategory = Literal['جامعة إجباري', 'جامعة اختياري', 'كلية إجباري', 'تخصص إجباري', 'تخصص اختياري']
CourseKind = Literal['lecture', 'lab', 'field_training', 'graduation_project']
CourseRoom = Literal['classroom', 'lab', 'both', 'online', 'no_room']
Rank = Literal['مدرس', 'دكتور', 'أستاذ دكتور']
AttemptStatus = Literal['passed', 'failed', 'in_progress', 'unknown']


class Record(BaseModel):
    """Every record rejects unknown fields and wrong types ("1" is not true, "15" is not 15), so a
    mistake is an error, not a silent guess."""

    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)


# courses.json


class Course(Record):
    """One course of the university catalog that appears in at least one study plan."""

    code: CourseCode
    name: Text
    credit_hours: int = Field(ge=0, le=30)
    kind: CourseKind = Field(
        'lecture', description='lab, field_training and graduation_project are taught differently.'
    )
    scheduled_by_college: bool = Field(
        False, description='True for the courses the IT college itself timetables (the old courses.csv list).'
    )
    offered: bool = Field(
        False, description='Offered this term. Only used when scheduled_by_college is true.'
    )
    room: CourseRoom | None = Field(
        None,
        description='Where the course meets. Blank keeps the room type of its historical sections. '
        'Only used when scheduled_by_college is true.',
    )
    outside_department: Identifier | None = Field(
        None, description='The faculty that teaches it for the college (for example science), or null.'
    )
    outside_needs_lab: bool = Field(False, description='The outside course needs a lab, not a classroom.')

    @model_validator(mode='after')
    def _one_owner(self):
        if self.scheduled_by_college and self.outside_department:
            raise ValueError('a course is either scheduled by the college or taught outside it, not both')
        if self.outside_needs_lab and not self.outside_department:
            raise ValueError('outside_needs_lab needs an outside_department')
        return self


class CoursesFile(Record):
    schema_version: Literal[1]
    courses: list[Course]


# programs.json


class Prerequisite(Record):
    code: CourseCode
    concurrent_allowed: bool = Field(False, description='May be taken in the same term as the course.')


class PlanCourse(Record):
    """One course in a program's study plan."""

    code: CourseCode
    category: PlanCategory
    elective_basket: Text | None = Field(None, description='The university elective group, or null.')
    prerequisites: list[Prerequisite] = []
    minimum_completed_hours: int | None = Field(
        None, ge=0, description='Hours a student must have passed first.'
    )


class Program(Record):
    """A major and its study plan. The order of ``courses`` is the plan's order."""

    program_id: Identifier
    name: Text
    plan_year: int = Field(ge=2000, le=2100)
    courses: list[PlanCourse]


class ProgramsFile(Record):
    schema_version: Literal[1]
    programs: list[Program]


# students.json


class Attempt(Record):
    course_code: CourseCode
    status: AttemptStatus


class Student(Record):
    student_id: Identifier
    program_id: Identifier
    previously_enrolled: list[Attempt] = Field(
        [], description='Every earlier attempt, oldest first. A course can appear more than once.'
    )


class StudentsFile(Record):
    schema_version: Literal[1]
    students: list[Student]


# teachers.json


class Teacher(Record):
    teacher_id: Identifier
    name: Text
    active: bool
    rank: Rank
    base_weekly_hours: Hours | None = Field(None, description='Null takes the rank default: 15, 12 or 9.')
    max_extra_hours: Hours | None = Field(None, description='Null takes the default of 6.')
    wants_extra_hours: bool = Field(True, description='False limits the teacher to the base load.')
    courses: list[CourseCode] = Field([], description='The college courses this teacher can teach.')


class TeachersFile(Record):
    schema_version: Literal[1]
    teachers: list[Teacher]


# rooms.json


class Room(Record):
    room_id: Identifier
    name: Text
    type: Identifier = Field(description='classroom or computer_lab.')
    capacity: int = Field(gt=0, le=100000)
    building: Identifier | None = None
    capacity_status: Identifier | None = None


class RoomsFile(Record):
    schema_version: Literal[1]
    rooms: list[Room]


FILES = {
    'courses.json': CoursesFile,
    'programs.json': ProgramsFile,
    'students.json': StudentsFile,
    'teachers.json': TeachersFile,
    'rooms.json': RoomsFile,
}
"""Every file of ``massar_input/data/`` and the model it must match."""


@dataclass(frozen=True)
class InputData:
    """Everything in ``massar_input/data/``, checked. Lists keep the order of their files."""

    folder: Path
    courses: tuple[Course, ...]
    programs: tuple[Program, ...]
    students: tuple[Student, ...]
    teachers: tuple[Teacher, ...]
    rooms: tuple[Room, ...]
    fingerprint: str
    """SHA-256 of the five files, so a run can record exactly which data it used."""
