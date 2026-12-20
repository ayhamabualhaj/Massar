"""Plan one student's week from the university timetable.

    python -m student_optimizer --student 04_CS_year3

The student comes from --request, else --student, else "student" in settings.json. Their own
choices (pace, wanted courses, preferences) come with them: the "settings" of their record in
massar_data/input/students.json, or of their file. The week goes to
massar_data/output/student/schedule.csv (with eligible_courses.csv next to it), and a summary
in Arabic is printed.
"""
import argparse
import json
import sys
from pathlib import Path

from massar_data import input_folder, load_input, output_folder
from massar_data.core import views
from student_optimizer import parse_request, plan
from student_optimizer.adapters.catalog import read_json
from student_optimizer.adapters.files import replace_safely
from student_optimizer.adapters.table import write_eligible_courses, write_table
from student_optimizer.adapters.university import load_university_timetable, university_timetable
from student_optimizer.core.request import LEVEL_NAMES

STUDENT_DIR = Path(__file__).resolve().parents[1]
COLLEGE_DIR = STUDENT_DIR.parent / "college_optimizer"
# Only names the student to plan for when none is given on the command line.
DEFAULT_SETTINGS = STUDENT_DIR / "settings.json"
# The chosen student's schedule and eligible courses are published in
# massar_data/output/student/, next to the demand and the timetable check.
STUDENT_OUTPUT = output_folder("student")
EXAMPLES = STUDENT_DIR / "examples"


def _student(name):
    """Find a student: an example file in examples/ (with or without .json), else a
    student_id in massar_data/input/students.json. Returns (file path or None, record or None);
    a record from students.json carries the student's own "settings" when they have any."""
    path = EXAMPLES / (name if name.endswith(".json") else f"{name}.json")
    if Path(name).name == name and path.is_file():
        return path, None
    data = load_input()
    records = dict(views.student_records(data))
    if name in records:
        settings = views.student_settings(data).get(name)
        return None, records[name] if settings is None else {**records[name], "settings": settings}
    available = "، ".join(sorted(p.stem for p in EXAMPLES.glob("*.json"))) or "لا يوجد"
    raise ValueError(f"لا يوجد طالب باسم {name} في examples/ ولا في massar_data/input/students.json. "
                     f"أمثلة متاحة: {available}")


def _chosen_student():
    """The student named in settings.json."""
    run = read_json(DEFAULT_SETTINGS)
    if not isinstance(run, dict) or set(run) - {"student"}:
        raise ValueError("settings.json يحدد الطالب فقط: \"student\". إعدادات كل طالب في "
                         "\"settings\" ضمن سجله في massar_data/input/students.json أو في ملفه.")
    return run.get("student")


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
                        help="اسم ملف طالب من مجلد examples أو رقمه في massar_data/input/students.json "
                             "(افتراضياً: student في settings.json)")
    parser.add_argument("--request", type=Path, help="ملف طلب طالب من أي مسار آخر")
    parser.add_argument("--difficulty", choices=LEVEL_NAMES,
                        help="مستوى الجدول لهذه المرة: سهل، متوسط أو مكثف")
    default_output = STUDENT_OUTPUT / "schedule.csv"
    parser.add_argument("--output", type=Path, default=default_output,
                        help="مسار ملف CSV أو JSON (افتراضياً: massar_data/output/student/schedule.csv)")
    args = parser.parse_args(argv)
    try:
        # Which student to plan for: --request, then --student, then settings.json.
        record, label = None, None
        if args.request is None:
            name = args.student or _chosen_student()
            if not isinstance(name, str) or not name:
                raise ValueError("اختر الطالب: ضع اسمه في \"student\" داخل settings.json "
                                 "أو استخدم --student.")
            args.request, record = _student(name)
            label = name.removesuffix(".json")
    except (OSError, json.JSONDecodeError, UnicodeError):
        print("تعذّرت قراءة ملف الإعدادات.", file=sys.stderr)
        return 2
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    print(f"الطالب: {label or args.request.stem}", file=sys.stderr)
    output = args.output.resolve()
    destinations = [output]
    eligibility_path = STUDENT_OUTPUT / "eligible_courses.csv"
    if output == default_output.resolve():
        destinations.append(eligibility_path.resolve())
    inputs = {p.resolve() for p in (args.request, DEFAULT_SETTINGS) if p is not None}
    inside_college = any(path.is_relative_to(p.resolve()) for path in destinations
                         for p in (COLLEGE_DIR, input_folder()))
    collision = inputs.intersection(destinations) or len(set(destinations)) < len(destinations)
    if inside_college or collision:
        print("اختر مجلد إخراج مستقلاً عن ملفات الكلية والطلب وبيانات الإدخال.", file=sys.stderr)
        return 2
    table, result = None, None
    try:
        row = record if record is not None else read_json(args.request)
        request = parse_request(_with_own_settings(row), difficulty=args.difficulty)
        # The shared university timetable in massar_data/output/ (the published college
        # timetable + the outside-college sections), rebuilt if out of date.
        university = university_timetable()
        print(f"الجدول الجامعي: {university}", file=sys.stderr)
        table = load_university_timetable(university)
    except (OSError, KeyError, TypeError, AttributeError, json.JSONDecodeError, UnicodeError):
        result = dict(status="invalid", options=[], message="تعذّرت قراءة بيانات الطلب أو الكلية.")
    except ValueError as error:
        result = dict(status="invalid", options=[], message=str(error))
    if result is None:
        # Only the planner's own refusals are caught here; a bug in it stops with its traceback.
        try:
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
            with replace_safely(eligibility_path, "utf-8-sig") as stream:
                write_eligible_courses(stream, result, table)
            print(f"ملف المواد المؤهلة: {eligibility_path}", file=sys.stderr)
    except OSError:
        print("تعذّر حفظ ملف الخيارات.", file=sys.stderr)
        return 2
    print(f"ملف النتائج: {output}", file=sys.stderr)
    if result["status"] == "invalid":
        print(result["message"], file=sys.stderr)
        return 2
    print(_summary(result))
    return 0 if result["options"] else 1
