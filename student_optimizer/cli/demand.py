"""Turn the student records into the college's course requests.

    python -m student_optimizer.cli.demand

The course requests go to massar_data/output/student/course_requests.json, where the college
optimizer reads them. Each student's chosen courses, for reading, go to output/course_choices.csv.

The choice itself is in ``student_optimizer/core/demand.py``.
"""
import argparse
import json
import sys
from pathlib import Path

from massar_data import output_folder
from student_optimizer.adapters.students import load_catalog, read_students, write_choices
from student_optimizer.core.demand import course_requests

STUDENT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = output_folder("student") / "course_requests.json"
DEFAULT_CHOICES = STUDENT_DIR / "output" / "course_choices.csv"


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Turn student records into course requests for the college timetable.")
    parser.add_argument("--students", type=Path, default=None,
                        help="a folder of student files instead of massar_data/input/students.json")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT,
                        help="course requests JSON (default: massar_data/output/student/course_requests.json)")
    parser.add_argument("--choices", type=Path, default=DEFAULT_CHOICES,
                        help="each student's courses, CSV (default: output/course_choices.csv)")
    args = parser.parse_args(argv)
    try:
        catalog = load_catalog()
        requests, choices = course_requests(catalog, read_students(args.students))
    except (OSError, ValueError, KeyError) as error:
        print(f"Course requests: {error}", file=sys.stderr)
        return 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(requests, ensure_ascii=False, indent=1) + "\n",
                           encoding="utf-8")
    table = args.choices
    table.parent.mkdir(parents=True, exist_ok=True)
    write_choices(table, catalog, choices)
    with_courses = sum(1 for *_, timetable in choices.values() if timetable)
    seats = sum(r["students"] * len(r["course_codes"]) for r in requests)
    print(f"Students: {len(choices)}; with timetable courses: {with_courses}; "
          f"requests: {len(requests)}; course seats: {seats}.")
    print(f"Course requests: {args.output}\nEach student's courses: {table}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
