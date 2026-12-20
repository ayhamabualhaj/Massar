"""Verify returned section IDs and the weekly itinerary independently of CP-SAT."""
from dataclasses import replace

from student_optimizer.core.eligibility import assess


def check_credits(table, request):
    """Raise on an unknown course, field training with other courses, or a credit total out of
    range; return the total."""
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


def verify(table, request, sections):
    """Raise on any credit, membership or overlap violation."""
    codes = tuple(s.code for s in sections)
    academic = assess(table, request)
    for code in codes:
        missing = set(academic.concurrent.get(code, ())) - set(codes)
        if missing:
            needs = "، ".join(sorted(missing))
            raise ValueError(f"{code}: يلزم تسجيل المتطلب المتزامن {needs}")
    if (not codes or len(set(codes)) != len(codes) or set(request.courses) - set(codes)
            or set(codes) - set(academic.offered)):
        raise ValueError("يجب احترام أهلية الطالب وجميع مواده المطلوبة.")
    credits = check_credits(table, replace(request, courses=codes))
    events = []
    for section in sections:
        activity = table.activities.get(section.code)
        if section not in table.sections.get(section.code, ()) and section != activity:
            raise ValueError("شعبة غير موجودة في الجدول المنشور.")
        events.extend((m, section.id) for m in section.meetings)
    for day in range(1, 8):
        agenda = sorted(event for event in events if event[0].day == day)
        previous = None
        for meeting, _ in agenda:
            if previous and meeting.start < previous.end:
                raise ValueError("يوجد تداخل في أوقات المحاضرات.")
            previous = meeting
    return credits
