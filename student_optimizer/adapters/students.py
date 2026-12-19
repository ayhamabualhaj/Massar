"""Read the student records and the course catalog."""
from pathlib import Path

from massar_data import load_input
from massar_data.core import views
from student_optimizer.adapters.loader import _catalog, classify, input_facts, read_json
from student_optimizer.core.request import parse_request
from student_optimizer.models.catalog import Catalog
from student_optimizer.models.timetable import Timetable


def load_catalog():
    """Read the plans with their elective hours, the course kinds, outside courses and offered
    courses, all from ``massar_data/input/``."""
    names, credits, programs, scope = _catalog()
    facts = input_facts()
    data = load_input()
    electives = views.elective_credits(data)
    types = classify(programs, scope, facts["external"])
    table = Timetable({}, credits, names, programs=programs, scheduling_scope=scope,
                      course_types=types)
    enabled = {course.code for course in views.college_courses(data) if course.offered}
    plan_hours = {program: sum(row["credit_hours"] for row in rows.values()
                               if row["category"].endswith("إجباري"))
                  + electives[program]["major_elective_credits"]
                  + electives[program]["university_elective_credits"]
                  for program, rows in programs.items()}
    return Catalog(table, facts["kinds"],
                   frozenset(c for c in enabled if types.get(c, "college") == "college"),
                   {program: hours["major_elective_credits"] for program, hours in electives.items()},
                   plan_hours)


def read_students(folder=None):
    """Every student as (name, record); only the major and record are kept.

    With no folder, the students come from ``massar_data/input/students.json`` (named by student_id).
    A folder of student files (such as ``examples/``, the planner's examples) still works.
    """
    if folder is None:
        return _checked(views.student_records(load_input()), "massar_data/input/students.json")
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

