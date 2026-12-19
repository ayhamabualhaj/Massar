"""Can each student get their whole course list in the new timetable? And if not, what helps?"""
from collections import Counter

from student_optimizer.core.planner import plan
from student_optimizer.core.request import parse_request

FULL, PARTIAL, NONE, NOTHING = "full", "missing courses", "no schedule", "nothing to take"
SWAPPED = "full with swaps"


def check_student(table, record, wanted):
    """Plan the week with every wanted course; return (status, missing courses, reason)."""
    if not wanted:
        return NOTHING, (), ""
    row = dict(record, requested_courses=list(wanted))
    try:
        result = plan(table, parse_request(row))
    except ValueError as error:
        return NONE, tuple(wanted), str(error)
    if result["status"] != "infeasible" and result["options"]:
        got = {s["code"] for s in result["options"][0]["sections"]}
        missing = tuple(c for c in wanted if c not in got)
        return (PARTIAL if missing else FULL), missing, ""
    conflict = result.get("conflict", {})
    courses = tuple(conflict.get("courses") or wanted)
    return NONE, courses, conflict.get("explanation", "")


def swap_student(table, record, wanted, blocking):
    """Drop the courses that stop the student, one at a time, and let the planner fill the term.

    ``blocking`` are the courses the exact check named. Returns (dropped, added) when a week
    is found, or None when even the student's other eligible courses cannot fill a term.
    """
    keep, dropped = list(wanted), []
    stuck = [c for c in blocking if c in keep]
    while True:
        # Drop the last named course: with a clashing pair, keeping one of them is enough.
        code = stuck[-1] if stuck else (keep[-1] if keep else None)
        if code is None:
            return None
        keep.remove(code)
        dropped.append(code)
        try:
            result = plan(table, parse_request(dict(record, requested_courses=keep)))
        except ValueError:
            stuck = []
            continue
        if result["status"] != "infeasible" and result["options"]:
            got = {s["code"] for s in result["options"][0]["sections"]}
            return tuple(dropped), tuple(sorted(got.difference(wanted)))
        stuck = [c for c in result.get("conflict", {}).get("courses", ()) if c in keep]


def seat_shortages(seats, wanted_by_student):
    """Courses wanted by more students than their sections hold: code -> (wanted, seats)."""
    wanted = Counter(c for courses in wanted_by_student for c in courses)
    return {code: (count, seats[code]) for code, count in wanted.items()
            if seats[code] and count > seats[code]}
