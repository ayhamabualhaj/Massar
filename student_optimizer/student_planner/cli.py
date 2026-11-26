"""Read private inputs and atomically write owner-only planner output."""
import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

from . import load_timetable, parse_request, plan
from .loader import DEFAULT_COLLEGE, default_run, read_json

STUDENT_DIR = Path(__file__).resolve().parents[1]


def _publish(path, result):
    stream = tempfile.NamedTemporaryFile(dir=path.parent, prefix=".student-options-",
                                         mode="w", encoding="utf-8", delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            json.dump(result, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _summary(result):
    if result["status"] == "infeasible":
        return result["conflict"]["explanation"]
    lines = []
    for number, item in enumerate(result["options"], 1):
        lines.append(f"الخيار {number} — {item['explanation']}")
        choices = [f"{s['name']} (شعبة {s['number']})" if s["meetings"]
                   else f"{s['name']} (بدون مواعيد محاضرات)" for s in item["sections"]]
        lines.append("  " + "، ".join(choices))
        for pref in item["preferences"]:
            if not pref["met"]:
                lines.append(f"  {pref['label']}: {pref['explanation']}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="خطّط أسبوعك من جدول الكلية المنشور.")
    parser.add_argument("--run", type=Path,
                        help="مسار الجدول المنشور (افتراضياً: آخر جدول نشرته الكلية)")
    parser.add_argument("--request", type=Path,
                        help="ملف طلب الطالب (افتراضياً: request.json إن وُجد، وإلا المثال)")
    parser.add_argument("--college", type=Path, default=DEFAULT_COLLEGE, help="مجلد بيانات الكلية")
    parser.add_argument("--output", type=Path, default=Path("options.json"),
                        help="ملف الخيارات الناتج (افتراضياً: options.json في المجلد الحالي)")
    args = parser.parse_args(argv)
    if args.request is None:
        local = Path("request.json")
        args.request = local if local.is_file() else STUDENT_DIR / "example.request.json"
        print(f"الطلب المستخدم: {args.request}", file=sys.stderr)
    if args.run is None:
        try:
            args.run = default_run(args.college)
        except ValueError as error:
            print(error, file=sys.stderr)
            return 2
        print(f"الجدول المنشور: {args.run}", file=sys.stderr)
    output = args.output.resolve()
    inside_college = any(output.parent.is_relative_to(p.resolve())
                         for p in (args.college, DEFAULT_COLLEGE))
    if inside_college or output.resolve() in (args.request.resolve(), args.run.resolve()):
        print("اختر مجلد إخراج مستقلاً عن ملفات الكلية والطلب.", file=sys.stderr)
        return 2
    try:
        table = load_timetable(args.run, args.college)
        request = parse_request(read_json(args.request))
        result = plan(table, request)
    except (OSError, KeyError, TypeError, AttributeError, json.JSONDecodeError, UnicodeError):
        result = dict(status="invalid", options=[], message="تعذّرت قراءة بيانات الطلب أو الكلية.")
    except ValueError as error:
        result = dict(status="invalid", options=[], message=str(error))
    try:
        _publish(output, result)
    except OSError:
        print("تعذّر حفظ ملف الخيارات.", file=sys.stderr)
        return 2
    if result["status"] == "invalid":
        print(result["message"], file=sys.stderr)
        return 2
    print(_summary(result))
    return 0 if result["options"] else 1
