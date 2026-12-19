"""Read the student records and the course catalog, and write each student's chosen courses."""
import csv
from pathlib import Path

from massar_input import load_input
from massar_input.core import views
from student_optimizer.adapters.loader import DEFAULT_COLLEGE, _catalog, classify, input_facts, read_json
from student_optimizer.core.eligibility import assess
from student_optimizer.core.request import parse_request
from student_optimizer.models.catalog import Catalog
from student_optimizer.models.timetable import Timetable


def load_catalog(college=DEFAULT_COLLEGE):
    """Read the plans, course kinds, outside courses and offered courses (``massar_input/data/``) and the
    elective hours in the college's shared settings (``college_optimizer/data/scheduling.json``)."""
    college = Path(college)
    names, credits, programs, scope = _catalog()
    facts = input_facts()
    settings = read_json(college / "data/scheduling.json")
    types = classify(programs, scope, facts["external"])
    table = Timetable({}, credits, names, programs=programs, scheduling_scope=scope,
                      course_types=types)
    enabled = {course.code for course in views.college_courses(load_input()) if course.offered}
    outside_plan = settings["major_elective_credits"] + settings["university_elective_credits"]
    plan_hours = {program: sum(row["credit_hours"] for row in rows.values()
                               if row["category"].endswith("إجباري")) + outside_plan
                  for program, rows in programs.items()}
    return Catalog(table, facts["kinds"],
                   frozenset(c for c in enabled if types.get(c, "college") == "college"),
                   settings["major_elective_credits"], plan_hours)


def read_students(folder=None):
    """Every student as (name, record); only the major and record are kept.

    With no folder, the students come from ``massar_input/data/students.json`` (named by student_id).
    A folder of student files (such as ``examples/``, the planner's examples) still works.
    """
    if folder is None:
        return _checked(views.student_records(load_input()), "massar_input/data/students.json")
    students = []
    for path in sorted(Path(folder).glob("*.json")):
        row = read_json(path)
        if not isinstance(row, dict) or "program_id" not in row:
            raise ValueError(f"{path}: not a student record (no program_id).")
        record = {"program_id": row["program_id"],
                  "previously_enrolled": row.get("previously_enrolled", [])}
        students.append((path.stem, record))
    return _checked(students, folder)


def _checked(students, where):
    """Check every record with the planner's own rules; at least one student is needed."""
    for name, record in students:
        try:
            parse_request(record)
        except ValueError as error:
            raise ValueError(f"{where}: {name}: {error}") from error
    if not students:
        raise ValueError(f"No student records in {where}.")
    return students


def write_choices(path, catalog, choices):
    """One row per student, to read and check the chosen courses."""
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["student", "program", "completed_hours", "load_rule", "hours",
                         "courses", "timetable_courses"])
        for name, (_, request, choice, timetable) in sorted(choices.items()):
            done = assess(catalog.table, request).completed_hours
            writer.writerow([name, request.program_id, done, choice.rule, choice.hours,
                             "; ".join(choice.courses), "; ".join(timetable)])
