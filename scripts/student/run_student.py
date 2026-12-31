"""Plan one student's week from the university timetable.

    .venv/bin/python scripts/student/run_student.py                        # massar_data/input/student.json
    .venv/bin/python scripts/student/run_student.py --difficulty easy      # this run only
    .venv/bin/python scripts/student/run_student.py --request mine.json    # a student file from anywhere
    .venv/bin/python scripts/student/run_student.py --student 2004_AI_004  # a test student of students.json

It plans the one student whose data it is given: massar_data/input/student.json, which holds
their major, course record and settings, without an ID. The backend knows whose data it sent.
--request reads another file, and --student takes a record of massar_data/input/students.json. Their own choices (pace, wanted courses, preferences) come with
them: the "settings" of their record, or of their file. Every
setting must be there: the backend holds the defaults, and a missing one is an error. The week goes to
massar_data/output/student/student_schedule.csv (with student_schedule.json, the same for the
backend, next to it), and a summary
in Arabic is printed.
"""
import argparse
import json
import sys
from pathlib import Path

from massar_data import input_folder, load_input, load_limits, output_folder, usable_cores
from massar_data.core import views
from massar_data.models.contract import STUDENT_FILE
from student_optimizer import parse_request, plan
from student_optimizer.adapters.catalog import read_json, teacher_and_room_ids
from student_optimizer.adapters.files import replace_safely
from student_optimizer.adapters.table import write_schedule_json, write_table
from student_optimizer.adapters.university import (
    COLLEGE_TIMETABLE,
    load_university_timetable,
    students_changed_since,
    university_timetable,
)
from student_optimizer.core.request import LEVEL_NAMES
from student_optimizer.core.solver import search_limits

COLLEGE_DIR = Path(__file__).resolve().parents[2] / "college_optimizer"
# The chosen student's schedule and eligible courses are published in
# massar_data/output/student/, next to the demand and the confirmed courses.
STUDENT_OUTPUT = output_folder("student")


def _student(student_id):
    """The student's record in massar_data/input/students.json, with their own "settings"."""
    data = load_input()
    records = dict(views.student_records(data))
    if student_id not in records:
        raise ValueError(f"لا يوجد طالب برقم {student_id} في massar_data/input/students.json.")
    return {**records[student_id], "settings": views.student_settings(data)[student_id]}


def _request_file(path):
    """The student's data in a file; a mistake in its JSON is reported with its line."""
    try:
        return read_json(path)
    except json.JSONDecodeError as error:
        raise ValueError(f"ملف الطالب {path} ليس JSON صالحاً: {error}") from error


def _with_own_settings(row):
    """The record with the student's own settings beside it, as the planner reads them."""
    if not isinstance(row, dict) or "settings" not in row:
        return row
    row = dict(row)
    settings = row.pop("settings")
    if not isinstance(settings, dict) or settings.keys() & row.keys():
        raise ValueError("إعدادات الطالب غير صالحة.")
    return {**row, **settings}


def _summary(result):
    lines = []
    enrollment = result.get("enrollment", {})
    if "program_id" in enrollment:
        concurrent = enrollment["concurrent_requirements"]
        offerings = [code + (" (مع " + "، ".join(concurrent[code]) + ")" if code in concurrent
                             else "") for code in enrollment["offered_eligible_courses"]]
        lines.append("المواد المؤهلة المطروحة: " + ("، ".join(offerings) or "لا توجد"))
    if rule := result.get("credit_rule"):
        term, timed = rule["term"], rule["scheduled"]
        text = (f"ساعات الفصل {term['min']}–{term['max']} (الهدف {term['target']})، "
                f"منها في الجدول {timed['min']}–{timed['max']}")
        if college := rule.get("college"):
            text += f"، ومواد الكلية وحدها {college['min']}–{college['max']}"
            if "target" in college:
                text += f" (الهدف {college['target']})"
        lines.append(text + ". " + rule["explanation"])
    if result["status"] == "infeasible":
        return "\n".join([*lines, result["conflict"]["explanation"]])
    item, = result["options"]
    lines.append(f"جدولك ({LEVEL_NAMES[result['difficulty']]}) — {item['explanation']}")
    choices = [f"{s['name']} (شعبة {s['number']})" if s["meetings"]
               else f"{s['name']} (بدون مواعيد محاضرات)" for s in item["sections"]]
    lines.append("  " + "، ".join(choices))
    chosen = {s["code"] for s in item["sections"]}
    outside = enrollment.get("outside_eligible_courses", [])
    types = enrollment.get("course_types", {})
    for code in enrollment.get("retake_courses", []):
        if code in chosen:
            lines.append(f"  إعادة مادة سابقة: {code} ضمن الجدول")
        elif types.get(code) == "university":
            lines.append(f"  إعادة مادة سابقة: {code} متطلب جامعة — ضمن ساعات متطلبات الجامعة")
        elif any(c["code"] == code for c in outside):
            lines.append(f"  إعادة مادة سابقة: {code} تُسجَّل من قسمها خارج الكلية")
        else:
            reason = enrollment["unavailable_reasons"].get(code, "لم تتسع لها الساعات أو المواعيد.")
            lines.append(f"  إعادة مادة سابقة: {code} غير مدرجة — {reason}")
    related = [s["name"] for s in item["sections"] if types.get(s["code"]) == "related"]
    if related:
        lines.append("  مواد مساندة من خارج الكلية ضمن الجدول: " + "، ".join(related))
    if rule and rule.get("university_hours"):
        lines.append(f"  أضف {rule['university_hours']} ساعات من متطلبات الجامعة "
                     "(تُختار عند التسجيل، بدون موعد هنا).")
    if outside:
        lines.append("  مواد مساندة مؤهلة تُسجَّل من قسمها: "
                     + "، ".join(f"{c['name']} ({c['code']})" for c in outside))
    for pref in item["preferences"]:
        if not pref["met"]:
            lines.append(f"  {pref['label']}: {pref['explanation']}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="خطّط أسبوعك من الجدول الجامعي.")
    parser.add_argument("--student",
                        help="رقم الطالب في massar_data/input/students.json")
    parser.add_argument("--request", type=Path, help="ملف طلب طالب من أي مسار آخر")
    parser.add_argument("--difficulty", choices=LEVEL_NAMES,
                        help="مستوى الجدول لهذه المرة: سهل، متوسط أو مكثف")
    default_output = STUDENT_OUTPUT / "student_schedule.csv"
    parser.add_argument("--output", type=Path, default=default_output,
                        help="مسار ملف CSV أو JSON (افتراضياً: massar_data/output/student/student_schedule.csv)")
    args = parser.parse_args(argv)
    try:
        # Which student to plan for: --request, else --student, else student.json.
        record, label = None, None
        if args.request is None and args.student:
            record, label = _student(args.student), args.student
        elif args.request is None:
            args.request = input_folder() / STUDENT_FILE
            if not args.request.is_file():
                raise ValueError(f"لا يوجد ملف بيانات الطالب: {args.request}")
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    print(f"الطالب: {label or args.request.stem}", file=sys.stderr)
    output = args.output.resolve()
    destinations = [output]
    schedule_json_path = STUDENT_OUTPUT / "student_schedule.json"
    if output == default_output.resolve():
        destinations.append(schedule_json_path.resolve())
    inputs = {p.resolve() for p in (args.request,) if p is not None}
    inside_college = any(path.is_relative_to(p.resolve()) for path in destinations
                         for p in (COLLEGE_DIR, input_folder()))
    collision = inputs.intersection(destinations) or len(set(destinations)) < len(destinations)
    if inside_college or collision:
        print("اختر مجلد إخراج مستقلاً عن ملفات الكلية والطلب وبيانات الإدخال.", file=sys.stderr)
        return 2
    result = None
    teacher_ids, room_ids = {}, {}
    try:
        limits = load_limits().student
        row = record if record is not None else _request_file(args.request)
        request = parse_request(_with_own_settings(row), difficulty=args.difficulty)
        # The shared university timetable in massar_data/output/ (the published college
        # timetable + the outside-college sections), rebuilt if out of date.
        university = university_timetable()
        print(f"الجدول الجامعي: {university}", file=sys.stderr)
        table = load_university_timetable(university)
        teacher_ids, room_ids = teacher_and_room_ids()
        if COLLEGE_TIMETABLE.is_file() and (newer := students_changed_since()):
            print(f"تنبيه: تغيّر الملف {newer} بعد بناء جدول الكلية، فالجدول مبني على بيانات قديمة. "
                  "لتحديثه شغّل: python scripts/college/run_college.py", file=sys.stderr)
    except (OSError, KeyError, TypeError, AttributeError, json.JSONDecodeError, UnicodeError):
        result = dict(status="invalid", options=[], message="تعذّرت قراءة بيانات الطلب أو الكلية.")
    except ValueError as error:
        result = dict(status="invalid", options=[], message=str(error))
    if result is None:
        # Only the planner's own refusals are caught here; a bug in it stops with its traceback.
        try:
            with search_limits(usable_cores(limits.cores), limits.ram_mb, limits.time_limit_seconds):
                result = plan(table, request)
        except (ValueError, RuntimeError) as error:
            result = dict(status="invalid", options=[], message=str(error))
    encoding = "utf-8-sig" if output.suffix.lower() == ".csv" else "utf-8"
    try:
        with replace_safely(output, encoding) as stream:
            if output.suffix.lower() == ".csv":
                write_table(stream, result)
            else:
                json.dump(result, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
        if len(destinations) == 2:
            with replace_safely(schedule_json_path) as stream:
                write_schedule_json(stream, result, teacher_ids, room_ids)
    except OSError:
        print("تعذّر حفظ ملف الخيارات.", file=sys.stderr)
        return 2
    print(f"ملف النتائج: {output}", file=sys.stderr)
    if result["status"] == "invalid":
        print(result["message"], file=sys.stderr)
        return 2
    print(_summary(result))
    return 0 if result["options"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
