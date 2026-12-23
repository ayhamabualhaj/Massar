"""Confirm each student's courses against the published timetable.

The demand chose them before the timetable existed; this finds which ones each student can
really take. The exam planner reads the result.

For each student this takes the course list the timetable was built for (the same choice as
``student_optimizer/core/course_demand.py``) and asks the planner for a week with all of those courses, using the real
sections. The report says how many students get their full list and, for the rest, which
courses stop them. A student who cannot get the exact list is tried again with swaps, as at
real registration: the courses that stop them are dropped one at a time and the planner fills
the term from the student's other eligible offered courses ("full with swaps"). Seats are
compared per course (students who want it against the seats in its sections), because in this
check each student picks sections on their own; real registration fills sections one student
after another.

    .venv/bin/python scripts/exam/confirmed_courses.py

It exits with 0 when every student gets their courses, 3 when some cannot (a finding to read,
not a failure) and 2 when the data cannot be read. A crash exits with 1, as in any Python program.

The report goes to massar_data/output/student/confirmed_courses.csv. The published timetable
is checked as the planner reads it: with the outside sections, from the shared
massar_data/output/university_timetable.csv.

The check itself is in ``student_optimizer/core/timetable_check.py``.
"""
import argparse
import csv
import sys
import tempfile
from collections import Counter
from pathlib import Path

from massar_data import output_folder
from student_optimizer.adapters.files import replace_safely
from student_optimizer.adapters.students import load_catalog, read_students
from student_optimizer.adapters.university import (
    COLLEGE_TIMETABLE,
    load_university_timetable,
    seats_by_course,
    students_changed_since,
    university_timetable,
    write_university_timetable,
)
from student_optimizer.core.course_demand import course_requests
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

EXIT_SOME_STUDENTS_STOPPED = 3
DEFAULT_OUTPUT = output_folder("student") / "confirmed_courses.csv"


def _university_timetable(college_timetable):
    """The college timetable with the outside sections, as the planner reads it, and each
    course's seats in it.

    The published timetable is read from the shared massar_data/output/university_timetable.csv
    (rebuilt if out of date). Any other timetable is combined in a temporary folder, so the
    shared file always matches the published timetable.
    """
    if Path(college_timetable).resolve() == COLLEGE_TIMETABLE.resolve():
        combined = university_timetable()
        return load_university_timetable(combined), seats_by_course(combined)
    with tempfile.TemporaryDirectory() as folder:
        combined = write_university_timetable(Path(folder) / "university_timetable.csv",
                                              college_timetable=college_timetable)
        return load_university_timetable(combined), seats_by_course(combined)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Confirm each student's courses against the published timetable.")
    parser.add_argument("--timetable", type=Path, default=COLLEGE_TIMETABLE,
                        help="the college timetable.csv to check (default: the published one)")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT,
                        help="the report, CSV (default: massar_data/output/student/confirmed_courses.csv)")
    args = parser.parse_args(argv)
    try:
        catalog = load_catalog()
        _, choices = course_requests(catalog, read_students())
        table, seats = _university_timetable(args.timetable)
    except (OSError, ValueError, KeyError) as error:
        print(f"Confirmed courses: {error}", file=sys.stderr)
        return 2
    if newer := students_changed_since(args.timetable):
        print(f"Warning: {newer} changed after this timetable was built, so it was planned for the "
              "old students. Build a new one: python scripts/college/run_college.py",
              file=sys.stderr)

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
    short = seat_shortages(seats,
                           [choice.courses for _, _, choice, _ in choices.values()])
    with replace_safely(args.output, "utf-8-sig") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["student", "program", "status", "wanted_courses", "problem_courses",
                         "reason", "full_with_swaps", "dropped_courses", "added_courses"])
        writer.writerows(rows)

    total = sum(statuses[s] for s in (FULL, PARTIAL, NONE, NOTHING))
    print(f"Confirmed courses ({args.timetable}): {total} students.")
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
        for code, (count, available) in sorted(short.items(), key=lambda item: item[1][1] - item[1][0]):
            print(f"  {code} {table.names.get(code, '')}: {count} students, {available} seats")
    print(f"Per student: {args.output}")
    return 0 if statuses[FULL] + statuses[NOTHING] == total else EXIT_SOME_STUDENTS_STOPPED


if __name__ == "__main__":
    raise SystemExit(main())
