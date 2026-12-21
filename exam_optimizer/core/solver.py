"""Give every exam a time with a constraint solver (OR-Tools CP-SAT, as the college uses).

Rules that always hold:
- every exam gets exactly one time;
- no student has two exams at the same time;
- no student has more than ``max_exams_per_day`` exams in one day;
- the students sitting at one time fit in the rooms (all rooms together).

Then, as far as possible: as few students as possible sit two exams on the same day.
"""

from dataclasses import dataclass

from ortools.sat.python import cp_model

from exam_optimizer.core.students import groups, shared_students
from exam_optimizer.models.exams import Exam, Slot


@dataclass(frozen=True)
class Solution:
    times: dict[str, Slot]
    """Exam code -> its time."""
    same_day_students: int
    """Students who sit two exams on one day, counted once per pair of exams."""
    optimal: bool


class NoSchedule(ValueError):
    """No schedule keeps every rule. The message says which rule to loosen."""


def obvious_problems(exams, slots, lists, max_per_day, seats) -> list[str]:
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
        if exam.students > seats:
            problems.append(f'{exam.code} has {exam.students} students but all rooms together seat {seats}')
    return problems


def solve(
    exams: list[Exam],
    slots: list[Slot],
    lists: dict[str, tuple[str, ...]],
    *,
    max_per_day: int,
    seats: int,
    seconds: float = 60,
    seed: int = 2026,
) -> Solution:
    """The best schedule found in ``seconds``. Raises :class:`NoSchedule` when there is none."""
    problems = obvious_problems(exams, slots, lists, max_per_day, seats)
    if problems:
        raise NoSchedule('; '.join(problems))
    model = cp_model.CpModel()
    days = sorted({slot.day for slot in slots})
    at = {(e.code, s.index): model.new_bool_var(f'{e.code}@{s.index}') for e in exams for s in slots}
    on_day = {
        (e.code, day): sum(at[e.code, s.index] for s in slots if s.day == day) for e in exams for day in days
    }
    for exam in exams:
        model.add_exactly_one(at[exam.code, s.index] for s in slots)
    for own in groups(lists):
        if len(own) > 1:
            for slot in slots:
                model.add_at_most_one(at[code, slot.index] for code in own)
        if len(own) > max_per_day:
            for day in days:
                model.add(sum(on_day[code, day] for code in own) <= max_per_day)
    for slot in slots:
        model.add(sum(exam.students * at[exam.code, slot.index] for exam in exams) <= seats)

    penalty = []
    for (first, second), students in shared_students(lists).items():
        for day in days:
            together = model.new_bool_var(f'{first}+{second}@{day}')
            model.add(on_day[first, day] + on_day[second, day] - 1 <= together)
            penalty.append(students * together)
    model.minimize(sum(penalty))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = seconds
    solver.parameters.random_seed = seed
    solver.parameters.num_workers = 8
    status = solver.solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        reason = 'there is none' if status == cp_model.INFEASIBLE else f'none found in {seconds:g} seconds'
        raise NoSchedule(
            f'no schedule keeps every rule ({reason}). Try a longer period, fewer weekdays off, '
            'fewer days off, or a higher max_exams_per_day.'
        )
    times = {e.code: next(s for s in slots if solver.value(at[e.code, s.index])) for e in exams}
    return Solution(times, round(solver.objective_value), status == cp_model.OPTIMAL)
