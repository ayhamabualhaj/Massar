"""Read one student's request: their record from massar_data and their own choices."""
from dataclasses import dataclass

from student_optimizer.core.load import load_limits


def integer(value, low, high=None):
    """Exclude booleans and accept only integers within the given bounds."""
    return type(value) is int and value >= low and (high is None or value <= high)


@dataclass(frozen=True)
class Preference:
    kind: str
    days: tuple[int, ...] = ()
    start: int = 0
    end: int = 1440
    minutes: int = 0


@dataclass(frozen=True)
class Request:
    program_id: str
    courses: tuple[str, ...]  # the courses the student asked for (requested_courses)
    demanding: frozenset[str]
    preferences: tuple[Preference, ...]
    min_credits: int
    max_credits: int
    difficulty: str = "medium"
    previously_enrolled: tuple[str, ...] = ()
    passed_courses: frozenset[str] = frozenset()
    unresolved_courses: frozenset[str] = frozenset()
    retake_courses: frozenset[str] = frozenset()
    target_credits: int | None = None
    remaining_hours: int | None = None
    # True when the term load follows the year rules instead of fixed credit_limits.
    automatic_load: bool = False
    load_rule: str | None = None
    # Hours from related/university courses the student already plans this term.
    outside_hours: int | None = None
    # (min, max, target) for the whole term when a load rule applies.
    term_limits: tuple[int, int, int] | None = None
    # (min, max) on college courses alone, and whether the target counts only them.
    college_limits: tuple[int, int] | None = None
    college_target: bool = False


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
# The settings every request must carry. The backend holds the defaults, so nothing is filled in
# here: a missing setting is an error. Those in NULLABLE may be null, which has a meaning.
SETTINGS = ("difficulty", "requested_courses", "demanding", "preferences", "target_credits",
            "credit_limits", "outside_hours")
NULLABLE = {"target_credits", "credit_limits", "outside_hours"}

# The fixed settings of the college's own planning: its demand and the check of its timetable treat
# every student alike and ignore their personal settings. Not a default for students.
NEUTRAL_SETTINGS = {"difficulty": "medium", "requested_courses": [], "demanding": [], "preferences": [],
                    "target_credits": None, "credit_limits": None, "outside_hours": None}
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


def _transcript(attempts):
    """Count a pass once across repeated attempts. Unconfirmed attempts earn no credit."""
    if not isinstance(attempts, list):
        raise ValueError("أدخل سجل التسجيل السابق في قائمة.")
    history, passed, unresolved, unpassed = {}, set(), set(), set()
    for attempt in attempts:
        if not isinstance(attempt, dict):
            raise ValueError("أدخل كل تسجيل سابق برمز المادة ونتيجته.")
        _keys(attempt, {"course_code", "status"})
        code, status = attempt.get("course_code"), attempt.get("status")
        if not isinstance(code, str) or not code.strip():
            raise ValueError("أدخل رمز المادة في سجل الطالب.")
        if status not in ("passed", "failed", "in_progress", "unknown"):
            raise ValueError(f"حدّد نتيجة التسجيل السابق للمادة {code}.")
        history[code] = None
        if status == "passed":
            passed.add(code)
        elif status in ("in_progress", "unknown"):
            unresolved.add(code)
        else:
            unpassed.add(code)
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


def neutral_request(record, requested_courses=()):
    """The request the college plans with: the student's major and record, and NEUTRAL_SETTINGS
    instead of any personal setting. The timetable check names the courses to take."""
    return parse_request({**record, **NEUTRAL_SETTINGS, "requested_courses": list(requested_courses)})


def parse_request(row, *, difficulty=None):
    """Read the student's record and all their settings, then apply an optional one-run pace."""
    _keys(row, {*SETTINGS, "program_id", "previously_enrolled", "remaining_hours"})
    if missing := [name for name in SETTINGS if name not in row]:
        raise ValueError("إعدادات الطالب ناقصة: " + "، ".join(missing) + ".")
    if empty := [name for name in SETTINGS if row[name] is None and name not in NULLABLE]:
        raise ValueError("إعدادات لا تقبل القيمة null: " + "، ".join(empty) + ".")
    level = row["difficulty"] if difficulty is None else difficulty
    if not isinstance(level, str) or level not in PRESETS:
        raise ValueError("اختر مستوى الجدول من easy أو medium أو hard.")
    if "program_id" not in row:
        raise ValueError("أدخل تخصص الطالب في program_id وسجلّه لحساب المواد المتاحة.")
    program = row["program_id"]
    if not isinstance(program, str) or not program.strip():
        raise ValueError("أدخل رمز تخصص الطالب.")
    if "previously_enrolled" not in row:
        raise ValueError("أرفق سجل الطالب، أو قائمة فارغة للطالب الجديد.")
    history, passed, unresolved, retakes = _transcript(row["previously_enrolled"])
    courses = _codes(row["requested_courses"])
    demanding = frozenset(_codes(row["demanding"]))
    remaining = row.get("remaining_hours")
    if remaining is not None and not integer(remaining, 1):
        raise ValueError("أدخل الساعات المتبقية للتخرج كعدد صحيح موجب.")
    outside = row["outside_hours"]
    if outside is not None and not integer(outside, 0):
        raise ValueError("أدخل ساعات متطلبات الجامعة كعدد صحيح غير سالب.")
    limits = row["credit_limits"]
    automatic = limits is None
    if outside is not None and not automatic:
        raise ValueError("استخدم outside_hours مع الحدود التلقائية (credit_limits: null).")
    target = row["target_credits"]
    if automatic:
        # Provisional until plan() knows the earned hours; see resolve_load.
        low, high, _ = load_limits(level, None, remaining, outside).scheduled
        if target is not None and not integer(target, 0):
            raise ValueError("يجب أن يكون هدف الساعات عدداً صحيحاً.")
    else:
        _keys(limits, {"min", "max"})
        low, high = limits.get("min"), limits.get("max")
        if not integer(low, 0) or not integer(high, low):
            raise ValueError("حدود الساعات المعتمدة غير صالحة.")
        if target is not None and not integer(target, low, high):
            raise ValueError("يجب أن يقع هدف الساعات ضمن حدود الفصل.")
    return Request(program_id=program.strip().upper(), courses=courses, demanding=demanding,
                   preferences=_priorities(row["preferences"], level),
                   min_credits=low, max_credits=high, difficulty=level,
                   previously_enrolled=history, passed_courses=passed,
                   unresolved_courses=unresolved, retake_courses=retakes, target_credits=target,
                   remaining_hours=remaining, automatic_load=automatic, outside_hours=outside)
