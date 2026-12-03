"""Read private inputs and atomically write owner-only planner output."""
import argparse
import json
import os
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from . import load_timetable, parse_request, plan
from .loader import DEFAULT_COLLEGE, default_run, read_json
from .request import LEVEL_NAMES
from .table import write_eligible_courses, write_table

STUDENT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_SETTINGS = STUDENT_DIR / "settings.json"
STUDENTS = STUDENT_DIR / "students"


def _student_file(name):
    """Resolve a student's name (a file name in students/, with or without .json)."""
    path = STUDENTS / (name if name.endswith(".json") else f"{name}.json")
    if Path(name).name != name or not path.is_file():
        available = "، ".join(sorted(p.stem for p in STUDENTS.glob("*.json"))) or "لا يوجد"
        raise ValueError(f"لا يوجد طالب باسم {name}. الطلاب المتاحون: {available}")
    return path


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
    if result["status"] == "infeasible":
        return "\n".join([*lines, result["conflict"]["explanation"]])
    item, = result["options"]
    lines.append(f"جدولك ({LEVEL_NAMES[result['difficulty']]}) — {item['explanation']}")
    choices = [f"{s['name']} (شعبة {s['number']})" if s["meetings"]
               else f"{s['name']} (بدون مواعيد محاضرات)" for s in item["sections"]]
    lines.append("  " + "، ".join(choices))
    chosen = {s["code"] for s in item["sections"]}
    for code in enrollment.get("retake_courses", []):
        if code in chosen:
            lines.append(f"  إعادة مادة سابقة: {code} ضمن الجدول")
        else:
            reason = enrollment["unavailable_reasons"].get(code, "لم تتسع لها الساعات أو المواعيد.")
            lines.append(f"  إعادة مادة سابقة: {code} غير مدرجة — {reason}")
    for pref in item["preferences"]:
        if not pref["met"]:
            lines.append(f"  {pref['label']}: {pref['explanation']}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="خطّط أسبوعك من جدول الكلية المنشور.")
    parser.add_argument("--run", type=Path,
                        help="مسار الجدول المنشور (افتراضياً: آخر جدول نشرته الكلية)")
    parser.add_argument("--student",
                        help="اسم الطالب من مجلد students (افتراضياً: student في settings.json)")
    parser.add_argument("--request", type=Path, help="ملف طلب طالب من أي مسار آخر")
    parser.add_argument("--settings", type=Path, default=DEFAULT_SETTINGS,
                        help="ملف إعدادات الجدول والتفضيلات")
    parser.add_argument("--difficulty", choices=LEVEL_NAMES,
                        help="مستوى الجدول لهذه المرة: سهل، متوسط أو مكثف")
    parser.add_argument("--college", type=Path, default=DEFAULT_COLLEGE, help="مجلد بيانات الكلية")
    default_output = STUDENT_DIR / "output" / "schedules.csv"
    parser.add_argument("--output", type=Path, default=default_output,
                        help="مسار ملف CSV أو JSON (افتراضياً: output/schedules.csv)")
    args = parser.parse_args(argv)
    try:
        settings = read_json(args.settings)
        if not isinstance(settings, dict):
            raise ValueError("ملف الإعدادات غير صالح.")
        # Which student to plan for: --request, then --student, then settings.json.
        chosen = settings.pop("student", None)
        if args.request is None:
            name = args.student or chosen
            if not isinstance(name, str) or not name:
                raise ValueError("اختر الطالب: ضع اسمه في \"student\" داخل settings.json "
                                 "أو استخدم --student.")
            args.request = _student_file(name)
    except (OSError, json.JSONDecodeError, UnicodeError):
        print("تعذّرت قراءة ملف الإعدادات.", file=sys.stderr)
        return 2
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    print(f"الطالب: {args.request.stem}", file=sys.stderr)
    output = args.output.resolve()
    destinations = [output]
    eligibility_path = default_output.with_name("eligible_courses.csv")
    if output == default_output.resolve():
        destinations.append(eligibility_path.resolve())
    inputs = {p.resolve() for p in (args.request, args.run, args.settings) if p is not None}
    inside_college = any(path.is_relative_to(p.resolve()) for path in destinations
                         for p in (args.college, DEFAULT_COLLEGE))
    collision = inputs.intersection(destinations) or len(set(destinations)) < len(destinations)
    if inside_college or collision:
        print("اختر مجلد إخراج مستقلاً عن ملفات الكلية والطلب.", file=sys.stderr)
        return 2
    table = None
    try:
        if args.run is None:
            args.run = default_run(args.college)
            print(f"الجدول المنشور: {args.run}", file=sys.stderr)
        request = parse_request(read_json(args.request), settings,
                                difficulty=args.difficulty)
        table = load_timetable(args.run, args.college)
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
    except OSError:
        print("تعذّر حفظ ملف الخيارات.", file=sys.stderr)
        return 2
    print(f"ملف النتائج: {output}", file=sys.stderr)
    if result["status"] == "invalid":
        print(result["message"], file=sys.stderr)
        return 2
    print(_summary(result))
    return 0 if result["options"] else 1
