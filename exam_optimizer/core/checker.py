"""Check a finished exam schedule against every rule, apart from the solver that made it."""

from collections import Counter, defaultdict

from exam_optimizer.models.exams import Exam, Placement, Room


def problems(
    placements: list[Placement],
    exams: list[Exam],
    lists: dict[str, tuple[str, ...]],
    rooms: list[Room],
    max_per_day: int,
) -> list[str]:
    """Every broken rule, or an empty list."""
    found = []
    placed = Counter(p.exam.code for p in placements)
    for exam in exams:
        if placed[exam.code] != 1:
            found.append(f'{exam.code} is placed {placed[exam.code]} times')
    time_of = {p.exam.code: p.slot for p in placements}
    for student, own in lists.items():
        times = Counter(time_of[code].index for code in own if code in time_of)
        if any(count > 1 for count in times.values()):
            found.append(f'{student} has two exams at the same time')
        days = Counter(time_of[code].day for code in own if code in time_of)
        busy = [str(day) for day, count in days.items() if count > max_per_day]
        if busy:
            found.append(f'{student} has more than {max_per_day} exams on {", ".join(busy)}')
    capacity = {room.room_id: room.capacity for room in rooms}
    used = defaultdict(int)
    for placement in placements:
        if sum(share.students for share in placement.rooms) != placement.exam.students:
            found.append(f'{placement.exam.code}: not every student has a seat')
        for share in placement.rooms:
            used[placement.slot.index, share.room_id] += share.students
    for (_, room_id), students in used.items():
        if students > capacity.get(room_id, 0):
            found.append(f'room {room_id} has {students} students for {capacity.get(room_id, 0)} seats')
    return found
