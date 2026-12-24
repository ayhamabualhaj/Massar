"""Give every exam a time with a constraint solver (OR-Tools CP-SAT, as the college uses).

Rules that always hold:
- every exam gets exactly one time;
- no student has two exams at the same time;
- no student has more than ``max_exams_per_day`` exams in one day;
- at each time, the computer exams fit in the free labs and the paper exams in the free
  classrooms. Several exams may share a time and a room.

Then, as far as possible: exams already in a saved schedule keep their time (students may know
it), and as few students as possible sit two exams on the same day.
"""

from dataclasses import dataclass

from ortools.sat.python import cp_model

from exam_optimizer.core.availability import seats
from exam_optimizer.core.students import groups, shared_students
from exam_optimizer.models.exams import Exam, Room, Slot
from massar_data.core.search import solve_within

KIND = {True: 'lab', False: 'classroom'}


@dataclass(frozen=True)
class Solution:
    times: dict[str, Slot]
    """Exam code -> its time."""
    same_day_students: int
    """Students who sit two exams on one day, counted once per pair of exams."""
    optimal: bool
    moved: tuple[str, ...] = ()
    """Exams of the saved schedule that could not keep their time."""


class NoSchedule(ValueError):
    """No schedule keeps every rule. The message says which rule to loosen."""


def obvious_problems(exams, slots, lists, max_per_day, free) -> list[str]:
    """Reasons no schedule can exist, found without solving."""
    if not slots:
        return ['the period has no exam days left (every day is off)']
    problems = []
    days = len({slot.day for slot in slots})
    biggest = max((len(own) for own in lists.values()), default=0)
    if biggest > len(slots):
        problems.append(f'a student has {biggest} exams but the period has only {len(slots)} exam times')
    if biggest > days * max_per_day:
        problems.append(
            f'a student has {biggest} exams but {days} exam days x {max_per_day} a day allow only {days * max_per_day}'
        )
    for exam in exams:
        most = max(seats(free[slot.index], exam.computer) for slot in slots)
        if exam.students > most:
            problems.append(
                f'{exam.code} has {exam.students} students but the free {KIND[exam.computer]}s seat at most {most} at one time'
            )
    return problems


def solve(
    exams: list[Exam],
    slots: list[Slot],
    lists: dict[str, tuple[str, ...]],
    free: dict[int, list[Room]],
    *,
    max_per_day: int,
    keep: dict[str, Slot | None] | None = None,
    seconds: float = 60,
    cores: int = 8,
    ram_mb: float | None = None,
    seed: int = 2026,
) -> Solution:
    """The best schedule found in ``seconds``, with ``cores`` and up to about ``ram_mb`` of RAM. ``free`` gives the rooms each slot can use.
    ``keep`` gives the time each exam of the saved schedule had (None when the period no longer has
    it): as few of them as possible move. Raises :class:`NoSchedule` when there is no schedule."""
    problems = obvious_problems(exams, slots, lists, max_per_day, free)
    if problems:
        raise NoSchedule('; '.join(problems))
    model = cp_model.CpModel()
    days = sorted({slot.day for slot in slots})
    at = {}
    for exam in exams:
        for slot in slots:
            if exam.students <= seats(free[slot.index], exam.computer):
                at[exam.code, slot.index] = model.new_bool_var(f'{exam.code}@{slot.index}')

    def placed(code, slot):
        return at.get((code, slot.index), 0)

    on_day = {
        (e.code, day): sum(placed(e.code, s) for s in slots if s.day == day) for e in exams for day in days
    }
    for exam in exams:
        model.add_exactly_one(at[exam.code, s.index] for s in slots if (exam.code, s.index) in at)
    for own in groups(lists):
        if len(own) > 1:
            for slot in slots:
                model.add_at_most_one(at[code, slot.index] for code in own if (code, slot.index) in at)
        if len(own) > max_per_day:
            for day in days:
                model.add(sum(on_day[code, day] for code in own) <= max_per_day)
    for slot in slots:
        for lab in (True, False):
            model.add(
                sum(e.students * placed(e.code, slot) for e in exams if e.computer == lab)
                <= seats(free[slot.index], lab)
            )

    penalty = []
    pairs = shared_students(lists)
    for (first, second), students in pairs.items():
        for day in days:
            together = model.new_bool_var(f'{first}+{second}@{day}')
            model.add(on_day[first, day] + on_day[second, day] - 1 <= together)
            penalty.append(students * together)
    # Keeping one saved time matters more than all the same-day pairs together.
    keep = {e.code: keep[e.code] for e in exams if e.code in keep} if keep else {}
    stays = [placed(code, slot) for code, slot in keep.items() if slot is not None]
    model.minimize(sum(penalty) - (1 + pairs.total()) * sum(stays))
    for code, slot in keep.items():
        if slot is not None and (code, slot.index) in at:
            model.add_hint(at[code, slot.index], 1)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = seconds
    solver.parameters.random_seed = seed
    solver.parameters.num_workers = cores
    status, out_of_ram = solve_within(solver, model, ram_mb)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        if out_of_ram and status != cp_model.INFEASIBLE:
            raise NoSchedule(
                f'the search reached its RAM limit ({ram_mb:g} MB) before finding a schedule. '
                'Raise the exam ram_mb in massar_data/input/limits.json.'
            )
        reason = 'there is none' if status == cp_model.INFEASIBLE else f'none found in {seconds:g} seconds'
        raise NoSchedule(
            f'no schedule keeps every rule ({reason}). Try a longer period, fewer weekdays or dates off, '
            'more start times, or a higher max_exams_per_day.'
        )
    times = {code: slot for (code, index), var in at.items() if solver.value(var) for slot in [slots[index]]}
    same_day = sum(n for (first, second), n in pairs.items() if times[first].day == times[second].day)
    moved = tuple(code for code, slot in keep.items() if times[code] != slot)
    return Solution(times, same_day, status == cp_model.OPTIMAL, moved)
