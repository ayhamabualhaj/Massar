"""Build the university timetable every student is planned from.

    .venv/bin/python scripts/college/university_timetable.py

It combines the college timetable published in massar_data/output/college/ with the
outside-college sections in massar_data/input/outside_sections.json, and writes
massar_data/output/university_timetable.csv. run_college.py runs it right after the college
publishes. The planner and the confirmed courses step also rebuild it on their own when it is out of date.
"""
import sys

from student_optimizer.adapters.university import write_university_timetable


def main(argv=None):
    try:
        path = write_university_timetable()
    except (OSError, ValueError, KeyError) as error:
        print(f"University timetable: {error}", file=sys.stderr)
        return 2
    print(f"University timetable: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
