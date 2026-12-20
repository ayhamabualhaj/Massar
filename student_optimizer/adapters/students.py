"""Read the student records and the course catalog."""
from massar_data import load_input
from massar_data.core import views
from student_optimizer.adapters.catalog import catalog, classify, input_facts
from student_optimizer.core.request import parse_request
from student_optimizer.models.catalog import Catalog
from student_optimizer.models.timetable import Timetable


def load_catalog():
    """Read the plans with their elective hours, the course kinds, outside courses and offered
    courses, all from ``massar_data/input/``."""
    names, credits, programs, scope = catalog()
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


def read_students():
    """Every student in ``massar_data/input/students.json`` as (student_id, record); only the
    major and the record are kept, never the student's own settings."""
    return _checked(views.student_records(load_input()), "massar_data/input/students.json")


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

