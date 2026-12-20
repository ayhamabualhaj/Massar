"""Run the whole project: publish the college timetable, then plan one student if asked.

    .venv/bin/python main.py                          # the college side only
    .venv/bin/python main.py --student 2004_AI_001    # ... then plan that student

``demand_source`` in massar_data/input/rules.json chooses where the course demand
comes from:

- ``forecast`` (the default): the college optimizer projects demand from the number of
  students in each major, then the student planner plans the student given with --student.
- ``students``: the course demand comes from the student records. The student side first
  chooses every student's courses, the college optimizer builds the timetable from them, and
  every student is then checked against the new timetable before the student is planned.

A step runs only when the one before it succeeded, so the student's schedule always comes
from the timetable that was just published. Each step can also be run alone.
"""
import argparse
import subprocess
import sys
from pathlib import Path

from massar_data import load_input, output_folder

ROOT = Path(__file__).resolve().parent
COLLEGE = ROOT / "college_optimizer"
STUDENT = ROOT / "student_optimizer"
# The hand-off: the student side writes the demand here and the college reads it.
REQUESTS = output_folder("student") / "course_requests.json"
PYTHON = sys.executable

# Right after the college publishes: the university timetable every student is planned from.
UNIVERSITY = ("University timetable", STUDENT, [PYTHON, "-m", "student_optimizer.cli.university"])
FORECAST = (("College optimizer", COLLEGE, [PYTHON, "main.py"]),
            UNIVERSITY)
STUDENTS = (("Course demand from student records", STUDENT,
             [PYTHON, "-m", "student_optimizer.cli.demand", "--output", str(REQUESTS)]),
            ("College optimizer", COLLEGE, [PYTHON, "main.py", "--requests", str(REQUESTS)]),
            UNIVERSITY,
            ("Timetable check for every student", STUDENT, [PYTHON, "-m", "student_optimizer.cli.check"]))
# The timetable check exits with 1 when some students cannot get their courses: a finding
# to read, not a failure that stops the run.
REPORTS = {"Timetable check for every student"}


def demand_source():
    """The demand_source rule in massar_data/input/rules.json (checked with the rest of the input)."""
    return load_input().rules.demand_source


def main(argv=None):
    parser = argparse.ArgumentParser(description="Publish the college timetable, then plan one student.")
    parser.add_argument("--student", help="a student_id in massar_data/input/students.json, or an example "
                                          "in student_optimizer/examples/, to plan at the end")
    args = parser.parse_args(argv)
    try:
        source = demand_source()
    except ValueError as error:  # InputError: the input does not follow the contract.
        print(error, file=sys.stderr)
        return 2
    print(f"Demand source: {source}", flush=True)
    steps = STUDENTS if source == "students" else FORECAST
    if args.student:
        steps = (*steps, ("Student planner", STUDENT, [PYTHON, "main.py", "--student", args.student]))
    for name, folder, command in steps:
        print(f"=== {name} ===", flush=True)
        code = subprocess.run(command, cwd=folder, check=False).returncode
        if code and not (name in REPORTS and code == 1):
            print(f"{name} stopped with exit code {code}.", file=sys.stderr)
            return code
    return 0


if __name__ == "__main__":
    sys.exit(main())
