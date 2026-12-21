"""Seat each exam in rooms once its time is known.

The solver only made sure the students at one time fit in all rooms together. Here each
exam takes the smallest room that holds all its students; an exam too large for any free
room is split over the largest free rooms. A room can hold two exams when there is space.
"""

from exam_optimizer.models.exams import Placement, Room, RoomShare


def seat(placements: list[Placement], rooms: list[Room]) -> list[Placement]:
    """The same placements with their rooms filled in."""
    by_time, result = {}, []
    for placement in placements:
        by_time.setdefault(placement.slot.index, []).append(placement)
    for group in by_time.values():
        free = {room.room_id: room.capacity for room in rooms}
        names = {room.room_id: room.name for room in rooms}
        for placement in sorted(group, key=lambda p: (-p.exam.students, p.exam.code)):
            left, shares = placement.exam.students, []
            while left:
                fits = [r for r, seats in free.items() if seats >= left]
                if fits:
                    room_id = min(fits, key=lambda r: (free[r], r))
                else:
                    room_id = max((r for r in free if free[r]), key=lambda r: (free[r], r), default=None)
                    if room_id is None:
                        raise ValueError(
                            f'not enough seats at {placement.slot.day} for {placement.exam.code}'
                        )
                taken = min(left, free[room_id])
                free[room_id] -= taken
                left -= taken
                shares.append(RoomShare(room_id, names[room_id], taken))
            result.append(Placement(placement.exam, placement.slot, tuple(shares)))
    return sorted(result, key=lambda p: (p.slot.index, p.exam.code))
