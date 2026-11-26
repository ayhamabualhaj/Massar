"""Write the student's weekly schedule as an Arabic spreadsheet table."""
import csv

from .explanations import DAYS, clock


COLUMNS = ("اليوم", "من", "إلى", "رقم المادة", "اسم المادة", "الشعبة",
           "طريقة التدريس", "القاعة", "المدرس")
DELIVERY = {"in_person": "حضوري", "online": "عن بُعد", "untimed": "بدون مواعيد"}


def _row(section, meeting=None):
    day, start, end = "", "", ""
    if meeting:
        day = DAYS[meeting["day"]]
        start, end = clock(meeting["start"]), clock(meeting["end"])
    return (day, start, end, section["code"], section["name"],
            section["number"] if meeting else "", DELIVERY[section["delivery"]],
            section["room_name"], section["teacher_name"])


def write_table(stream, result):
    """Keep Sunday-first meeting order and include untimed courses at the end."""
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
    sections = {s["id"]: s for s in schedule["sections"]}
    for meeting in schedule["week"]:
        writer.writerow(_row(sections[meeting["section_id"]], meeting))
    for section in sections.values():
        if not section["meetings"]:
            writer.writerow(_row(section))


def write_eligible_courses(stream, result, table):
    """Show each eligible offering once, even when no full schedule fits."""
    writer = csv.writer(stream)
    enrollment = result.get("enrollment")
    if not enrollment or not enrollment["offered_eligible_courses"]:
        if not enrollment:
            message = result.get("message", "يلزم ملف أهلية أو تخصص وسجل دراسي لعرض المواد.")
        else:
            message = "لا توجد مواد مؤهلة مطروحة لهذا الطالب هذا الفصل."
        writer.writerow(("الحالة",))
        writer.writerow((message,))
        return
    selected = {s["code"] for option in result["options"] for s in option["sections"]}
    concurrent = enrollment.get("concurrent_requirements", {})
    writer.writerow(("رقم المادة", "اسم المادة", "الساعات المعتمدة",
                     "مواد يجب تسجيلها معها", "ضمن الجدول المقترح"))
    for code in enrollment["offered_eligible_courses"]:
        partners = "، ".join(f"{table.names[c]} ({c})" for c in concurrent.get(code, ()))
        writer.writerow((code, table.names[code], table.credits[code], partners,
                         "نعم" if code in selected else "لا"))
