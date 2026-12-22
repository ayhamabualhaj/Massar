"""Seat each exam in rooms once its time is known.

The solver made sure that, at each time, the computer exams fit in the free labs and the paper
exams in the free classrooms. Here each exam takes the smallest free room of its kind that
holds all its students; an exam too large for one room is split over the largest. A room may
hold several exams at once (mixing) while it has seats left.
"""

from exam_optimizer.models.exams import Placement, Room, RoomShare


def seat(placements: list[Placement], free: dict[int, list[Room]]) -> list[Placement]:
    """The same placements with their rooms filled in. ``free`` gives the rooms each slot can use."""
    by_time, result = {}, []
    for placement in placements:
        by_time.setdefault(placement.slot.index, []).append(placement)
    for index, group in by_time.items():
        rooms = free[index]
        left_in = {room.room_id: room.capacity for room in rooms}
        names = {room.room_id: room.name for room in rooms}
        for placement in sorted(group, key=lambda p: (-p.exam.students, p.exam.code)):
            kind = {room.room_id for room in rooms if room.lab == placement.exam.computer}
            left, shares = placement.exam.students, []
            while left:
                fits = [r for r in kind if left_in[r] >= left]
                if fits:
                    room_id = min(fits, key=lambda r: (left_in[r], r))
                else:
                    room_id = max(
                        (r for r in kind if left_in[r]), key=lambda r: (left_in[r], r), default=None
                    )
                    if room_id is None:
                        raise ValueError(
                            f'not enough seats at {placement.slot.day} for {placement.exam.code}'
                        )
                taken = min(left, left_in[room_id])
                left_in[room_id] -= taken
                left -= taken
                shares.append(RoomShare(room_id, names[room_id], taken))
            result.append(Placement(placement.exam, placement.slot, tuple(shares)))
    return sorted(result, key=lambda p: (p.slot.index, p.exam.code))
