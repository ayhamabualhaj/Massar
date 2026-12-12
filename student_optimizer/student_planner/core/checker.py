"""Verify returned section IDs and the weekly itinerary independently of CP-SAT."""
from dataclasses import replace

from student_planner.core.eligibility import assess
from student_planner.core.request import check_credits


def verify(table, request, sections):
    """Raise on any credit, membership, overlap, or directional travel violation."""
    codes = tuple(s.code for s in sections)
    eligible = request.eligible_courses
    if request.program_id is not None:
        academic = assess(table, request)
        eligible = academic.offered
        for code in codes:
            missing = set(academic.concurrent.get(code, ())) - set(codes)
            if missing:
                needs = "، ".join(sorted(missing))
                raise ValueError(f"{code}: يلزم تسجيل المتطلب المتزامن {needs}")
    if eligible is not None:
        if (not codes or len(set(codes)) != len(codes) or set(request.courses) - set(codes)
                or set(codes) - set(eligible)):
            raise ValueError("يجب احترام أهلية الطالب وجميع مواده المطلوبة.")
    elif sorted(codes) != sorted(request.courses):
        raise ValueError("يجب اختيار شعبة واحدة لكل مادة مطلوبة.")
    credits = check_credits(table, replace(request, courses=codes))
    events = []
    for section in sections:
        activity = table.activities.get(section.code)
        if section not in table.sections.get(section.code, ()) and section != activity:
            raise ValueError("شعبة غير موجودة في الجدول المنشور.")
        events.extend((m, section.id, section.building) for m in section.meetings)
    for day in range(1, 8):
        agenda = sorted(event for event in events if event[0].day == day)
        previous = None
        last_building, departure = None, 0
        for meeting, _, building in agenda:
            if previous and meeting.start < previous.end:
                raise ValueError("يوجد تداخل في أوقات المحاضرات.")
            if building:
                if last_building and last_building != building:
                    gap = table.travel.get((last_building, building), 0)
                    if meeting.start - departure < gap:
                        raise ValueError("الوقت بين القاعتين لا يكفي للتنقل.")
                last_building, departure = building, meeting.end
            previous = meeting
    return credits
