"""Build and read the IT students' university timetable.

The university timetable combines three kinds of rows:
- college courses, copied from the college's published `timetable.csv`;
- related courses taught outside the college (calculus, physics, English for IT, ...),
  from an editable `outside_sections.csv`;
- university requirements and electives, mentioned without a time or a course name.
"""
import csv
from collections import Counter, defaultdict
from pathlib import Path

from student_planner.adapters.loader import (
    DEFAULT_COLLEGE,
    _catalog,
    classify,
    input_facts,
    read_json,
    untimed_section,
)
from student_planner.models.timetable import UNTIMED_KINDS, Meeting, Section, Timetable

STUDENT_DIR = Path(__file__).resolve().parents[2]
COLLEGE_TIMETABLE = DEFAULT_COLLEGE / "massar_v2_output" / "timetable.csv"
OUTSIDE_SECTIONS = STUDENT_DIR / "university_timetable" / "outside_sections.csv"
UNIVERSITY_TIMETABLE = STUDENT_DIR / "university_timetable" / "university_timetable.csv"

COLUMNS = ("رقم المادة", "اسم المادة", "المدرس", "الشعبة", "عدد الطلبة", "الحد الأقصى للطلبة",
           "من", "إلى", "الأيام", "القاعة", "مكان التدريس", "ملاحظات", "الفئة")
NONE = "—"
IT_LOCATION = "كلية تكنولوجيا المعلومات"
DAYS = {"أحد": 1, "احد": 1, "إثنين": 2, "اثنين": 2, "الاثنين": 2, "ثلاثاء": 3, "أربعاء": 4,
        "اربعاء": 4, "خميس": 5, "جمعة": 6, "سبت": 7}
# University courses are listed by requirement type only, never by time or exact name.
UNIVERSITY_ROWS = ("متطلب جامعة إجباري", "متطلب جامعة اختياري")
UNIVERSITY_NOTE = "تُختار عند التسجيل؛ لا موعد أو اسم مادة محدد هنا"


def _read(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    if rows and set(COLUMNS) - rows[0].keys():
        raise ValueError(f"أعمدة الجدول غير مكتملة في {path}.")
    return rows


def build_rows(college_timetable=COLLEGE_TIMETABLE, outside_sections=OUTSIDE_SECTIONS):
    """College rows, then outside-college rows, then nameless university rows."""
    rows = _read(college_timetable) + _read(outside_sections)
    for label in UNIVERSITY_ROWS:
        rows.append({**dict.fromkeys(COLUMNS, NONE), "اسم المادة": label,
                     "مكان التدريس": "الجامعة", "ملاحظات": UNIVERSITY_NOTE, "الفئة": "all"})
    return rows


def write_university_timetable(path=UNIVERSITY_TIMETABLE, **sources):
    """Write the combined timetable atomically and return its path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    with temporary.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(build_rows(**sources))
    temporary.replace(path)
    return path


def _minutes(text):
    hours, _, minutes = text.strip().partition(":")
    if not (hours.isdigit() and minutes.isdigit()):
        raise ValueError(f"وقت غير صالح في الجدول: {text}")
    return 60 * int(hours) + int(minutes)


def _days(text):
    days = []
    for name in text.replace(",", "،").split("،"):
        if name.strip() not in DAYS:
            raise ValueError(f"يوم غير معروف في الجدول: {name}")
        days.append(DAYS[name.strip()])
    return days


def _count(text):
    return int(text) if text.strip().isdigit() else 0


def load_university_timetable(path=UNIVERSITY_TIMETABLE, college=DEFAULT_COLLEGE):
    """Read the combined CSV into the planner's timetable model."""
    college = Path(college)
    names, credits, programs, scope = _catalog()
    facts = input_facts()
    kinds, external = facts["kinds"], facts["external"]
    operations_path = college / "settings/operations.json"  # Optional: travel times and course buildings.
    operations = read_json(operations_path) if operations_path.exists() else {}
    travel = {(a, b): gap for a, routes in operations.get("travel_minutes", {}).items()
              for b, gap in routes.items()}
    rules = operations.get("course_rules", {})

    meetings, details, activities = defaultdict(list), {}, {}
    for row in _read(path):
        code = row["رقم المادة"].strip()
        if code == NONE:
            continue  # A university requirement row: no section to schedule.
        if code not in credits:
            raise ValueError(f"المادة {code} في الجدول غير موجودة في الخطط الدراسية.")
        if row["من"].strip() == NONE:
            kind = kinds.get(code)
            if kind in UNTIMED_KINDS:
                activities[code] = untimed_section(code, names[code], kind)
            continue
        number = int(row["الشعبة"])
        start, end = _minutes(row["من"]), _minutes(row["إلى"])
        for day in _days(row["الأيام"]):
            meetings[code, number].append(Meeting(day, start, end))
        details[code, number] = row

    groups = defaultdict(list)
    for (code, number), times in meetings.items():
        row = details[code, number]
        times.sort()
        if any(a.day == b.day and a.end > b.start for a, b in zip(times, times[1:])):
            raise ValueError(f"تتداخل مواعيد الشعبة {number} للمادة {code}.")
        room = row["القاعة"].strip()
        online = room.lower() == "online"
        location = row["مكان التدريس"].strip()
        building = None
        if not online:
            building = (rules.get(code, {}).get("building")
                        or ("it_college" if location in ("", IT_LOCATION) else location))
        teacher = row["المدرس"].strip() or None
        groups[code].append(Section(
            f"{code}-{number}", code, names[code], number, kinds.get(code, "lecture"),
            "online" if online else "in_person", tuple(times), building, room or None,
            room or None, teacher, teacher, _count(row["عدد الطلبة"])))
    for code in list(activities):
        if code in groups:
            del activities[code]
    sections = {c: tuple(sorted(v, key=lambda s: s.number)) for c, v in groups.items()}
    return Timetable(sections, credits, names, travel, activities, programs, scope,
                     classify(programs, scope, external))


def seats_by_course(timetable_csv):
    """Each course's seats: the sum of its sections' maximum (الحد الأقصى للطلبة)."""
    seats = Counter()
    with Path(timetable_csv).open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            limit = row["الحد الأقصى للطلبة"].strip()
            if limit.isdigit():
                seats[row["رقم المادة"].strip()] += int(limit)
    return seats
