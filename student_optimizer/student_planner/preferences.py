"""Nonnegative week penalties. Only the two requested objectives are built."""
from itertools import combinations


class Week:
    """Build day indicators and exact CP-SAT expressions for the ranked preferences."""

    def __init__(self, selection):
        self.selection = selection
        self.model = selection.model
        self.choices = selection.choices
        self.campus = {
            day: self._maximum([self.choices[e.section.id] for e in events if e.section.building])
            for day, events in selection.days.items()
        }

    def _maximum(self, values, upper=1):
        if not values:
            return self.model.new_constant(0)
        var = self.model.new_int_var(0, upper, "")
        self.model.add_max_equality(var, values)
        return var

    def _span(self, events):
        active = self._maximum([self.choices[e.section.id] for e in events])
        latest = [e.meeting.end * self.choices[e.section.id] for e in events]
        earliest = [(1440 - e.meeting.start) * self.choices[e.section.id] for e in events]
        return self._maximum(latest, 1440) + self._maximum(earliest, 1440) - 1440 * active

    def _lunch(self, events, pref):
        # A free interval can begin at the window start or immediately after a meeting.
        starts = {pref.start} | {e.meeting.end for e in events
                                 if pref.start < e.meeting.end <= pref.end - pref.minutes}
        blocked = []
        for start in starts:
            choices = [self.choices[e.section.id] for e in events
                       if e.meeting.start < start + pref.minutes and start < e.meeting.end]
            blocked.append(self._maximum(choices))
        missed = self.model.new_bool_var("")
        self.model.add_min_equality(missed, blocked)
        return missed

    def _both(self, a, b):
        both = self.model.new_bool_var("")
        self.model.add_min_equality(both, [a, b])
        return both

    def _demanding(self, events, demanding):
        present = [self._maximum([self.choices[e.section.id] for e in events
                                  if e.section.code == code]) for code in sorted(demanding)]
        return sum(self._both(a, b) for a, b in combinations(present, 2))

    def penalty(self, pref, demanding):
        """Return a penalty and a safe bound for lexicographic objective weighting."""
        kind = pref.kind
        if kind == "fewest_campus_days":
            return sum(self.campus.values()), 7
        costs = []
        event_count = 0
        for day, events in self.selection.days.items():
            event_count += len(events)
            if kind in {"preferred_days", "days_off"}:
                if (day in pref.days) == (kind == "days_off"):
                    costs.append(self._maximum([self.choices[e.section.id] for e in events]))
            elif kind == "time_window":
                for event in events:
                    start, end = event.meeting.start, event.meeting.end
                    inside = max(0, min(end, pref.end) - max(start, pref.start))
                    costs.append((end - start - inside) * self.choices[event.section.id])
            elif kind == "short_gaps":
                taught = sum((e.meeting.end - e.meeting.start) * self.choices[e.section.id]
                             for e in events)
                costs.append(self._span(events) - taught)
            elif kind == "lighter_days":
                costs.append(self._span(events))
            elif kind == "lunch_break":
                costs.append(self._lunch(events, pref))
            elif kind == "fewer_back_to_back":
                costs.extend(self._both(self.choices[a.section.id], self.choices[b.section.id])
                             for a, b in combinations(events, 2)
                             if a.meeting.end == b.meeting.start)
            elif kind == "spread_demanding":
                costs.append(self._demanding(events, demanding))
            else:
                raise ValueError("نوع التفضيل غير معروف.")
        if kind == "lighter_days":
            return self._maximum(costs, 1440), 1440
        upper = max(7 * 1440, event_count, 7 * len(demanding) ** 2)
        return sum(costs), upper


def exclude_similar(week, selected):
    """If the campus days match, require changes in at least two chosen sections."""
    days = {m.day for s in selected if s.building for m in s.meetings}
    same_days = [flag if d in days else flag.Not() for d, flag in week.campus.items()]
    unchanged = sum(week.choices[s.id] for s in selected)
    week.model.add(unchanged <= len(selected) - 2).only_enforce_if(same_days)
