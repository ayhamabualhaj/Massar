"""Read a validated Massar publication and its department's reference files."""
import csv
import hashlib
import json
import os
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_COLLEGE = Path(__file__).resolve().parents[2] / "college_optimizer"
UNTIMED_KINDS = {"graduation_project", "field_training"}
# Three course types: taught by the college, taught by another faculty for the
# program (calculus, physics, English for IT), or a university requirement/elective.
COURSE_TYPES = {"college": "مادة كلية", "related": "مادة مساندة من خارج الكلية",
                "university": "متطلب جامعة"}


@dataclass(frozen=True, order=True)
class Meeting:
    day: int
    start: int
    end: int


@dataclass(frozen=True)
class Section:
    id: str
    code: str
    name: str
    number: int
    kind: str
    delivery: str
    meetings: tuple[Meeting, ...]
    building: str | None
    room_id: str | None
    room_name: str | None
    teacher_id: str | None
    teacher_name: str | None
    planned_size: int


@dataclass
class Timetable:
    sections: dict[str, tuple[Section, ...]]
    credits: dict[str, int]
    names: dict[str, str]
    travel: dict[tuple[str, str], int]
    # Offered activities without class times (graduation project, field training).
    activities: dict[str, Section] = field(default_factory=dict)
    programs: dict[str, dict] = field(default_factory=dict)
    scheduling_scope: tuple[str, ...] = ()
    # Course code -> key of COURSE_TYPES. Codes missing here are college courses.
    course_types: dict[str, str] = field(default_factory=dict)


def integer(value, low, high=None):
    """Exclude booleans and accept only integers within the given bounds."""
    return type(value) is int and value >= low and (high is None or value <= high)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _rows(path, key):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return {row[key]: row for row in csv.DictReader(stream)}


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


def _catalog(college):
    catalog = read_json(college / "course_requirements/five_majors_degree_plans.json")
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


def _section(row, assignment, rooms, teachers, kinds, rules, day_numbering):
    code = row["course_code"]
    delivery = row["delivery"]
    if delivery not in {"online", "in_person"}:
        raise ValueError("طريقة تدريس غير معروفة.")
    room_id = assignment["room_id"]
    room = rooms.get(room_id, {})
    teacher = assignment.get("teacher_id")
    building = None
    if delivery == "in_person":
        if not room_id:
            raise ValueError("شعبة حضورية بلا قاعة.")
        building = (room.get("building") or rules.get(code, {}).get("building")
                    or row.get("teaching_location") or "it_college")
    meetings = _meetings(assignment["meetings"], day_numbering)
    return Section(row["id"], code, row["name_ar"], row["section_number"],
                   kinds.get(code, "lecture"), delivery, meetings,
                   building, room_id, room.get("room_name", room_id), teacher,
                   teachers.get(teacher, {}).get("teacher_name", teacher), row["students"])


def load_timetable(run, college=DEFAULT_COLLEGE):
    """Accept a publication directory, immutable run directory, or result.json."""
    result = read_json(_result_path(Path(run)))
    if (result.get("validation") or {}).get("valid") is not True:
        raise ValueError("لم يجتز الجدول المنشور التحقق.")
    day_numbering = result.get("day_numbering", "monday_first")
    if day_numbering not in ("monday_first", "sunday_first"):
        raise ValueError("نظام ترقيم الأيام في جدول الكلية غير معروف.")
    college = Path(college)
    settings = college / "settings"
    names, credits, programs, scope = _catalog(college)
    rooms = _rows(settings / "rooms.csv", "room_id")
    teachers = _rows(settings / "teachers/teachers.csv", "teacher_id")
    kinds = read_json(college / "data/course_types.json")
    operations_path = settings / "operations.json"  # Optional: travel times and course buildings.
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
        section = _section(row, assignments[sid], rooms, teachers, kinds,
                           operations.get("course_rules", {}), day_numbering)
        groups[section.code].append(section)
    activities = _activities(result, kinds, names, groups)
    external_path = college / "data/external.json"
    external = read_json(external_path).get("courses", {}) if external_path.exists() else {}
    return Timetable({c: tuple(v) for c, v in groups.items()}, credits, names, travel,
                     activities, programs, scope, classify(programs, scope, external))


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
