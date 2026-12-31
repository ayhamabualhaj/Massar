"""Write the student's weekly schedule as an Arabic spreadsheet table, and as JSON for the backend."""
import csv
import json

from student_optimizer.core.explanations import clock
from student_optimizer.core.load import UNIVERSITY_COURSE_HOURS

# Same layout as the university's published schedule: one row per section and time.
COLUMNS = ("رقم المادة", "المادة", "الشعبة", "المدرس", "من", "الى", "الايام", "القاعة",
           "نوع المتطلب")
FAILURE_COLUMNS = ("الحالة", "التفاصيل")
# Short weekday names as the university schedule writes them, Sunday = 0.
SHORT_DAYS = ("أحد", "إثنين", "ثلاثاء", "أربعاء", "خميس", "جمعة", "سبت")
NONE = "—"  # The same empty-cell mark as the university timetable.


def _times(section):
    """Group a section's meetings by time, so one row lists all days at that time."""
    groups = {}
    for meeting in section["meetings"]:
        groups.setdefault((meeting["start"], meeting["end"]), []).append(meeting["day"])
    return sorted(groups.items(), key=lambda item: (min(item[1]), item[0]))


def _rows(section):
    room = section["room_name"] or ("Online" if section["delivery"] == "online" else NONE)
    fixed = (section["code"], section["name"], section["number"],
             section["teacher_name"] or NONE)
    if not section["meetings"]:
        return [(*fixed[:2], NONE, fixed[3], NONE, NONE, NONE, NONE,
                 section.get("category", ""))]
    return [(*fixed, clock(start), clock(end), "،".join(SHORT_DAYS[d] for d in sorted(days)),
             room, section.get("category", "")) for (start, end), days in _times(section)]


def _failure(result):
    """Why there is no schedule, as one row of FAILURE_COLUMNS."""
    if result["status"] == "infeasible":
        return ("لا يوجد جدول مناسب", result["conflict"]["explanation"])
    return ("تعذّر إعداد الجدول", result["message"])


def _section_rows(result):
    """The chosen sections' rows: timed rows by first day and start time, untimed activities last."""
    schedule, = result["options"]
    rows = [row for section in schedule["sections"] for row in _rows(section)]
    order = {name: i for i, name in enumerate(SHORT_DAYS)}
    rows.sort(key=lambda r: (r[6] == NONE, order.get(r[6].split("،")[0], 9), r[4]))
    return rows


def schedule_json(result, teacher_ids, room_ids):
    """The CSV's section rows for the backend, without the course name and the requirement type.

    ``teacher_ids`` and ``room_ids`` map names to IDs. A teacher or room without an ID (Online, or
    outside the college) keeps the CSV's text. Days are a list of numbers from 0 (Sunday) to 6
    (Saturday). An empty cell is ``None``. Without a schedule, the one row is the reason.
    """
    if result["status"] != "ok":
        return [dict(zip(FAILURE_COLUMNS, _failure(result), strict=True))]
    exported = []
    for cells in _section_rows(result):
        row = {column: None if cell == NONE else cell
               for column, cell in zip(COLUMNS, cells, strict=True)}
        del row["المادة"], row["نوع المتطلب"]
        row["المدرس"] = teacher_ids.get(row["المدرس"], row["المدرس"])
        row["القاعة"] = room_ids.get(row["القاعة"], row["القاعة"])
        row["الايام"] = [SHORT_DAYS.index(day) for day in (row["الايام"] or "").split("،") if day]
        exported.append(row)
    return exported


def write_schedule_json(stream, result, teacher_ids, room_ids):
    json.dump(schedule_json(result, teacher_ids, room_ids), stream, ensure_ascii=False, indent=1)
    stream.write("\n")


def write_table(stream, result):
    """Write the schedule in the university's layout, then university hours and the total."""
    writer = csv.writer(stream)
    if result["status"] != "ok":
        writer.writerow(FAILURE_COLUMNS)
        writer.writerow(_failure(result))
        return
    writer.writerow(COLUMNS)
    writer.writerows(_section_rows(result))
    rule = result.get("credit_rule") or {}
    hours = rule.get("university_hours") or 0
    # One row per university course (3 hours each), chosen at registration:
    # no time, section or exact name.
    courses = [UNIVERSITY_COURSE_HOURS] * (hours // UNIVERSITY_COURSE_HOURS)
    if hours % UNIVERSITY_COURSE_HOURS:
        courses.append(hours % UNIVERSITY_COURSE_HOURS)
    for size in courses:
        writer.writerow((NONE, f"متطلب جامعة ({size} ساعات)", NONE, NONE, NONE, NONE,
                         NONE, NONE, "جامعة"))
    total = result["total_credits"] + hours
    limits = f" — الحد {rule['term']['min']}–{rule['term']['max']}" if rule else ""
    writer.writerow(("", f"مجموع ساعات الفصل: {total}{limits}", "", "", "", "", "", "", ""))
