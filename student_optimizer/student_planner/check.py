"""Check a published timetable against every student record.

For each student this takes the course list the timetable was built for (the same choice as
``demand.py``) and asks the planner for a week with all of those courses, using the real
sections. The report says how many students get their full list and, for the rest, which
courses stop them. A student who cannot get the exact list is tried again with swaps, as at
real registration: the courses that stop them are dropped one at a time and the planner fills
the term from the student's other eligible offered courses ("full with swaps"). Seats are compared per course (students who want it against the seats in
its sections), because in this check each student picks sections on their own; real
registration fills sections one student after another.
"""
import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

from .demand import DEFAULT_STUDENTS, course_requests, load_catalog, read_students
from .loader import DEFAULT_COLLEGE
from .planner import plan
from .request import parse_request
from .university import COLLEGE_TIMETABLE, load_university_timetable, write_university_timetable

STUDENT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = STUDENT_DIR / "output" / "timetable_check.csv"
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


def seats_by_course(timetable_csv):
    """Each course's seats: the sum of its sections' maximum (الحد الأقصى للطلبة)."""
    seats = Counter()
    with Path(timetable_csv).open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            limit = row["الحد الأقصى للطلبة"].strip()
            if limit.isdigit():
                seats[row["رقم المادة"].strip()] += int(limit)
    return seats


def seat_shortages(seats, wanted_by_student):
    """Courses wanted by more students than their sections hold: code -> (wanted, seats)."""
    wanted = Counter(c for courses in wanted_by_student for c in courses)
    return {code: (count, seats[code]) for code, count in wanted.items()
            if seats[code] and count > seats[code]}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Check a published timetable against every student record.")
    parser.add_argument("--students", type=Path, default=DEFAULT_STUDENTS)
    parser.add_argument("--college", type=Path, default=DEFAULT_COLLEGE)
    parser.add_argument("--timetable", type=Path, default=COLLEGE_TIMETABLE,
                        help="the college timetable.csv to check (default: the published one)")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    try:
        catalog = load_catalog(args.college)
        _, choices = course_requests(catalog, read_students(args.students))
        args.output.parent.mkdir(parents=True, exist_ok=True)
        combined = write_university_timetable(
            args.output.with_name("checked_university_timetable.csv"),
            college_timetable=args.timetable)
        table = load_university_timetable(combined, args.college)
    except (OSError, ValueError, KeyError) as error:
        print(f"Timetable check: {error}", file=sys.stderr)
        return 2

    rows, statuses, blocking, dropped_count = [], Counter(), Counter(), Counter()
    for name, (record, request, choice, _) in sorted(choices.items()):
        status, missing, reason = check_student(table, record, choice.courses)
        statuses[status] += 1
        blocking.update(missing)
        dropped = added = ()
        if status in (NONE, PARTIAL):
            swap = swap_student(table, record, choice.courses, missing)
            if swap:
                dropped, added = swap
                dropped_count.update(dropped)
                statuses[SWAPPED] += 1
        rows.append([name, request.program_id, status, "; ".join(choice.courses),
                     "; ".join(missing), reason, "yes" if dropped else "no",
                     "; ".join(dropped), "; ".join(added)])
    short = seat_shortages(seats_by_course(combined),
                           [choice.courses for _, _, choice, _ in choices.values()])
    with args.output.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["student", "program", "status", "wanted_courses", "problem_courses",
                         "reason", "full_with_swaps", "dropped_courses", "added_courses"])
        writer.writerows(rows)

    total = sum(statuses[s] for s in (FULL, PARTIAL, NONE, NOTHING))
    print(f"Timetable check ({args.timetable}): {total} students.")
    for status in (FULL, PARTIAL, NONE, NOTHING):
        print(f"  {status}: {statuses[status]}")
    print(f"With swaps (dropping the courses that stop them, taking other eligible ones):")
    print(f"  {SWAPPED}: {statuses[SWAPPED]} of {statuses[NONE] + statuses[PARTIAL]}; "
          f"a full term for {statuses[FULL] + statuses[SWAPPED]} of "
          f"{total - statuses[NOTHING]} students")
    if dropped_count:
        print("Courses dropped most often in swaps:")
        for code, count in dropped_count.most_common(10):
            print(f"  {code} {table.names.get(code, '')}: {count} students")
    if blocking:
        print("Courses that stop the most students:")
        for code, count in blocking.most_common(10):
            print(f"  {code} {table.names.get(code, '')}: {count} students")
    if short:
        print("Courses with fewer seats than students who want them:")
        for code, (count, seats) in sorted(short.items(), key=lambda item: item[1][1] - item[1][0]):
            print(f"  {code} {table.names.get(code, '')}: {count} students, {seats} seats")
    print(f"Per student: {args.output}")
    return 0 if statuses[FULL] + statuses[NOTHING] == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
