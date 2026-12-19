"""Check a published timetable against every student record.

For each student this takes the course list the timetable was built for (the same choice as
``core/demand.py``) and asks the planner for a week with all of those courses, using the real
sections. The report says how many students get their full list and, for the rest, which
courses stop them. A student who cannot get the exact list is tried again with swaps, as at
real registration: the courses that stop them are dropped one at a time and the planner fills
the term from the student's other eligible offered courses ("full with swaps"). Seats are compared per course (students who want it against the seats in
its sections), because in this check each student picks sections on their own; real
registration fills sections one student after another.

    python -m student_optimizer.cli.check

The report goes to massar_data/output/student/timetable_check.csv. The timetable it checked
(college + outside sections) is kept in output/checked_university_timetable.csv.

The check itself is in ``student_optimizer/core/timetable_check.py``.
"""
import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

from massar_data import output_folder
from student_optimizer.adapters.students import load_catalog, read_students
from student_optimizer.adapters.university import (
    COLLEGE_TIMETABLE,
    load_university_timetable,
    seats_by_course,
    write_university_timetable,
)
from student_optimizer.core.demand import course_requests
from student_optimizer.core.timetable_check import (
    FULL,
    NONE,
    NOTHING,
    PARTIAL,
    SWAPPED,
    check_student,
    seat_shortages,
    swap_student,
)

STUDENT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = output_folder("student") / "timetable_check.csv"
DEFAULT_CHECKED = STUDENT_DIR / "output" / "checked_university_timetable.csv"


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Check a published timetable against every student record.")
    parser.add_argument("--students", type=Path, default=None,
                        help="a folder of student files instead of massar_data/input/students.json")
    parser.add_argument("--timetable", type=Path, default=COLLEGE_TIMETABLE,
                        help="the college timetable.csv to check (default: the published one)")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT,
                        help="the report, CSV (default: massar_data/output/student/timetable_check.csv)")
    parser.add_argument("--checked", type=Path, default=DEFAULT_CHECKED,
                        help="where to keep the timetable that was checked "
                             "(default: output/checked_university_timetable.csv)")
    args = parser.parse_args(argv)
    try:
        catalog = load_catalog()
        _, choices = course_requests(catalog, read_students(args.students))
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.checked.parent.mkdir(parents=True, exist_ok=True)
        combined = write_university_timetable(args.checked, college_timetable=args.timetable)
        table = load_university_timetable(combined)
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
    print("With swaps (dropping the courses that stop them, taking other eligible ones):")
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
