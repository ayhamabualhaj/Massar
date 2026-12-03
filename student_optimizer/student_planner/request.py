"""Parse a student's anonymous, ordered preferences and required course codes."""
from dataclasses import dataclass

from .loader import integer


@dataclass(frozen=True)
class Preference:
    kind: str
    days: tuple[int, ...] = ()
    start: int = 0
    end: int = 1440
    minutes: int = 0


@dataclass(frozen=True)
class Request:
    courses: tuple[str, ...]
    demanding: frozenset[str]
    preferences: tuple[Preference, ...]
    min_credits: int
    max_credits: int
    difficulty: str = "medium"
    eligible_courses: tuple[str, ...] | None = None
    previously_enrolled: tuple[str, ...] = ()
    target_credits: int | None = None
    program_id: str | None = None
    passed_courses: frozenset[str] = frozenset()
    unresolved_courses: frozenset[str] = frozenset()
    completed_hours: int | None = None
    retake_courses: frozenset[str] = frozenset()


SIMPLE = {"fewest_campus_days", "lighter_days", "short_gaps", "fewer_back_to_back",
          "spread_demanding"}

# Personal priorities come first. The selected pace breaks the remaining ties.
PRESETS = {
    "easy": (Preference("lighter_days"), Preference("spread_demanding"),
             Preference("fewer_back_to_back")),
    "medium": (Preference("max_day_span", minutes=300), Preference("fewest_campus_days"),
               Preference("short_gaps")),
    "hard": (Preference("fewest_campus_days"), Preference("short_gaps"),
             Preference("lighter_days")),
}
LEVEL_NAMES = {"easy": "سهل", "medium": "متوسط", "hard": "مكثف"}


def _keys(row, allowed):
    if not isinstance(row, dict) or set(row) - allowed:
        raise ValueError("الطلب يحتوي على حقول غير معروفة.")


def _codes(values):
    if not isinstance(values, list) or not all(isinstance(x, str) and x.strip() for x in values):
        raise ValueError("أدخل رموز المواد كنصوص.")
    if len(set(values)) != len(values):
        raise ValueError("يجب إدخال رمز كل مادة مرة واحدة فقط.")
    return tuple(values)


def _transcript(row):
    """Count a pass once across repeated attempts. Unconfirmed attempts earn no credit."""
    passed = set(_codes(row.get("passed_courses", [])))
    attempts = row.get("previously_enrolled", [])
    if not isinstance(attempts, list):
        raise ValueError("أدخل سجل التسجيل السابق في قائمة.")
    history, unresolved, unpassed = {}, set(), set()
    for attempt in attempts:
        if isinstance(attempt, str):
            code, status = attempt, "unknown"
        else:
            _keys(attempt, {"course_code", "status"})
            code, status = attempt.get("course_code"), attempt.get("status")
        if not isinstance(code, str) or not code.strip():
            raise ValueError("أدخل رمز المادة في سجل الطالب.")
        if status not in ("passed", "failed", "withdrawn", "in_progress", "unknown"):
            raise ValueError(f"حدّد نتيجة التسجيل السابق للمادة {code}.")
        history[code] = None
        if status == "passed":
            passed.add(code)
        elif status in ("in_progress", "unknown"):
            unresolved.add(code)
        else:
            unpassed.add(code)
    for code in sorted(passed - history.keys()):
        history[code] = None
    return (tuple(history), frozenset(passed), frozenset(unresolved - passed),
            frozenset(unpassed - passed - unresolved))


def _minutes(value):
    """Read a 24-hour HH:MM setting or the existing minutes-from-midnight format."""
    if isinstance(value, str):
        parts = value.split(":")
        if (len(parts) == 2 and all(p.isascii() and p.isdigit() for p in parts)
                and len(parts[0]) <= 2 and len(parts[1]) == 2 and int(parts[1]) < 60):
            return 60 * int(parts[0]) + int(parts[1])
        raise ValueError("أدخل الوقت بصيغة HH:MM أو بالدقائق من منتصف الليل.")
    return value


def _preference(row):
    if not isinstance(row, dict) or not isinstance(row.get("kind"), str):
        raise ValueError("حدّد نوع التفضيل.")
    kind = row["kind"]
    if kind in SIMPLE:
        _keys(row, {"kind"})
        return Preference(kind)
    if kind == "max_day_span":
        _keys(row, {"kind", "minutes"})
        if not integer(row.get("minutes"), 1, 1440):
            raise ValueError("حدّد طول اليوم المفضّل بالدقائق.")
        return Preference(kind, minutes=row["minutes"])
    if kind in {"preferred_days", "days_off"}:
        _keys(row, {"kind", "days"})
        days = row.get("days")
        if not isinstance(days, list) or not days or not all(integer(d, 1, 7) for d in days):
            raise ValueError("أدخل أيام التفضيل من 1 (الأحد) إلى 7 (السبت).")
        return Preference(kind, tuple(sorted(set(days))))
    if kind not in {"time_window", "lunch_break"}:
        raise ValueError("نوع التفضيل غير معروف.")
    lunch = kind == "lunch_break"
    fields = {"kind", "start", "end"}
    _keys(row, fields | {"minutes"} if lunch else fields)
    if not {"start", "end"}.intersection(row):
        raise ValueError("حدّد بداية الفترة المفضّلة أو نهايتها.")
    start, end = _minutes(row.get("start", 0)), _minutes(row.get("end", 1440))
    if not integer(start, 0, 1439) or not integer(end, start + 1, 1440):
        raise ValueError("الفترة الزمنية غير صالحة.")
    minutes = row.get("minutes", 30) if lunch else 0
    if lunch and not (fields <= row.keys() and integer(minutes, 1, end - start)):
        raise ValueError("حدّد فترة الغداء ومدة استراحة ضمن تلك الفترة.")
    return Preference(kind, start=start, end=end, minutes=minutes)


def _priorities(rows, difficulty):
    if not isinstance(rows, list):
        raise ValueError("أدخل التفضيلات في قائمة حسب الأولوية.")
    chosen = {}
    for row in rows:
        if not isinstance(row, dict) or type(row.get("enabled", True)) is not bool:
            raise ValueError("يجب أن يكون تفعيل التفضيل true أو false.")
        if not row.get("enabled", True):
            continue
        pref = _preference({k: v for k, v in row.items() if k != "enabled"})
        if pref.kind in chosen:
            raise ValueError("أدخل كل نوع من التفضيلات المفعلة مرة واحدة فقط.")
        chosen[pref.kind] = pref
    for pref in PRESETS[difficulty]:
        chosen.setdefault(pref.kind, pref)
    return tuple(chosen.values())


def parse_request(row, settings=None, *, difficulty=None):
    """Apply shared defaults, then student choices and an optional one-run pace."""
    defaults = {} if settings is None else settings
    configurable = {"difficulty", "preferences", "credit_limits", "target_credits",
                    "requested_courses", "demanding"}
    _keys(defaults, configurable)
    _keys(row, configurable | {"courses", "eligible_courses", "previously_enrolled",
                               "program_id", "passed_courses", "completed_hours"})
    row = {**defaults, **row}
    level = row.get("difficulty", "medium") if difficulty is None else difficulty
    if not isinstance(level, str) or level not in PRESETS:
        raise ValueError("اختر مستوى الجدول من easy أو medium أو hard.")
    eligible = _codes(row["eligible_courses"]) if "eligible_courses" in row else None
    program = row.get("program_id")
    earned = row.get("completed_hours")
    if "program_id" in row:
        if not isinstance(program, str) or not program.strip():
            raise ValueError("أدخل رمز تخصص الطالب.")
        program = program.strip().upper()
        if "courses" in row or eligible is not None:
            raise ValueError("تُحسب أهلية الطالب من خطة التخصص وسجله تلقائياً.")
        if "previously_enrolled" not in row and "passed_courses" not in row:
            raise ValueError("أرفق سجل الطالب، أو قائمة فارغة للطالب الجديد.")
        if earned is not None and not integer(earned, 0):
            raise ValueError("أدخل الساعات المنجزة كعدد صحيح غير سالب.")
        history, passed, unresolved, retakes = _transcript(row)
    else:
        if "passed_courses" in row or "completed_hours" in row:
            raise ValueError("أدخل program_id لتطبيق خطة التخصص على سجل الطالب.")
        history = _codes(row.get("previously_enrolled", []))
        passed = unresolved = retakes = frozenset()
    requested = _codes(row.get("requested_courses", []))
    if "courses" in row and (eligible is not None or requested):
        raise ValueError("استخدم requested_courses مع ملف الأهلية بدلاً من courses.")
    if (program is None and eligible is None
            and ("courses" not in row or "previously_enrolled" in row)):
        raise ValueError("أدخل تخصص الطالب في program_id وسجلّه لحساب المواد المتاحة.")
    courses = _codes(row["courses"]) if "courses" in row else requested
    pool = courses if eligible is None else eligible
    outside = [code for code in courses if code not in pool]
    if outside:
        raise ValueError("مواد مطلوبة غير مدرجة في قائمة الأهلية: " + "، ".join(outside))
    demanding = frozenset(_codes(row.get("demanding", [])))
    if program is None and ((eligible is None and not courses) or demanding.difference(pool)):
        raise ValueError("حدّد المواد الصعبة من قائمة مواد الطالب.")
    limits = row.get("credit_limits", {"min": 12, "max": 18})
    _keys(limits, {"min", "max"})
    low, high = limits.get("min"), limits.get("max")
    if not integer(low, 0) or not integer(high, low):
        raise ValueError("حدود الساعات المعتمدة غير صالحة.")
    target = row.get("target_credits")
    if target is not None and not integer(target, low, high):
        raise ValueError("يجب أن يقع هدف الساعات ضمن حدود الفصل.")
    return Request(courses, demanding, _priorities(row.get("preferences", []), level),
                   low, high, level, eligible, history, target, program, passed, unresolved, earned,
                   retakes)


def check_credits(table, request):
    """Report an invalid course choice or credit total before solving."""
    for code in request.courses:
        if code not in table.credits:
            raise ValueError(f"رمز المادة {code} غير موجود في الخطة.")
    training = [code for code in request.courses
                if getattr(table.activities.get(code), "kind", None) == "field_training"]
    if training and len(request.courses) > 1:
        raise ValueError("التدريب الميداني يُسجَّل وحده في الفصل.")
    total = sum(table.credits[code] for code in request.courses)
    # A field-training semester is exempt from the usual minimum load.
    low = 0 if training else request.min_credits
    if not low <= total <= request.max_credits:
        raise ValueError(f"مجموع الساعات {total} خارج النطاق المسموح "
                         f"({request.min_credits}–{request.max_credits}).")
    return total
