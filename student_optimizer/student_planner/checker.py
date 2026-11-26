"""Verify returned section IDs and the weekly itinerary independently of CP-SAT."""
from .request import check_credits


def verify(table, request, sections):
    """Raise on any credit, membership, overlap, or directional travel violation."""
    check_credits(table, request)
    if sorted(s.code for s in sections) != sorted(request.courses):
        raise ValueError("يجب اختيار شعبة واحدة لكل مادة مطلوبة.")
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
