"""Write the student's weekly schedule as an Arabic spreadsheet table."""
import csv

from student_optimizer.core.explanations import clock
from student_optimizer.core.request import UNIVERSITY_COURSE_HOURS
from student_optimizer.models.timetable import COURSE_TYPES

# Same layout as the university's published schedule: one row per section and time.
COLUMNS = ("رقم المادة", "المادة", "الشعبة", "المدرس", "من", "الى", "الايام", "القاعة",
           "نوع المتطلب")
# Short weekday names as the university schedule writes them, Sunday = 1.
SHORT_DAYS = ("", "أحد", "إثنين", "ثلاثاء", "أربعاء", "خميس", "جمعة", "سبت")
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


def write_table(stream, result):
    """Write the schedule in the university's layout, then university hours and the total."""
    writer = csv.writer(stream)
    if result["status"] != "ok":
        writer.writerow(("الحالة", "التفاصيل"))
        if result["status"] == "infeasible":
            writer.writerow(("لا يوجد جدول مناسب", result["conflict"]["explanation"]))
        else:
            writer.writerow(("تعذّر إعداد الجدول", result["message"]))
        return
    writer.writerow(COLUMNS)
    schedule, = result["options"]
    rows = [row for section in schedule["sections"] for row in _rows(section)]
    # Timed rows by first day and start time; untimed activities last.
    order = {name: i for i, name in enumerate(SHORT_DAYS) if name}
    rows.sort(key=lambda r: (r[6] == NONE, order.get(r[6].split("،")[0], 9), r[4]))
    writer.writerows(rows)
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


def write_eligible_courses(stream, result, table):
    """Show each eligible course once with its type, even when no full schedule fits."""
    writer = csv.writer(stream)
    enrollment = result.get("enrollment")
    outside = (enrollment or {}).get("outside_eligible_courses", [])
    not_offered = (enrollment or {}).get("not_offered_courses", [])
    if not enrollment or not (enrollment["offered_eligible_courses"] or outside or not_offered
                              or enrollment.get("university_hours_available")):
        if not enrollment:
            message = result.get("message", "يلزم ملف أهلية أو تخصص وسجل دراسي لعرض المواد.")
        else:
            message = "لا توجد مواد مؤهلة مطروحة لهذا الطالب هذا الفصل."
        writer.writerow(("الحالة",))
        writer.writerow((message,))
        return
    selected = {s["code"] for option in result["options"] for s in option["sections"]}
    concurrent = enrollment.get("concurrent_requirements", {})
    writer.writerow(("رقم المادة", "اسم المادة", "الساعات المعتمدة", "نوع المادة",
                     "مواد يجب تسجيلها معها", "ضمن الجدول المقترح"))
    for code in enrollment["offered_eligible_courses"]:
        partners = "، ".join(f"{table.names[c]} ({c})" for c in concurrent.get(code, ()))
        kind = enrollment.get("course_types", {}).get(code, "college")
        writer.writerow((code, table.names[code], table.credits[code], COURSE_TYPES[kind],
                         partners, "نعم" if code in selected else "لا"))
    for course in outside:
        writer.writerow((course["code"], course["name"], course["credits"], course["type_name"],
                         "", "تُسجَّل من قسمها"))
    # Courses the student may take but that have no section this term: they wait for a later term.
    for code in not_offered:
        kind = table.course_types.get(code, "college")
        writer.writerow((code, table.names[code], table.credits[code], COURSE_TYPES[kind],
                         "", "غير مطروحة هذا الفصل"))
    if enrollment.get("university_hours_available"):
        # The plan lists far more university electives than a student needs; no total here.
        writer.writerow(("—", "متطلبات الجامعة", "حسب الخطة", COURSE_TYPES["university"], "",
                         "تُختار عند التسجيل"))
