"""Check a finished exam schedule against every rule, apart from the solver that made it."""

from collections import Counter, defaultdict
from itertools import combinations, pairwise

from exam_optimizer.models.exams import Exam, Placement, Room


def _overlap(first, second) -> bool:
    return first.day == second.day and first.start < second.end and second.start < first.end


def problems(
    placements: list[Placement],
    exams: list[Exam],
    lists: dict[str, tuple[str, ...]],
    free: dict[int, list[Room]],
    max_per_day: int,
) -> list[str]:
    """Every broken rule, or an empty list. ``free`` gives the rooms each slot can use."""
    found = []
    placed = Counter(p.exam.code for p in placements)
    for exam in exams:
        if placed[exam.code] != 1:
            found.append(f'{exam.code} is placed {placed[exam.code]} times')
    time_of = {p.exam.code: p.slot for p in placements}
    for student, own in lists.items():
        slots = sorted((time_of[code] for code in own if code in time_of), key=lambda s: (s.day, s.start))
        if any(_overlap(first, second) for first, second in pairwise(slots)):
            found.append(f'{student} has two exams at the same time')
        days = Counter(time_of[code].day for code in own if code in time_of)
        busy = [str(day) for day, count in days.items() if count > max_per_day]
        if busy:
            found.append(f'{student} has more than {max_per_day} exams on {", ".join(busy)}')
    used = defaultdict(int)
    for placement in placements:
        exam, index = placement.exam, placement.slot.index
        rooms = {room.room_id: room for room in free[index]}
        if sum(share.students for share in placement.rooms) != exam.students:
            found.append(f'{exam.code}: not every student has a seat')
        for share in placement.rooms:
            room = rooms.get(share.room_id)
            if room is None:
                found.append(f'{exam.code}: room {share.room_id} is not free at {placement.slot.day}')
            elif room.lab != exam.computer:
                found.append(f'{exam.code}: room {share.room_id} is the wrong kind of room')
            used[index, share.room_id] += share.students
    for (index, room_id), students in used.items():
        capacity = next((room.capacity for room in free[index] if room.room_id == room_id), 0)
        if students > capacity:
            found.append(f'room {room_id} has {students} students for {capacity} seats')
    slot_of = {p.slot.index: p.slot for p in placements}
    for (first, room_id), (second, other) in combinations(used, 2):
        if room_id == other and _overlap(slot_of[first], slot_of[second]):
            found.append(f'room {room_id} has overlapping exams on {slot_of[first].day}')
    return found
