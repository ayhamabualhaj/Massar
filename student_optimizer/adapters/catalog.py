"""What every reader needs from ``massar_data/input/``: the plans and the facts about courses."""
import json
from collections import Counter

from massar_data import load_input
from massar_data.core import views
from student_optimizer.core.request import integer
from student_optimizer.models.timetable import Section


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def input_facts():
    """Each course's kind and the courses taught outside the college, from ``massar_data/input/``."""
    data = load_input()
    return dict(kinds=views.course_kinds(data), external=views.outside_courses(data))


def teacher_and_room_ids():
    """Two dicts, teacher name -> ID and room name -> ID: the timetable CSVs hold only the names.

    A name that two of them share is left out, because it does not say which one is meant.
    """
    data = load_input()
    return (_ids_by_name((teacher.name, teacher.teacher_id) for teacher in data.teachers),
            _ids_by_name((room.name, room.room_id) for room in data.rooms))


def _ids_by_name(pairs):
    pairs = list(pairs)
    count = Counter(name for name, _ in pairs)
    return {name: identity for name, identity in pairs if count[name] == 1}


def catalog():
    """Course names, credit hours, each program's plan (code -> record) and the scheduling scope."""
    curriculum = views.curriculum(load_input())
    names, credits, programs = {}, {}, {}
    for row in curriculum["records"]:
        code, hours = row["course_code"], row["credit_hours"]
        if not integer(hours, 0) or credits.get(code, hours) != hours:
            raise ValueError("الساعات المعتمدة غير متسقة في الخطة.")
        names[code], credits[code] = row["course_name"], hours
        if "program_id" in row:
            program = programs.setdefault(row["program_id"], {})
            if code in program:
                raise ValueError(f"تكررت المادة {code} في خطة التخصص.")
            program[code] = row
    return names, credits, programs, tuple(curriculum.get("scheduling_scope", ()))


def plan_hours(programs):
    """Hours each program needs to graduate: its required courses plus its elective hours."""
    electives = views.elective_credits(load_input())
    return {program: sum(row["credit_hours"] for row in rows.values()
                         if row["category"].endswith("إجباري"))
            + electives[program]["major_elective_credits"]
            + electives[program]["university_elective_credits"]
            for program, rows in programs.items()}


def classify(programs, scope, external):
    """Type each plan course: university category, outside department, or college."""
    types = {}
    for program in programs.values():
        for code, row in program.items():
            if row["category"] not in scope:
                types[code] = "university"
            elif code in external:
                types[code] = "related"
            else:
                types[code] = "college"
    return types


def untimed_section(code, name, kind):
    """A placeholder section with no meetings, room or campus day."""
    return Section(f"{code}_activity", code, name, 1, kind, "untimed", (), None, None, None, 0)
