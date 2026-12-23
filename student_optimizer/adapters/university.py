"""Build and read the IT students' university timetable.

The university timetable combines three kinds of rows:
- college courses, copied from the college's published ``massar_data/output/college/timetable.csv``;
- related courses taught outside the college (calculus, physics, English for IT, ...),
  from ``massar_data/input/outside_sections.json``;
- university requirements and electives, mentioned without a time or a course name.

It is the same for every student, so it is built once into the shared
``massar_data/output/university_timetable.csv`` (right after the college publishes) and every
student is planned from that file. ``university_timetable()`` rebuilds it first whenever it is
missing or older than one of its sources, so a student is never planned on an old copy.
"""
import csv
from collections import Counter, defaultdict
from pathlib import Path

from massar_data import DEMAND_FILES, OUTPUT_FOLDER, input_folder, load_input, newer_inputs, output_folder
from massar_data.core import views
from student_optimizer.adapters.catalog import catalog, classify, input_facts, plan_hours, untimed_section
from student_optimizer.adapters.files import replace_safely
from student_optimizer.models.timetable import UNTIMED_KINDS, Meeting, Section, Timetable

COLLEGE_TIMETABLE = output_folder("college") / "timetable.csv"
UNIVERSITY_TIMETABLE = OUTPUT_FOLDER / "university_timetable.csv"

COLUMNS = ("رقم المادة", "اسم المادة", "المدرس", "الشعبة", "عدد الطلبة", "الحد الأقصى للطلبة",
           "من", "إلى", "الأيام", "القاعة", "مكان التدريس", "ملاحظات", "الفئة")
NONE = "—"
IT_LOCATION = "كلية تكنولوجيا المعلومات"
DAYS = {"أحد": 1, "احد": 1, "إثنين": 2, "اثنين": 2, "الاثنين": 2, "ثلاثاء": 3, "أربعاء": 4,
        "اربعاء": 4, "خميس": 5, "جمعة": 6, "سبت": 7}
DAY_NAMES = {1: "أحد", 2: "إثنين", 3: "ثلاثاء", 4: "أربعاء", 5: "خميس", 6: "جمعة", 7: "سبت"}
# University courses are listed by requirement type only, never by time or exact name.
UNIVERSITY_ROWS = ("متطلب جامعة إجباري", "متطلب جامعة اختياري")
UNIVERSITY_NOTE = "تُختار عند التسجيل؛ لا موعد أو اسم مادة محدد هنا"


def _read(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    if rows and set(COLUMNS) - rows[0].keys():
        raise ValueError(f"أعمدة الجدول غير مكتملة في {path}.")
    return rows


def _outside_rows():
    """The outside-college sections from ``massar_data/input/outside_sections.json``, as timetable rows."""
    rows = []
    for section in views.outside_sections(load_input()):
        rows.append({
            "رقم المادة": section["course_code"], "اسم المادة": section["course_name"],
            "المدرس": section["teacher"] or "غير محدد", "الشعبة": str(section["section_number"]),
            "عدد الطلبة": _text(section["students"]), "الحد الأقصى للطلبة": _text(section["max_students"]),
            "من": section["start"], "إلى": section["end"],
            "الأيام": "،".join(DAY_NAMES[day] for day in section["days"]),
            "القاعة": section["room"], "مكان التدريس": section["teaching_location"],
            "ملاحظات": section["note"] or "", "الفئة": "all"})
    return rows


def _text(number):
    return "" if number is None else str(number)


def build_rows(college_timetable=COLLEGE_TIMETABLE):
    """College rows, then outside-college rows, then nameless university rows."""
    rows = _read(college_timetable) + _outside_rows()
    for label in UNIVERSITY_ROWS:
        rows.append({**dict.fromkeys(COLUMNS, NONE), "اسم المادة": label,
                     "مكان التدريس": "الجامعة", "ملاحظات": UNIVERSITY_NOTE, "الفئة": "all"})
    return rows


def write_university_timetable(path=UNIVERSITY_TIMETABLE, **sources):
    """Write the combined timetable safely (see ``replace_safely``) and return its path."""
    path = Path(path)
    rows = build_rows(**sources)
    with replace_safely(path, encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path


def _sources(college_timetable):
    """The files the university timetable is built from: the college timetable, the outside
    sections and the courses (for the outside sections' names)."""
    folder = input_folder()
    return (Path(college_timetable), folder / "outside_sections.json", folder / "courses.json")


def is_current(path=UNIVERSITY_TIMETABLE, college_timetable=COLLEGE_TIMETABLE):
    """Whether the built file exists and is not older than any of its sources."""
    path = Path(path)
    if not path.is_file():
        return False
    built = path.stat().st_mtime
    return all(source.stat().st_mtime <= built for source in _sources(college_timetable))


def university_timetable(path=UNIVERSITY_TIMETABLE, college_timetable=COLLEGE_TIMETABLE):
    """The shared university timetable, rebuilt first if it is missing or out of date."""
    if not is_current(path, college_timetable):
        write_university_timetable(path, college_timetable=college_timetable)
    return Path(path)


def students_changed_since(college_timetable=COLLEGE_TIMETABLE):
    """The student data file changed after the college timetable was built, or None.

    Only when the timetable is built from the student records (``demand_source`` ``students``).
    A minute of grace: a new clone writes both files at about the same time.
    """
    if load_input().rules.demand_source != "students":
        return None
    newer = newer_inputs(Path(college_timetable), DEMAND_FILES, grace_seconds=60)
    return newer[0].name if newer else None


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


def load_university_timetable(path=UNIVERSITY_TIMETABLE):
    """Read the combined CSV into the planner's timetable model."""
    names, credits, programs, scope = catalog()
    facts = input_facts()
    kinds, external = facts["kinds"], facts["external"]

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
        if not 0 <= start < end <= 24 * 60:
            raise ValueError(f"وقت غير صالح للشعبة {number} للمادة {code}.")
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
            building = "it_college" if location in ("", IT_LOCATION) else location
        teacher = row["المدرس"].strip() or None
        groups[code].append(Section(
            f"{code}-{number}", code, names[code], number, kinds.get(code, "lecture"),
            "online" if online else "in_person", tuple(times), building, room or None,
            teacher, _count(row["عدد الطلبة"])))
    for code in list(activities):
        if code in groups:
            del activities[code]
    sections = {c: tuple(sorted(v, key=lambda s: s.number)) for c, v in groups.items()}
    return Timetable(sections, credits, names, activities, programs, scope,
                     classify(programs, scope, external), plan_hours(programs))


def seats_by_course(timetable_csv):
    """Each course's seats: the sum of its sections' maximum (الحد الأقصى للطلبة)."""
    seats = Counter()
    for row in _read(timetable_csv):
        limit = row["الحد الأقصى للطلبة"].strip()
        if limit.isdigit():
            seats[row["رقم المادة"].strip()] += int(limit)
    return seats
