"""Parse a student's anonymous, ordered preferences and required course codes."""
from dataclasses import dataclass, replace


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
LEVEL_NAMES = {"easy": "سهل", "medium": "متوسط", "hard": "مكثف"}


# Term-load rules used when credit_limits is not set. Each rule bounds the whole term:
# college courses and related courses (calculus, physics, ...) are scheduled from the
# university timetable; university courses fill the rest without a time or a name.
FIRST_YEAR_HOURS = 24
FIRST_YEAR_TERM = (9, 12, 12)
# A first-year student usually takes 6 college (IT) hours, sometimes 3 or 9, and fills
# the rest with easy university courses or a related course such as calculus.
FIRST_YEAR_COLLEGE = (3, 9, 6)
TERM_MIN = 9
# A regular term's hours follow the chosen pace, aiming at the top of the range.
REGULAR_TERMS = {"easy": (9, 12, 12), "medium": (13, 15, 15), "hard": (16, 18, 18)}
# At least 6 of them come from the college, so related courses such as calculus still fit
# under easy's and medium's maximum. The college aim leaves room for one university course
# (3 hours): medium aims at 12 college hours, easy at 9, hard at 15. Related and university
# courses make up the rest of the term.
REGULAR_COLLEGE_MIN = 6
FINAL_TERM_MAX = 21
EASY_FINAL_TERM = (9, 12, 12)
UNIVERSITY_COURSE_HOURS = 3
LOAD_RULES = {
    "first_year": "سنة أولى: 9–12 ساعة للفصل، منها عادة 6 ساعات من مواد الكلية "
                  "والباقي من متطلبات الجامعة أو المواد المساندة مثل التفاضل والتكامل.",
    "final_term": "الفصل الأخير: تسجيل الساعات المتبقية كلها هو الخيار الأمثل.",
    "final_term_easy": "الفصل الأخير بجدول سهل: 9–12 ساعة، ويؤجَّل الباقي.",
    "regular": "فصل عادي بمستوى {level}: {low}–{high} ساعة (الهدف {target})، منها {college_low}–{college_high} "
               "ساعة من مواد الكلية.",
}
SHORT_TERM = " المواد المتاحة هذا الفصل تكفي {hours} ساعة فقط، أقل من الحد الأدنى {low}."


def regular_college(term):
    """(min, max, target) of a regular term's college hours."""
    return REGULAR_COLLEGE_MIN, term[1], term[2] - UNIVERSITY_COURSE_HOURS


@dataclass(frozen=True)
class Load:
    term: tuple[int, int, int]       # (min, max, target) for every course this term
    scheduled: tuple[int, int, int]  # the same for college + related (timed) courses
    college: tuple[int, int] | None  # extra (min, max) on college courses alone
    college_target: bool            # measure the target on college hours instead
    rule: str


def load_limits(difficulty, completed=None, remaining=None, outside=None):
    """Return the term's Load from progress and any chosen university hours (`outside`)."""
    if remaining is not None and remaining <= FINAL_TERM_MAX:
        low = min(TERM_MIN, remaining)
        if difficulty == "easy":
            term = tuple(min(x, remaining) for x in EASY_FINAL_TERM)
            rule = "final_term_easy"
        else:
            term, rule = (low, remaining, remaining), "final_term"
    elif completed is not None and completed < FIRST_YEAR_HOURS:
        term, rule = FIRST_YEAR_TERM, "first_year"
    else:
        term, rule = REGULAR_TERMS[difficulty], "regular"
    low, high, target = term
    shares = {"first_year": FIRST_YEAR_COLLEGE, "regular": regular_college(term)}
    college = shares[rule][:2] if rule in shares else None
    if outside is None:
        if rule == "first_year":
            # Aim for 6 college hours; related courses join only when requested.
            c_low, _, c_target = FIRST_YEAR_COLLEGE
            return Load(term, (c_low, high, c_target), college, True, rule)
        if rule == "regular":
            # Aim at the college target; related courses still join as the plan needs them, and
            # university hours bring the term up to its minimum and target afterwards.
            return Load(term, (college[0], high, shares[rule][2]), college, True, rule)
        return Load(term, term, None, False, rule)
    if outside >= high:
        raise ValueError(f"ساعات متطلبات الجامعة ({outside}) تملأ الفصل كله "
                         f"(الحد الأقصى {high}).")
    if college:
        # Many university hours leave less room than the usual college minimum.
        college = (min(college[0], high - outside), college[1])
    scheduled = (max(college[0] if college else 0, low - outside), high - outside,
                 max(0, target - outside))
    if college:
        scheduled = (scheduled[0], scheduled[1], max(scheduled[0], scheduled[2]))
    return Load(term, scheduled, college, False, rule)


def resolve_load(request, completed=None):
    """Apply the term rules once the student's completed hours are known."""
    if not request.automatic_load:
        return request
    if completed is None:
        completed = request.completed_hours
    load = load_limits(request.difficulty, completed, request.remaining_hours,
                       request.outside_hours)
    low, high, target = load.scheduled
    if request.target_credits is not None:
        bounds = load.college if load.college_target else (low, high)
        if not bounds[0] <= request.target_credits <= bounds[1]:
            raise ValueError(f"هدف الساعات {request.target_credits} خارج نطاق هذا الفصل "
                             f"({bounds[0]}–{bounds[1]}).")
        target = request.target_credits
    return replace(request, min_credits=low, max_credits=high, target_credits=target,
                   load_rule=load.rule, term_limits=load.term, college_limits=load.college,
                   college_target=load.college_target)


def outside_suggestion(request, scheduled_hours):
    """University hours that bring the term to its target, within its limits."""
    if request.outside_hours is not None:
        return request.outside_hours
    low, high, target = request.term_limits
    hours = max(0, min(high - scheduled_hours, max(target, low) - scheduled_hours))
    # University courses are 3 hours: round to whole courses, up when the term allows it.
    whole = -(-hours // UNIVERSITY_COURSE_HOURS) * UNIVERSITY_COURSE_HOURS
    if scheduled_hours + whole > high:
        whole -= UNIVERSITY_COURSE_HOURS
    return max(0, whole)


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
        if status not in ("passed", "failed", "in_progress", "unknown"):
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
                    "requested_courses", "demanding", "outside_hours"}
    _keys(defaults, configurable)
    _keys(row, configurable | {"courses", "eligible_courses", "previously_enrolled",
                               "program_id", "passed_courses", "completed_hours",
                               "remaining_hours"})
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
    remaining = row.get("remaining_hours")
    if remaining is not None and not integer(remaining, 1):
        raise ValueError("أدخل الساعات المتبقية للتخرج كعدد صحيح موجب.")
    outside = row.get("outside_hours")
    if outside is not None and not integer(outside, 0):
        raise ValueError("أدخل ساعات متطلبات الجامعة كعدد صحيح غير سالب.")
    limits = row.get("credit_limits")
    automatic = limits is None
    if outside is not None and not automatic:
        raise ValueError("استخدم outside_hours مع الحدود التلقائية (credit_limits: null).")
    target = row.get("target_credits")
    if automatic:
        # Provisional until plan() knows the earned hours; see resolve_load.
        low, high, _ = load_limits(level, earned, remaining, outside).scheduled
        if target is not None and not integer(target, 0):
            raise ValueError("يجب أن يكون هدف الساعات عدداً صحيحاً.")
    else:
        _keys(limits, {"min", "max"})
        low, high = limits.get("min"), limits.get("max")
        if not integer(low, 0) or not integer(high, low):
            raise ValueError("حدود الساعات المعتمدة غير صالحة.")
        if target is not None and not integer(target, low, high):
            raise ValueError("يجب أن يقع هدف الساعات ضمن حدود الفصل.")
    return Request(courses, demanding, _priorities(row.get("preferences", []), level),
                   low, high, level, eligible, history, target, program, passed, unresolved, earned,
                   retakes, remaining, automatic, None, outside)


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
