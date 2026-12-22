"""Which rooms each exam time can use.

During finals every room is free. While lectures still run (midterms,
``rooms_busy_with_lectures``), a room is not used at a time when the weekly college timetable
has a lecture in it on that weekday. Students' own lectures do not matter: a student may miss
a lecture to sit an exam.
"""

from exam_optimizer.core.calendar import weekday
from exam_optimizer.models.exams import Lecture, Room, Slot


def free_rooms(slots: list[Slot], rooms: list[Room], lectures: list[Lecture] | None) -> dict[int, list[Room]]:
    """Slot index -> the rooms free for the whole exam. ``lectures`` None means every room is free."""
    if lectures is None:
        return {slot.index: list(rooms) for slot in slots}
    free = {}
    for slot in slots:
        day = weekday(slot.day)
        busy = {
            lecture.room_id
            for lecture in lectures
            if lecture.weekday == day and lecture.start < slot.end and slot.start < lecture.end
        }
        free[slot.index] = [room for room in rooms if room.room_id not in busy]
    return free


def seats(rooms: list[Room], lab: bool) -> int:
    """The seats in the labs (``lab`` True) or in the classrooms."""
    return sum(room.capacity for room in rooms if room.lab == lab)
