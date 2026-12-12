"""Choose published sections and diagnose infeasible course combinations."""
from dataclasses import dataclass
from itertools import combinations

from ortools.sat.python import cp_model

from student_planner.models.timetable import Meeting, Section


@dataclass(frozen=True)
class Event:
    meeting: Meeting
    section: Section


class Selection:
    """A course assumption activates exactly one of its published sections."""

    def __init__(self, table, courses, required=None):
        self.model = cp_model.CpModel()
        self.choices = {}
        self.sections = []
        self.days = {d: [] for d in range(1, 8)}
        self.assumptions = {}
        self.enrolled = {}
        for code in courses:
            enrolled = self.model.new_bool_var(f"enrolled_{code}")
            self.enrolled[code] = enrolled
            if required is None or code in required:
                self.assumptions[enrolled.index] = code
                self.model.add_assumption(enrolled)
            choices = []
            sections = ((table.activities[code],) if code in table.activities
                        else table.sections.get(code, ()))
            for section in sections:
                chosen = self.model.new_bool_var(section.id)
                self.choices[section.id] = chosen
                choices.append(chosen)
                self.sections.append(section)
                for meeting in section.meetings:
                    self.days[meeting.day].append(Event(meeting, section))
            self.model.add(sum(choices) == enrolled)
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

    def term_load(self, table, request):
        """Constrain the term load and return its distance from the preferred credit total."""
        count = sum(self.enrolled.values())
        total = sum(table.credits[c] * take for c, take in self.enrolled.items())
        self.model.add(count >= 1)
        self.model.add(total <= request.max_credits)
        training = [self.enrolled[c] for c, s in table.activities.items()
                    if c in self.enrolled and s.kind == "field_training"]
        for take in training:
            self.model.add(count == 1).only_enforce_if(take)
        self.model.add(total >= request.min_credits).only_enforce_if([v.Not() for v in training])
        measured = total
        if request.college_limits:
            # College (IT) courses alone have their own range, and may carry the target.
            types = table.course_types
            measured = sum(table.credits[c] * take for c, take in self.enrolled.items()
                           if types.get(c, "college") == "college")
            low, high = request.college_limits
            self.model.add(measured <= high)
            self.model.add(measured >= low).only_enforce_if([v.Not() for v in training])
            if request.college_target and request.load_rule == "first_year":
                # A first year aims at college hours alone: related courses (calculus,
                # physics, ...) join only when requested, or a neat week could pull one in.
                for code, take in self.enrolled.items():
                    if types.get(code) == "related" and code not in request.courses:
                        self.model.add(take == 0)
            elif not request.college_target:
                measured = total
        target = request.target_credits
        if target is None:
            target = (request.min_credits + request.max_credits) // 2
        distance = self.model.new_int_var(0, request.max_credits, "credit_distance")
        self.model.add_abs_equality(distance, measured - target)
        return distance

    def conflicting_requests(self, solver):
        """Find the fewest pins that prevent any otherwise valid automatic term."""
        core = [self.assumptions[i] for i in solver.sufficient_assumptions_for_infeasibility()]
        for size in range(len(core)):
            for subset in combinations(self.assumptions.values(), size):
                self.model.clear_assumptions()
                self.model.add_assumptions([self.enrolled[c] for c in subset])
                _, feasible = solve(self.model)
                if not feasible:
                    return list(subset)
        return core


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
