"""Read private inputs and atomically write owner-only planner output."""
import argparse
import json
import os
import shutil
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from massar_data import input_folder, load_input, output_folder
from massar_data.core import views
from student_optimizer import load_timetable, parse_request, plan
from student_optimizer.adapters.loader import DEFAULT_COLLEGE, read_json
from student_optimizer.adapters.table import write_eligible_courses, write_table
from student_optimizer.adapters.university import (
    COLLEGE_TIMETABLE,
    load_university_timetable,
    write_university_timetable,
)
from student_optimizer.core.request import LEVEL_NAMES

STUDENT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_SETTINGS = STUDENT_DIR / "settings.json"
# The schedule is published in massar_data/output/student/ (one student: the one chosen for
# this run), next to the demand and the timetable check. The planner's other file (eligible
# courses) stays in output/ here.
STUDENT_OUTPUT = output_folder("student")
# Files earlier versions wrote into output/, removed so they are not mistaken for this run.
LEGACY_OUTPUTS = ("schedules.csv", "students", "student schedule", "course_requests.json",
                  "timetable_check.csv")
EXAMPLES = STUDENT_DIR / "examples"


def _student(name):
    """Find a student: an example file in examples/ (with or without .json), else a
    student_id in massar_data/input/students.json. Returns (file path or None, record or None)."""
    path = EXAMPLES / (name if name.endswith(".json") else f"{name}.json")
    if Path(name).name == name and path.is_file():
        return path, None
    records = dict(views.student_records(load_input()))
    if name in records:
        return None, records[name]
    available = "، ".join(sorted(p.stem for p in EXAMPLES.glob("*.json"))) or "لا يوجد"
    raise ValueError(f"لا يوجد طالب باسم {name} في examples/ ولا في massar_data/input/students.json. "
                     f"أمثلة متاحة: {available}")


@contextmanager
def _output_file(path):
    """Replace the destination only after the private temporary file is complete."""
    as_csv = path.suffix.lower() == ".csv"
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=path.parent, prefix=".student-options-",
                                         mode="w", encoding="utf-8-sig" if as_csv else "utf-8",
                                         newline="", delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            yield stream
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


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


def _remove_legacy_outputs(output_dir):
    """Remove what earlier versions wrote into output/, so it is not mistaken for this run.

    Nothing else is removed: massar_data/output/student/ also holds the demand and the check.
    """
    for name in LEGACY_OUTPUTS:
        stale = output_dir / name
        if stale.is_dir() and not stale.is_symlink():
            shutil.rmtree(stale)
        elif stale.exists() or stale.is_symlink():
            stale.unlink()


def main(argv=None):
    parser = argparse.ArgumentParser(description="خطّط أسبوعك من جدول الكلية المنشور.")
    parser.add_argument("--run", type=Path,
                        help="جدول الكلية المنشور فقط (result.json) بدلاً من الجدول الجامعي")
    parser.add_argument("--student",
                        help="اسم ملف طالب من مجلد examples أو رقمه في massar_data/input/students.json "
                             "(افتراضياً: student في settings.json)")
    parser.add_argument("--request", type=Path, help="ملف طلب طالب من أي مسار آخر")
    parser.add_argument("--settings", type=Path, default=DEFAULT_SETTINGS,
                        help="ملف إعدادات الجدول والتفضيلات")
    parser.add_argument("--difficulty", choices=LEVEL_NAMES,
                        help="مستوى الجدول لهذه المرة: سهل، متوسط أو مكثف")
    parser.add_argument("--college", type=Path, default=DEFAULT_COLLEGE, help="مجلد بيانات الكلية")
    output_dir = STUDENT_DIR / "output"
    default_output = STUDENT_OUTPUT / "schedule.csv"
    parser.add_argument("--output", type=Path, default=default_output,
                        help="مسار ملف CSV أو JSON (افتراضياً: massar_data/output/student/schedule.csv)")
    args = parser.parse_args(argv)
    try:
        settings = read_json(args.settings)
        if not isinstance(settings, dict):
            raise ValueError("ملف الإعدادات غير صالح.")
        # Which student to plan for: --request, then --student, then settings.json.
        chosen = settings.pop("student", None)
        record, label = None, None
        if args.request is None:
            name = args.student or chosen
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
    eligibility_path = output_dir / "eligible_courses.csv"
    if output == default_output.resolve():
        destinations.append(eligibility_path.resolve())
    inputs = {p.resolve() for p in (args.request, args.run, args.settings) if p is not None}
    inside_college = any(path.is_relative_to(p.resolve()) for path in destinations
                         for p in (args.college, DEFAULT_COLLEGE, input_folder()))
    collision = inputs.intersection(destinations) or len(set(destinations)) < len(destinations)
    if inside_college or collision:
        print("اختر مجلد إخراج مستقلاً عن ملفات الكلية والطلب وبيانات الإدخال.", file=sys.stderr)
        return 2
    table = None
    try:
        request = parse_request(record if record is not None else read_json(args.request), settings,
                                difficulty=args.difficulty)
        if args.run is None:
            # Default: the university timetable (the college timetable published in
            # massar_data/output/college/ + the outside-college sections).
            university = write_university_timetable(college_timetable=COLLEGE_TIMETABLE)
            print(f"الجدول الجامعي: {university}", file=sys.stderr)
            table = load_university_timetable(university)
        else:
            table = load_timetable(args.run)
        result = plan(table, request)
    except (OSError, KeyError, TypeError, AttributeError, json.JSONDecodeError, UnicodeError):
        result = dict(status="invalid", options=[], message="تعذّرت قراءة بيانات الطلب أو الكلية.")
    except (ValueError, RuntimeError) as error:
        result = dict(status="invalid", options=[], message=str(error))
    try:
        with _output_file(output) as stream:
            if output.suffix.lower() == ".csv":
                write_table(stream, result)
            else:
                json.dump(result, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
        if len(destinations) == 2:
            with _output_file(eligibility_path) as stream:
                write_eligible_courses(stream, result, table)
            print(f"ملف المواد المؤهلة: {eligibility_path}", file=sys.stderr)
            _remove_legacy_outputs(output_dir)
    except OSError:
        print("تعذّر حفظ ملف الخيارات.", file=sys.stderr)
        return 2
    print(f"ملف النتائج: {output}", file=sys.stderr)
    if result["status"] == "invalid":
        print(result["message"], file=sys.stderr)
        return 2
    print(_summary(result))
    return 0 if result["options"] else 1
