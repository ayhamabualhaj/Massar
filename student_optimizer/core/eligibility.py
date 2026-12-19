"""Apply a single program's degree-plan rules to an individual academic record."""
from dataclasses import dataclass


@dataclass
class Eligibility:
    completed_hours: int
    eligible: tuple[str, ...]
    offered: tuple[str, ...]
    concurrent: dict[str, tuple[str, ...]]
    blocked: dict[str, str]
    # Eligible courses outside the college timetable: code -> "related" or "university".
    outside: dict[str, str]


# Eligible, but the timetable has no section of it this term: either the college set
# "offered": false in massar_data/input/courses.json, or the college optimizer did not open it.
NOT_OFFERED = "لا توجد شعبة منشورة هذا الفصل."

def _available_together(candidates, concurrent, blocked):
    """Remove dependents of unavailable courses, including chains of concurrent requirements."""
    remaining = dict.fromkeys(candidates)
    while True:
        removed = {}
        for code in remaining:
            missing = [c for c in concurrent[code] if c not in remaining]
            if missing:
                removed[code] = "يتطلب التسجيل المتزامن مع: " + "، ".join(missing)
        if not removed:
            return tuple(remaining)
        for code in removed:
            del remaining[code]
        blocked.update(removed)


def assess(table, request):
    """List eligible IT courses and the same-term registrations each one still requires."""
    program = table.programs.get(request.program_id)
    if not program:
        choices = "، ".join(sorted(table.programs))
        raise ValueError(f"لم نعثر على خطة التخصص {request.program_id}. "
                         f"التخصصات المتاحة: {choices}")
    if not table.scheduling_scope:
        raise ValueError("لم يُحدّد نطاق مواد الكلية في ملف الخطط.")
    passed = request.passed_courses
    hours = request.completed_hours
    if hours is None:
        hours = sum(program[c]["credit_hours"] for c in passed if c in program)
    concurrent, blocked, outside = {}, {}, {}
    for code, row in program.items():
        kind = table.course_types.get(code, "college")
        # College and related courses can be scheduled; university courses never are.
        college = kind != "university" and row["category"] in table.scheduling_scope
        # Reasons are reported for college courses only; outside courses are just listed.
        reasons = blocked if college else {}
        if code in passed:
            reasons[code] = "اجتاز الطالب المادة سابقاً."
            continue
        if code in request.unresolved_courses:
            reasons[code] = "يلزم تأكيد نتيجة التسجيل السابق."
            continue
        threshold = row["minimum_completed_hours"] or 0
        if hours < threshold:
            reasons[code] = f"تتطلب {threshold} ساعة منجزة، والمنجز {hours}."
            continue
        outstanding = [r for r in row["requirements"] if r["course_code"] not in passed]
        strict = [r["course_code"] for r in outstanding if not r["concurrent_allowed"]]
        if strict:
            reasons[code] = "يجب اجتياز المتطلب السابق: " + "، ".join(strict)
            continue
        if college:
            concurrent[code] = tuple(r["course_code"] for r in outstanding)
        else:
            outside[code] = kind

    eligible = _available_together(concurrent, concurrent, blocked)
    published = []
    for code in eligible:
        if table.sections.get(code) or code in table.activities:
            published.append(code)
        elif table.course_types.get(code) == "related":
            outside[code] = "related"  # Registered with its own department, no times here.
        else:
            blocked[code] = NOT_OFFERED
    offered = _available_together(published, concurrent, blocked)
    return Eligibility(hours, eligible, offered, {c: concurrent[c] for c in eligible}, blocked,
                       outside)
