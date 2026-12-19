"""What the course choice needs to know, and what it returns for one student."""
from dataclasses import dataclass

from student_optimizer.models.timetable import Timetable


@dataclass(frozen=True)
class Catalog:
    """The degree plans with no sections, and the college facts the course choice needs."""

    table: Timetable
    kinds: dict[str, str]              # code -> lab, field_training or graduation_project
    timetable_courses: frozenset[str]  # courses the college timetable schedules
    elective_credits: dict[str, int]   # program -> major-elective hours its students need
    plan_hours: dict[str, int]         # program -> hours needed to graduate


@dataclass(frozen=True)
class Choice:
    courses: tuple[str, ...]  # every chosen college and related course
    hours: int                # their credit hours
    rule: str                 # the term-load rule that set the hours ("graduated" if none)
