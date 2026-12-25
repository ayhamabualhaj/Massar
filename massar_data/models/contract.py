"""The input contract: the shape of every file in ``massar_data/input/``.

These models are the one definition of the data the database sends. The JSON Schemas in
``massar_data/schemas/`` are generated from them (``python -m massar_data.cli.main schemas``), the check
(``python -m massar_data.cli.main check``) validates with them, and both optimizers read through them.

Each file is one JSON object: ``{"schema_version": 1, "<items>": [...]}``.
"""

from dataclasses import dataclass
from datetime import date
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

    @model_validator(mode='after')
    def _one_owner(self):
        if self.scheduled_by_college and self.outside_department:
            raise ValueError('a course is either scheduled by the college or taught outside it, not both')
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
    major_elective_credits: int = Field(
        ge=0,
        le=60,
        description='Credit hours of major electives (تخصص اختياري) a student must pass to graduate.',
    )
    university_elective_credits: int = Field(
        ge=0,
        le=60,
        description='Credit hours of university electives (جامعة اختياري) a student must pass to graduate.',
    )
    courses: list[PlanCourse]


class ProgramsFile(Record):
    schema_version: Literal[1]
    programs: list[Program]


# students.json


class Attempt(Record):
    course_code: CourseCode
    status: AttemptStatus


PreferenceKind = Literal[
    'preferred_days',
    'days_off',
    'time_window',
    'lunch_break',
    'max_day_span',
    'spread_demanding',
    'lighter_days',
    'fewest_campus_days',
    'short_gaps',
    'fewer_back_to_back',
]
Weekday = Annotated[int, Field(ge=1, le=7)]
ClockTime = (
    Annotated[str, StringConstraints(pattern=r'^\d{1,2}:\d{2}$')] | Annotated[int, Field(ge=0, le=1440)]
)


def _left_out(**field):
    """A field that is left out when it is not used. An explicit null is an error, also in the schema."""
    return Field(default=None, json_schema_extra=lambda schema: schema.pop('default', None), **field)


class Preference(Record):
    """One wish for the week. Which of the other fields a kind needs is checked by the student planner.
    A field the kind does not use is left out, never null."""

    kind: PreferenceKind
    enabled: bool = Field(True, description='false keeps the wish saved but unused.')
    days: list[Weekday] = _left_out(description='preferred_days, days_off: 1 = Sunday ... 7 = Saturday.')
    start: ClockTime = _left_out(description='time_window, lunch_break: "09:00" or minutes after midnight.')
    end: ClockTime = _left_out(description='time_window, lunch_break: "14:00" or minutes after midnight.')
    minutes: int = _left_out(
        ge=1, le=1440, description='max_day_span: the longest day; lunch_break: the break.'
    )


class CreditLimits(Record):
    min: int = Field(ge=0)
    max: int = Field(ge=0)


class StudentSettings(Record):
    """The student's choices, all of them: the backend holds the defaults and always sends every field.
    Null is allowed only where it has a meaning. Only the student planner reads these: the college's
    demand does not."""

    difficulty: Literal['easy', 'medium', 'hard'] = Field(description='The pace of the week.')
    requested_courses: list[CourseCode] = Field(
        description='Eligible courses the student wants for sure; empty means none chosen.'
    )
    demanding: list[CourseCode] = Field(
        description='Courses the student finds hard, to spread out; empty means none chosen.'
    )
    preferences: list[Preference] = Field(
        description='Wishes for the week, most important first; empty means none chosen.'
    )
    target_credits: Annotated[int, Field(ge=0)] | None = Field(
        description='The credit hours the student aims for; null means no personal target.'
    )
    credit_limits: CreditLimits | None = Field(
        description='Fixed bounds on the scheduled hours; null lets the year rules decide.'
    )
    outside_hours: Annotated[int, Field(ge=0)] | None = Field(
        description='University-course hours already planned this term; null means not known yet.'
    )


class Student(Record):
    student_id: Identifier
    program_id: Identifier
    previously_enrolled: list[Attempt] = Field(
        [], description='Every earlier attempt, oldest first. A course can appear more than once.'
    )
    settings: StudentSettings = Field(description="The student's own choices for planning their week.")


STUDENT_FILE = 'student.json'
"""Kept out of FILES: only the student planner reads it, and it is not in the fingerprint."""


class StudentFile(Record):
    """``student.json``: the one student whose week is planned. The backend knows whose data it sent."""

    program_id: Identifier
    previously_enrolled: list[Attempt] = Field(description='Every earlier attempt; empty for a new student.')
    settings: StudentSettings
    remaining_hours: Annotated[int, Field(ge=1)] | None = Field(
        None, description='Hours left to graduate. Left out or null: worked out from the study plan.'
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
    capacity_status: Identifier | None = None


class RoomsFile(Record):
    schema_version: Literal[1]
    rooms: list[Room]


# rules.json: the college's own rules, edited by the college in the front end.

Percent = Annotated[int, Field(ge=0, le=99)]
TimeLimit = Annotated[int, Field(gt=0, le=1440)] | Annotated[float, Field(gt=0, le=1440, allow_inf_nan=False)]


class Rules(Record):
    current_year: int = Field(
        ge=2000, le=2100, description='The year of the term being scheduled, such as 2026.'
    )
    current_semester: Literal[1, 2] = Field(description='The term being scheduled: 1 or 2.')
    extra_only_after_every_base_load_is_full: bool = Field(
        True, description='Base first: no teacher gets extra hours while another is still under base load.'
    )
    extra_hours_shared_evenly: bool = Field(
        True, description="Every teacher's extra hours stay within one section (3 hours) of the largest."
    )
    demand_source: Literal['forecast', 'students'] = Field(
        'forecast',
        description='forecast: project demand from major_students; students: from the student records.',
    )
    minimum_section_fill_percent: Percent = Field(
        20, description='A section is not opened below this share of its smallest suitable room.'
    )
    minimum_course_fill_percent: Percent = Field(
        0, description='A course with fewer students than this share of its smallest room is not opened.'
    )
    students_may_miss_courses: bool = Field(
        False, description='True lets the solver leave a student without a course that cannot fit.'
    )
    sections_may_have_no_teacher: bool = Field(
        False, description='True lets a section be published without a teacher when none is free.'
    )


class RulesFile(Record):
    schema_version: Literal[1]
    rules: Rules


# major_students.json: how many students each major has, edited by the college in the front end.


class MajorStudents(Record):
    program_id: Identifier
    students: int = Field(ge=0, le=100000)


class MajorStudentsFile(Record):
    schema_version: Literal[1]
    major_students: list[MajorStudents] = Field(
        description='How many students each major has; used by the forecast. One row for every program.'
    )


# outside_sections.json: the sections other faculties teach for the college's students.

Day = Annotated[int, Field(ge=1, le=7, description='1 = Sunday ... 7 = Saturday.')]
ClockTime = Annotated[str, StringConstraints(pattern=r'^([01]\d|2[0-3]):[0-5]\d$')]
"""A time of day as ``HH:MM`` on a 24-hour clock: ``"08:30"``, ``"14:00"``."""


class OutsideSection(Record):
    """One section of a course another faculty teaches for the college's students
    (calculus, physics, English for IT...). The student planner fits them into each week."""

    course_code: CourseCode = Field(description='A course in courses.json with an outside_department.')
    section_number: int = Field(ge=1, le=999)
    days: list[Day] = Field(min_length=1, description='The days it meets, at the same time each day.')
    start: ClockTime
    end: ClockTime
    room: Text = Field(description='The room or hall, as the student should read it.')
    teaching_location: Text = Field(description='The faculty or building where it is taught.')
    teacher: Text | None = Field(None, description='Null while the teacher is not known.')
    students: int | None = Field(None, ge=0, description='Students registered so far, or null.')
    max_students: int | None = Field(None, gt=0, description='Its seat limit, or null when not known.')
    note: Text | None = Field(
        None, description='Shown to the student, for example that the time is an estimate.'
    )

    @model_validator(mode='after')
    def _sensible(self):
        if self.end <= self.start:
            raise ValueError('end must be after start')
        if len(set(self.days)) != len(self.days):
            raise ValueError('a day is listed twice')
        return self


class OutsideSectionsFile(Record):
    schema_version: Literal[1]
    outside_sections: list[OutsideSection]


# exams.json: the exam profiles (midterm, final...), edited by the college in the front end.
# Read only by the exam planner, through load_exams(), so changing an exam date never changes
# the timetable's input.

ExamDate = Annotated[date, Field(strict=False, description='A date as YYYY-MM-DD.')]


class DateOff(Record):
    """One day inside the period with no exams: a holiday on an unusual day, a university event."""

    date: ExamDate
    reason: Text


class ExamProfile(Record):
    """One kind of exam period (midterm, final...) with every setting it needs. Every day inside
    the period has exams except the weekdays in weekdays_off (Friday and Saturday go there) and
    the dates in dates_off."""

    start_date: ExamDate = Field(description='The first day of the period.')
    end_date: ExamDate = Field(description='The last day of the period (included).')
    duration_minutes: int = Field(ge=15, le=300, description='How long each exam lasts.')
    start_times: list[ClockTime] | None = Field(
        None,
        description='The times an exam may start each day, such as the lecture blocks, at least one '
        'exam length apart. '
        'Null works them out from day_start, day_end and break_minutes.',
    )
    day_start: ClockTime = Field('09:00', description='When the first exam of a day may start.')
    day_end: ClockTime = Field('17:00', description='When the last exam of a day must be over.')
    break_minutes: int = Field(
        0, ge=0, le=240, description='The gap between two exams; 0 runs them back to back.'
    )
    weekdays_off: list[Day] = Field(
        [],
        description='Weekdays with no exams for the whole period, such as Friday (6) and Saturday (7): '
        '1 = Sunday ... 7 = Saturday.',
    )
    dates_off: list[DateOff] = Field([], description='Single days inside the period with no exams.')
    max_exams_per_day: int = Field(2, ge=1, le=10, description='The most exams one student may sit in a day.')
    rooms_busy_with_lectures: bool = Field(
        False,
        description='True while lectures still run (midterms): a room with a lecture at that time on '
        'that weekday in the college timetable is not used. Students may miss a lecture for an exam.',
    )
    computer_exams: list[CourseCode] = Field(
        [],
        description='Courses whose exam is on computers, held in labs. Every other exam is on paper, in classrooms.',
    )

    @model_validator(mode='after')
    def _sensible(self):
        if self.end_date < self.start_date:
            raise ValueError('end_date must not be before start_date')
        if len(set(self.weekdays_off)) != len(self.weekdays_off):
            raise ValueError('a weekday is listed twice in weekdays_off')
        days = [off.date for off in self.dates_off]
        if len(set(days)) != len(days):
            raise ValueError('a date is listed twice in dates_off')
        outside = sorted(str(day) for day in days if not self.start_date <= day <= self.end_date)
        if outside:
            raise ValueError(f'dates_off outside the period: {outside}')
        if len(set(self.computer_exams)) != len(self.computer_exams):
            raise ValueError('a course is listed twice in computer_exams')
        if self.start_times is not None:
            if not self.start_times or len(set(self.start_times)) != len(self.start_times):
                raise ValueError('start_times must list each time once, at least one')
            late = [
                t for t in self.start_times if int(t[:2]) * 60 + int(t[3:]) + self.duration_minutes > 24 * 60
            ]
            if late:
                raise ValueError(f'an exam starting at {late} ends after midnight')
            times = sorted(self.start_times)
            starts = [int(t[:2]) * 60 + int(t[3:]) for t in times]
            for i in range(1, len(starts)):
                if starts[i] - starts[i - 1] < self.duration_minutes:
                    raise ValueError(
                        f'start_times {times[i - 1]} and {times[i]} are closer than one exam '
                        f'({self.duration_minutes} minutes), so their exams would overlap'
                    )
            return self
        start = int(self.day_start[:2]) * 60 + int(self.day_start[3:])
        end = int(self.day_end[:2]) * 60 + int(self.day_end[3:])
        if end - start < self.duration_minutes:
            raise ValueError('no exam fits between day_start and day_end')
        return self


class ExamsFile(Record):
    schema_version: Literal[1]
    profiles: dict[Identifier, ExamProfile] = Field(
        min_length=1, description='Each exam profile by name, such as midterm and final.'
    )


EXAMS_FILE = 'exams.json'
"""Kept out of FILES: only the exam planner reads it (``load_exams``), and it is not in the fingerprint."""


# limits.json: how much of the computer each optimizer may use, edited by the admin.
# Read apart, through load_limits(), so changing a limit never changes the input fingerprint.

Cores = Annotated[int, Field(ge=1, le=256)]
RamMb = Annotated[int, Field(ge=512, le=1048576)]
CORES_TEXT = 'Processor cores the solver may use. More than the computer has means all it has.'
RAM_TEXT = 'The search stops when the program reaches this much RAM, in MB (1024 = 1 GB). Approximate.'


class CollegeLimits(Record):
    cores: Cores = Field(8, description=CORES_TEXT)
    ram_mb: RamMb = Field(16384, description=RAM_TEXT)
    time_limit_minutes: TimeLimit = Field(
        15, description='How long the college optimizer may prepare and search, in minutes (up to 24 hours).'
    )


class ExamLimits(Record):
    cores: Cores = Field(8, description=CORES_TEXT)
    ram_mb: RamMb = Field(4096, description=RAM_TEXT)
    time_limit_minutes: TimeLimit = Field(
        1, description='How long the exam solver may search, in minutes (up to 24 hours).'
    )


class StudentLimits(Record):
    cores: Cores = Field(1, description=CORES_TEXT)
    ram_mb: RamMb = Field(1024, description=RAM_TEXT + ' For one student.')
    time_limit_seconds: Annotated[int, Field(gt=0, le=3600)] = Field(
        10, description="How long planning one student's week may search, in seconds."
    )


class Limits(Record):
    college: CollegeLimits = Field(CollegeLimits(), description='The college timetable.')
    exam: ExamLimits = Field(ExamLimits(), description='The exam schedules.')
    student: StudentLimits = Field(
        StudentLimits(), description="One student's week; the same for every student."
    )


class LimitsFile(Record):
    schema_version: Literal[1]
    limits: Limits


LIMITS_FILE = 'limits.json'
"""Kept out of FILES: it may be missing, and it is not in the fingerprint (``load_limits``)."""


FILES = {
    'courses.json': CoursesFile,
    'programs.json': ProgramsFile,
    'students.json': StudentsFile,
    'teachers.json': TeachersFile,
    'rooms.json': RoomsFile,
    'rules.json': RulesFile,
    'major_students.json': MajorStudentsFile,
    'outside_sections.json': OutsideSectionsFile,
}
"""Every file of ``massar_data/input/`` and the model it must match."""


@dataclass(frozen=True)
class InputData:
    """Everything in ``massar_data/input/``, checked. Lists keep the order of their files."""

    folder: Path
    courses: tuple[Course, ...]
    programs: tuple[Program, ...]
    students: tuple[Student, ...]
    teachers: tuple[Teacher, ...]
    rooms: tuple[Room, ...]
    rules: Rules
    major_students: tuple[MajorStudents, ...]
    outside_sections: tuple[OutsideSection, ...]
    fingerprint: str
    """SHA-256 of the eight files (exams.json and limits.json are not among them), so a run can record exactly which data it used."""
