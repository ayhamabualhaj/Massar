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
    # (min, max, target) for the whole term when a load rule applies.
    term_limits: tuple[int, int, int] | None = None
    # (min, max) on college courses alone, and whether the target counts only them.
    college_limits: tuple[int, int] | None = None
    college_target: bool = False


# The student's own wishes (WISHES) come first, in this order. The kinds below belong to the pace
# (difficulty) and cannot be sent.
WISHES = ("preferred_days", "time_window", "lunch_break")
# The selected pace breaks the remaining ties.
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
SETTINGS = ("difficulty", "requested_courses", "demanding", *WISHES, "target_credits", "credit_limits")
NULLABLE = {"time_window", "lunch_break", "target_credits", "credit_limits"}

# The fixed settings of the college's own planning: its demand and the check of its timetable treat
# every student alike and ignore their personal settings. Not a default for students.
NEUTRAL_SETTINGS = {"difficulty": "medium", "requested_courses": [], "demanding": [], "preferred_days": [],
                    "time_window": None, "lunch_break": None, "target_credits": None, "credit_limits": None}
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


def _preferred_days(days):
    if not isinstance(days, list) or not all(integer(d, 0, 6) for d in days):
        raise ValueError("أدخل الأيام المفضّلة من 0 (الأحد) إلى 6 (السبت).")
    return Preference("preferred_days", tuple(sorted(set(days))))


def _time_window(window):
    _keys(window, {"start", "end"})
    if not window:
        raise ValueError("حدّد بداية الفترة المفضّلة أو نهايتها.")
    return Preference("time_window", **_period(window))


def _lunch_break(lunch):
    _keys(lunch, {"start", "end", "minutes"})
    if not {"start", "end"} <= lunch.keys():
        raise ValueError("حدّد بداية فترة الغداء ونهايتها.")
    period, minutes = _period(lunch), lunch.get("minutes", 30)
    if not integer(minutes, 1, period["end"] - period["start"]):
        raise ValueError("حدّد مدة استراحة ضمن فترة الغداء.")
    return Preference("lunch_break", minutes=minutes, **period)


def _period(row):
    start, end = _minutes(row.get("start", 0)), _minutes(row.get("end", 1440))
    if not integer(start, 0, 1439) or not integer(end, start + 1, 1440):
        raise ValueError("الفترة الزمنية غير صالحة.")
    return dict(start=start, end=end)


def _priorities(row, difficulty):
    """The student's wishes in the order of WISHES, then the priorities of the pace."""
    wishes = [_preferred_days(row["preferred_days"])] if row["preferred_days"] != [] else []
    if row["time_window"] is not None:
        wishes.append(_time_window(row["time_window"]))
    if row["lunch_break"] is not None:
        wishes.append(_lunch_break(row["lunch_break"]))
    return (*wishes, *PRESETS[difficulty])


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
    limits = row["credit_limits"]
    automatic = limits is None
    target = row["target_credits"]
    if automatic:
        # Provisional until plan() knows the earned hours; see resolve_load.
        low, high, _ = load_limits(level, None, remaining).scheduled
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
                   preferences=_priorities(row, level),
                   min_credits=low, max_credits=high, difficulty=level,
                   previously_enrolled=history, passed_courses=passed,
                   unresolved_courses=unresolved, retake_courses=retakes, target_credits=target,
                   remaining_hours=remaining, automatic_load=automatic)
