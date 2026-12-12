"""Read a validated Massar publication and the university data in ``massar_input/data/``."""
import hashlib
import json
import os
from collections import defaultdict
from pathlib import Path

from massar_input import load_input
from massar_input.core import views
from student_planner.models.timetable import UNTIMED_KINDS, Meeting, Section, Timetable, integer

DEFAULT_COLLEGE = Path(__file__).resolve().parents[3] / "college_optimizer"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def default_run(college=DEFAULT_COLLEGE):
    """Find the active publication that the college optimizer wrote for this checkout.

    Mirrors Massar's default store: $MASSAR_STATE_DIR, or
    $XDG_STATE_HOME/massar/<sha256(college path)[:16]>, preferring an official release.
    """
    if configured := os.environ.get("MASSAR_STUDENT_RUN"):
        return Path(configured).expanduser()
    state_home = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
    checkout = hashlib.sha256(os.fsencode(Path(college).resolve())).hexdigest()[:16]
    private = Path(os.environ.get("MASSAR_STATE_DIR", state_home / "massar" / checkout))
    for name in ("massar_official_output", "massar_v2_output"):
        candidate = private.expanduser().resolve() / name
        if (candidate / "PUBLISHED_RUN.txt").is_file():
            return candidate
    raise ValueError("لم يُعثر على جدول منشور للكلية. شغّل college_optimizer/main.py "
                     "أولاً، أو حدّد المسار باستخدام --run.")


def _result_path(path):
    if path.is_dir():
        marker = path / "PUBLISHED_RUN.txt"
        if marker.exists():
            name = marker.read_text(encoding="utf-8").strip()
            if not name or name in {".", ".."} or Path(name).name != name:
                raise ValueError("معرّف النسخة المنشورة غير صالح.")
            path = path / "runs" / name
        return path / "result.json"
    return path


def _meetings(rows, day_numbering):
    meetings = []
    for row in rows:
        day, start, end = (row[k] for k in ("day", "start", "end"))
        if not (integer(day, 1, 7) and integer(start, 0, 1439) and integer(end, start + 1, 1440)):
            raise ValueError("وقت لقاء غير صالح في الجدول المنشور.")
        # Older college publications number the week from Monday. Normalize once at import.
        student_day = day % 7 + 1 if day_numbering == "monday_first" else day
        meetings.append(Meeting(student_day, start, end))
    meetings.sort()
    if not meetings or any(a.day == b.day and a.end > b.start
                           for a, b in zip(meetings, meetings[1:])):
        raise ValueError("الشعبة بلا مواعيد صالحة أو تتداخل مواعيدها.")
    return tuple(meetings)


def input_facts():
    """Course kinds, outside courses, room names and teacher names from ``massar_input/data/``."""
    data = load_input()
    return dict(kinds=views.course_kinds(data), external=views.outside_courses(data),
                rooms={room.room_id: room.name for room in data.rooms},
                teachers={teacher.teacher_id: teacher.name for teacher in data.teachers})


def _catalog():
    """Course names, credit hours, each program's plan (code -> record) and the scheduling scope."""
    catalog = views.curriculum(load_input())
    names, credits, programs = {}, {}, {}
    for row in catalog["records"]:
        code, hours = row["course_code"], row["credit_hours"]
        if not integer(hours, 0) or credits.get(code, hours) != hours:
            raise ValueError("الساعات المعتمدة غير متسقة في الخطة.")
        names[code], credits[code] = row["course_name"], hours
        if "program_id" in row:
            program = programs.setdefault(row["program_id"], {})
            if code in program:
                raise ValueError(f"تكررت المادة {code} في خطة التخصص.")
            program[code] = row
    return names, credits, programs, tuple(catalog.get("scheduling_scope", ()))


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


def _section(row, assignment, facts, buildings, rules, day_numbering):
    """One scheduled section. ``facts`` holds the room and teacher names and the course kinds."""
    code = row["course_code"]
    delivery = row["delivery"]
    if delivery not in {"online", "in_person"}:
        raise ValueError("طريقة تدريس غير معروفة.")
    room_id = assignment["room_id"]
    teacher = assignment.get("teacher_id")
    building = None
    if delivery == "in_person":
        if not room_id:
            raise ValueError("شعبة حضورية بلا قاعة.")
        building = (buildings.get(room_id) or rules.get(code, {}).get("building")
                    or row.get("teaching_location") or "it_college")
    meetings = _meetings(assignment["meetings"], day_numbering)
    return Section(row["id"], code, row["name_ar"], row["section_number"],
                   facts["kinds"].get(code, "lecture"), delivery, meetings,
                   building, room_id, facts["rooms"].get(room_id, room_id), teacher,
                   facts["teachers"].get(teacher, teacher), row["students"])


def load_timetable(run, college=DEFAULT_COLLEGE):
    """Accept a publication directory, immutable run directory, or result.json."""
    result = read_json(_result_path(Path(run)))
    if (result.get("validation") or {}).get("valid") is not True:
        raise ValueError("لم يجتز الجدول المنشور التحقق.")
    day_numbering = result.get("day_numbering", "monday_first")
    if day_numbering not in ("monday_first", "sunday_first"):
        raise ValueError("نظام ترقيم الأيام في جدول الكلية غير معروف.")
    college = Path(college)
    names, credits, programs, scope = _catalog()
    facts = input_facts()
    kinds = facts["kinds"]
    buildings = {room.room_id: room.building for room in load_input().rooms if room.building}
    operations_path = college / "settings/operations.json"  # Optional: travel times and course buildings.
    operations = read_json(operations_path) if operations_path.exists() else {}
    travel = {(a, b): gap for a, routes in operations.get("travel_minutes", {}).items()
              for b, gap in routes.items()}
    if any(not integer(gap, 0) for gap in travel.values()):
        raise ValueError("وقت التنقل غير صالح.")
    assignments = {}
    for event in result["assignments"]:
        for sid in event.get("source_ids") or [event["event_id"]]:
            if sid in assignments:
                raise ValueError("يوجد أكثر من موعد معتمد للشعبة نفسها.")
            assignments[sid] = event
    groups = defaultdict(list)
    seen = set()
    for row in result["planned_sections"]:
        if row["status"] != "scheduled":
            continue
        sid = row["id"]
        if sid in seen or sid not in assignments or row["course_code"] not in credits:
            raise ValueError("تعذّر ربط الشعبة بموعدها أو بخطتها الدراسية.")
        seen.add(sid)
        section = _section(row, assignments[sid], facts, buildings,
                           operations.get("course_rules", {}), day_numbering)
        groups[section.code].append(section)
    activities = _activities(result, kinds, names, groups)
    return Timetable({c: tuple(v) for c, v in groups.items()}, credits, names, travel,
                     activities, programs, scope, classify(programs, scope, facts["external"]))


def _activities(result, kinds, names, timed):
    """Offered room-free activities: listed in the plan as untimed sections of an activity kind."""
    unplanned = (result.get("section_plan") or {}).get("unplanned_section_ids") or []
    activities = {}
    for code, kind in kinds.items():
        if kind not in UNTIMED_KINDS or code in timed or code not in names:
            continue
        if any(sid == f"{code}_room_free" or sid.startswith(f"{code}_room_free_")
               for sid in unplanned):
            activities[code] = untimed_section(code, names[code], kind)
    return activities


def untimed_section(code, name, kind):
    """A placeholder section with no meetings, room or campus day."""
    return Section(f"{code}_activity", code, name, 1, kind, "untimed", (), None,
                   None, None, None, None, 0)
