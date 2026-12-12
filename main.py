"""Run the whole project: publish the college timetable, then plan the chosen student.

    .venv/bin/python main.py

``demand_source`` in college_optimizer/settings/rules.csv chooses where the course demand
comes from:

- ``forecast`` (the default): the college optimizer projects demand from the number of
  students in each major, then the student planner plans the chosen student.
- ``students``: the course demand comes from the student records. The student side first
  chooses every student's courses, the college optimizer builds the timetable from them, and
  every student is then checked against the new timetable before the chosen student is planned.

A step runs only when the one before it succeeded, so the student's schedule always comes
from the timetable that was just published. Each step can also be run alone.
"""
import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
COLLEGE = ROOT / "college_optimizer"
STUDENT = ROOT / "student_optimizer"
REQUESTS = STUDENT / "output" / "course_requests.json"
PYTHON = sys.executable

FORECAST = (("College optimizer", COLLEGE, [PYTHON, "main.py"]),
            ("Student planner", STUDENT, [PYTHON, "main.py"]))
STUDENTS = (("Course demand from student records", STUDENT,
             [PYTHON, "-m", "student_planner.cli.demand", "--output", str(REQUESTS)]),
            ("College optimizer", COLLEGE, [PYTHON, "main.py", "--requests", str(REQUESTS)]),
            ("Timetable check for every student", STUDENT, [PYTHON, "-m", "student_planner.cli.check"]),
            ("Student planner", STUDENT, [PYTHON, "main.py"]))
# The timetable check exits with 1 when some students cannot get their courses: a finding
# to read, not a failure that stops the run.
REPORTS = {"Timetable check for every student"}


def demand_source():
    """The demand_source row of college_optimizer/settings/rules.csv (forecast if absent)."""
    path = COLLEGE / "settings" / "rules.csv"
    with path.open(encoding="utf-8-sig", newline="") as stream:
        values = {row["setting"].strip(): row["value"].strip() for row in csv.DictReader(stream)}
    source = values.get("demand_source", "forecast")
    if source not in ("forecast", "students"):
        raise ValueError(f"{path}: demand_source must be forecast or students, not {source!r}.")
    return source


def main():
    try:
        source = demand_source()
    except (OSError, ValueError, KeyError) as error:
        print(error, file=sys.stderr)
        return 2
    print(f"Demand source: {source}", flush=True)
    for name, folder, command in STUDENTS if source == "students" else FORECAST:
        print(f"=== {name} ===", flush=True)
        code = subprocess.run(command, cwd=folder, check=False).returncode
        if code and not (name in REPORTS and code == 1):
            print(f"{name} stopped with exit code {code}.", file=sys.stderr)
            return code
    return 0


if __name__ == "__main__":
    sys.exit(main())
