"""The published timetable as the planner sees it: sections, their meetings and the courses."""
from dataclasses import dataclass, field

UNTIMED_KINDS = {"graduation_project", "field_training"}
# Three course types: taught by the college, taught by another faculty for the
# program (calculus, physics, English for IT), or a university requirement/elective.
COURSE_TYPES = {"college": "مادة كلية", "related": "مادة مساندة من خارج الكلية",
                "university": "متطلب جامعة"}


@dataclass(frozen=True, order=True)
class Meeting:
    day: int
    start: int
    end: int


@dataclass(frozen=True)
class Section:
    id: str
    code: str
    name: str
    number: int
    kind: str
    delivery: str
    meetings: tuple[Meeting, ...]
    building: str | None
    room_id: str | None
    room_name: str | None
    teacher_id: str | None
    teacher_name: str | None
    planned_size: int


@dataclass
class Timetable:
    sections: dict[str, tuple[Section, ...]]
    credits: dict[str, int]
    names: dict[str, str]
    # Offered activities without class times (graduation project, field training).
    activities: dict[str, Section] = field(default_factory=dict)
    programs: dict[str, dict] = field(default_factory=dict)
    scheduling_scope: tuple[str, ...] = ()
    # Course code -> key of COURSE_TYPES. Codes missing here are college courses.
    course_types: dict[str, str] = field(default_factory=dict)
    # Program -> credit hours needed to graduate, so a student's hours left can be worked out.
    plan_hours: dict[str, int] = field(default_factory=dict)


def integer(value, low, high=None):
    """Exclude booleans and accept only integers within the given bounds."""
    return type(value) is int and value >= low and (high is None or value <= high)
