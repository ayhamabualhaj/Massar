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
    preferences: tuple[Preference, Preference]
    min_credits: int
    max_credits: int


SIMPLE = {"fewest_campus_days", "lighter_days", "short_gaps", "fewer_back_to_back",
          "spread_demanding"}


def _keys(row, allowed):
    if not isinstance(row, dict) or set(row) - allowed:
        raise ValueError("الطلب يحتوي على حقول غير معروفة.")


def _codes(values):
    if not isinstance(values, list) or not all(isinstance(x, str) and x.strip() for x in values):
        raise ValueError("أدخل رموز المواد كنصوص.")
    if len(set(values)) != len(values):
        raise ValueError("يجب إدخال رمز كل مادة مرة واحدة فقط.")
    return tuple(values)


def _preference(row):
    if not isinstance(row, dict) or not isinstance(row.get("kind"), str):
        raise ValueError("حدّد نوع التفضيل.")
    kind = row["kind"]
    if kind in SIMPLE:
        _keys(row, {"kind"})
        return Preference(kind)
    if kind in {"preferred_days", "days_off"}:
        _keys(row, {"kind", "days"})
        days = row.get("days")
        if not isinstance(days, list) or not days or not all(integer(d, 1, 7) for d in days):
            raise ValueError("أدخل أيام التفضيل من 1 إلى 7.")
        return Preference(kind, tuple(sorted(set(days))))
    if kind not in {"time_window", "lunch_break"}:
        raise ValueError("نوع التفضيل غير معروف.")
    lunch = kind == "lunch_break"
    fields = {"kind", "start", "end"}
    _keys(row, fields | {"minutes"} if lunch else fields)
    if not {"start", "end"}.intersection(row):
        raise ValueError("حدّد بداية الفترة المفضّلة أو نهايتها.")
    start, end = row.get("start", 0), row.get("end", 1440)
    if not integer(start, 0, 1439) or not integer(end, start + 1, 1440):
        raise ValueError("الفترة الزمنية غير صالحة.")
    minutes = row.get("minutes", 30) if lunch else 0
    if lunch and not (fields <= row.keys() and integer(minutes, 1, end - start)):
        raise ValueError("حدّد فترة الغداء ومدة استراحة ضمن تلك الفترة.")
    return Preference(kind, start=start, end=end, minutes=minutes)


def parse_request(row):
    """Validate the request structure before accessing the schedule model."""
    _keys(row, {"courses", "demanding", "preferences", "credit_limits"})
    courses = _codes(row.get("courses"))
    demanding = frozenset(_codes(row.get("demanding", [])))
    if not courses or demanding.difference(courses):
        raise ValueError("اختر موادك أولاً، ثم حدّد المواد الصعبة من بينها.")
    limits = row.get("credit_limits", {"min": 12, "max": 18})
    _keys(limits, {"min", "max"})
    low, high = limits.get("min"), limits.get("max")
    if not integer(low, 0) or not integer(high, low):
        raise ValueError("حدود الساعات المعتمدة غير صالحة.")
    prefs = row.get("preferences")
    if not isinstance(prefs, list) or len(prefs) != 2:
        raise ValueError("اختر تفضيلين ورتّبهما.")
    first, second = map(_preference, prefs)
    if first.kind == second.kind:
        raise ValueError("اختر نوعين مختلفين من التفضيلات.")
    return Request(courses, demanding, (first, second), low, high)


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
