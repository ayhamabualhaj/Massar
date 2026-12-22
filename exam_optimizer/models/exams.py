"""The shapes of the exam planner's data."""

from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True)
class Exam:
    """One exam: every section of a course sits it together."""

    code: str
    name: str
    students: int
    computer: bool = False
    """On computers, in a lab; otherwise on paper, in a classroom."""


@dataclass(frozen=True)
class Slot:
    """One time an exam can start: a day and the minutes after midnight it runs."""

    index: int
    day: date
    start: int
    end: int


@dataclass(frozen=True)
class RoomShare:
    """Part of an exam seated in one room."""

    room_id: str
    room_name: str
    students: int


@dataclass(frozen=True)
class Placement:
    """Where and when one exam is held."""

    exam: Exam
    slot: Slot
    rooms: tuple[RoomShare, ...] = field(default=())


@dataclass(frozen=True)
class Room:
    room_id: str
    name: str
    capacity: int
    lab: bool = False
    """A computer lab (computer exams); otherwise a classroom (paper exams)."""


@dataclass(frozen=True)
class Lecture:
    """A room taken by a lecture every week: the weekday (1 = Sunday) and the minutes it runs."""

    room_id: str
    weekday: int
    start: int
    end: int
