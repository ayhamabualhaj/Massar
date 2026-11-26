"""Choose published sections and diagnose infeasible course combinations."""
from dataclasses import dataclass
from itertools import combinations

from ortools.sat.python import cp_model

from .loader import Meeting, Section


@dataclass(frozen=True)
class Event:
    meeting: Meeting
    section: Section


class Selection:
    """A course assumption activates exactly one of its published sections."""

    def __init__(self, table, courses):
        self.model = cp_model.CpModel()
        self.choices = {}
        self.sections = []
        self.days = {d: [] for d in range(1, 8)}
        self.assumptions = {}
        for code in courses:
            required = self.model.new_bool_var(f"required_{code}")
            self.assumptions[required.index] = code
            self.model.add_assumption(required)
            choices = []
            for section in table.sections.get(code, ()):
                chosen = self.model.new_bool_var(section.id)
                self.choices[section.id] = chosen
                choices.append(chosen)
                self.sections.append(section)
                for meeting in section.meetings:
                    self.days[meeting.day].append(Event(meeting, section))
            self.model.add(sum(choices) == required)
        for events in self.days.values():
            events.sort(key=lambda event: event.meeting)
            self._day_rules(events, table.travel)

    def _day_rules(self, events, travel):
        for first, second in combinations(events, 2):
            a, b = first.section, second.section
            left, right = first.meeting.end, second.meeting.start
            literals = [self.choices[a.id].Not(), self.choices[b.id].Not()]
            if left > right:
                self.model.add_bool_or(literals)
            elif a.building and b.building and a.building != b.building:
                if right - left < travel.get((a.building, b.building), 0):
                    # A stop at an intermediate building replaces this direct travel leg.
                    stops = [self.choices[e.section.id] for e in events if e.section.building
                             and left <= e.meeting.start and e.meeting.end <= right]
                    self.model.add_bool_or(literals + stops)

    def selected(self, solver):
        return [s for s in self.sections if solver.value(self.choices[s.id])]


def solve(model):
    """Return a proven optimum or infeasibility, never an unverified partial result."""
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    # A safety net only: real student problems solve in milliseconds.
    solver.parameters.max_time_in_seconds = 10.0
    status = solver.solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.INFEASIBLE):
        raise RuntimeError("تعذّر إكمال البحث عن جدول.")
    return solver, status == cp_model.OPTIMAL


def smallest_conflict(table, courses, problem, solver):
    """Use the sufficient core as an upper bound, then prove minimum cardinality."""
    core = [problem.assumptions[i] for i in solver.sufficient_assumptions_for_infeasibility()]
    # A smaller conflict can lie outside the solver's sufficient core.
    for size in range(1, len(core)):
        for subset in combinations(courses, size):
            _, feasible = solve(Selection(table, subset).model)
            if not feasible:
                return list(subset)
    return core
