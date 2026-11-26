"""Describe concrete features of the selected itinerary in Arabic."""
from dataclasses import asdict
from itertools import combinations, product

DAYS = ("", "الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")
LABELS = {
    "preferred_days": "الأيام المفضلة", "days_off": "أيام الراحة",
    "fewest_campus_days": "أيام حضور أقل", "lighter_days": "أيام أقصر",
    "time_window": "وقت الدوام", "short_gaps": "انتظار أقل",
    "lunch_break": "استراحة الغداء", "fewer_back_to_back": "محاضرات متتالية أقل",
    "spread_demanding": "توزيع المواد الصعبة",
}


COMPARED = {
    "same": " مماثل للخيار 1.",
    "worse": " الخيار 1 أفضل في هذا التفضيل.",
    "better": " أفضل من الخيار 1 في هذا التفضيل.",
}


def clock(minutes):
    """A time of day, e.g. 09:30. Use duration() for lengths of time."""
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _counted(number, one, two, few, many):
    """Arabic number agreement: 1, 2, 3–10, then 11 and above."""
    if number == 1:
        return one
    if number == 2:
        return two
    return f"{number} {few if 3 <= number <= 10 else many}"


def duration(minutes):
    """A length of time in words, e.g. ساعتان or 4 ساعات و30 دقيقة."""
    hours, rest = divmod(minutes, 60)
    parts = []
    if hours:
        parts.append(_counted(hours, "ساعة واحدة", "ساعتان", "ساعات", "ساعة"))
    if rest or not hours:
        parts.append(_counted(rest, "دقيقة واحدة", "دقيقتان", "دقائق", "دقيقة")
                     if rest else "0 دقيقة")
    return " و".join(parts)


def _credit_words(number):
    return _counted(number, "ساعة معتمدة واحدة", "ساعتين معتمدتين", "ساعات معتمدة",
                    "ساعة معتمدة")


def days_count(number):
    return _counted(number, "يوم واحد", "يومان", "أيام", "يوماً") if number else "لا أيام"


# How to state a preference penalty in words, for comparing an option with option 1.
_AMOUNT = {
    "preferred_days": ("أيام خارج أيامك المفضلة", days_count),
    "days_off": ("أيام راحة فيها محاضرات", days_count),
    "fewest_campus_days": ("أيام الحضور", days_count),
    "lighter_days": ("أطول يوم", duration),
    "time_window": ("الوقت خارج الفترة المفضلة", duration),
    "short_gaps": ("مجموع الانتظار", duration),
    "lunch_break": ("أيام بلا استراحة غداء", days_count),
    "fewer_back_to_back": ("المحاضرات المتتالية", str),
    "spread_demanding": ("اجتماع المواد الصعبة في اليوم نفسه", str),
}


def difference(kind, score, reference):
    """E.g. أيام الحضور: 5 أيام بدلاً من 3 أيام."""
    label, words = _AMOUNT[kind]
    return f"{label}: {words(score)} بدلاً من {words(reference)}"


def _occupied(day_rows, start, end, minutes):
    """Whether the selected classes leave no contiguous lunch break in the window."""
    cursor = start
    for m, _ in day_rows:
        if m.end <= start or m.start >= end:
            continue
        if m.start - cursor >= minutes:
            return False
        cursor = max(cursor, m.end)
    return end - cursor < minutes


def _day_reason(table, day, rows):
    for _, section in rows:
        choices = table.sections[section.code]
        if len(choices) == 1:
            return f"الشعبة الوحيدة لمادة {section.name} ({section.code}) تلتقي يوم {DAYS[day]}."
        if all(any(m.day == day for m in s.meetings) for s in choices):
            return f"كل شعب {section.name} ({section.code}) تلتقي يوم {DAYS[day]}."
    section = rows[0][1]
    return f"الشعبة {section.number} من {section.name} تلتقي يوم {DAYS[day]}."


def _reason(pref, agenda, table, request):
    kind = pref.kind
    if kind in {"preferred_days", "days_off"}:
        return " ".join(_day_reason(table, d, rows) for d, rows in agenda.items()
                        if (d in pref.days) == (kind == "days_off"))
    if kind == "fewest_campus_days":
        examples = [f"{DAYS[d]} ({physical[0].name})" for d, rows in agenda.items()
                    if (physical := [s for _, s in rows if s.building])]
        return "تحتاج إلى الحضور في " + "، ".join(examples) + "."
    if kind == "lighter_days":
        day, rows = max(agenda.items(), key=lambda item: item[1][-1][0].end - item[1][0][0].start)
        first, last = rows[0], rows[-1]
        return (f"أطول يوم هو {DAYS[day]}، من {clock(first[0].start)} ({first[1].name}) "
                f"حتى {clock(last[0].end)} ({last[1].name}).")
    for day, rows in agenda.items():
        if kind == "time_window":
            for m, s in rows:
                if m.start < pref.start or m.end > pref.end:
                    return f"موعد {s.name} يوم {DAYS[day]} من {clock(m.start)} إلى {clock(m.end)}."
        if kind == "lunch_break" and _occupied(rows, pref.start, pref.end, pref.minutes):
            names = "، ".join(s.name for m, s in rows if m.start < pref.end and m.end > pref.start)
            return f"يوم {DAYS[day]}، لا تترك مواعيد {names} استراحة متصلة من {pref.minutes} دقيقة."
        if kind == "spread_demanding":
            names = {s.code: s.name for _, s in rows if s.code in request.demanding}
            if len(names) > 1:
                return f"تجتمع المواد الصعبة {'، '.join(names.values())} يوم {DAYS[day]}."
        for (first, a), (second, b) in zip(rows, rows[1:]):
            gap = second.start - first.end
            if kind == "short_gaps" and gap:
                return f"بين {a.name} و{b.name} يوم {DAYS[day]} انتظار مدته {duration(gap)}."
            if kind == "fewer_back_to_back" and not gap:
                return (f"تبدأ {b.name} فور انتهاء {a.name} يوم {DAYS[day]} "
                        f"عند {clock(second.start)}.")
    return ""


def _assess(pref, score, ideal, reference, agenda, table, request):
    """Score one preference and explain it, comparing with option 1 when given."""
    relative = pref.kind in {"fewest_campus_days", "lighter_days"}
    met = score == (ideal if relative else 0)
    entry = dict(kind=pref.kind, label=LABELS[pref.kind], penalty=score,
                 best_possible=ideal, met=met)
    if reference is not None:
        entry["option_1_penalty"] = reference
        entry["compared_to_option_1"] = ("same" if score == reference
                                         else "better" if score < reference else "worse")
    if met:
        reason = "تحقق التفضيل."
    else:
        reason = _reason(pref, agenda, table, request)
        if score == ideal:
            reason += " هذا أفضل ما تسمح به الشعب المتاحة مع جميع المواد المطلوبة."
        elif reference is None:
            # Option 1 is the lexicographic optimum, so a better score here would
            # require a worse score for the first preference.
            reason += " تحسين هذا التفضيل يتطلب التنازل عن التفضيل الأول."
        else:
            reason += COMPARED[entry["compared_to_option_1"]]
    entry["explanation"] = reason.strip()
    return entry


def option(table, request, sections, scores, best, credits, rank, reference=None):
    """Attach a weekly itinerary, objective scores, and reasons for unmet preferences.

    ``reference`` holds option 1's two scores; it is None for option 1 itself.
    """
    agenda = {}
    for section in sections:
        for meeting in section.meetings:
            agenda.setdefault(meeting.day, []).append((meeting, section))
    agenda = {d: sorted(agenda[d], key=lambda pair: pair[0]) for d in (7, 1, 2, 3, 4, 5, 6)
              if d in agenda}
    campus = [d for d, rows in agenda.items() if any(s.building for _, s in rows)]
    assessments = [
        _assess(pref, score, ideal, None if reference is None else reference[index],
                agenda, table, request)
        for index, (pref, score, ideal) in enumerate(zip(request.preferences, scores, best))
    ]
    if not agenda:
        title = "لا توجد محاضرات بمواعيد في هذا الفصل"
    else:
        span = max(rows[-1][0].end - rows[0][0].start for rows in agenda.values())
        attendance = ("الحضور " + "، ".join(DAYS[d] for d in campus) if campus
                      else "دراسة عن بُعد")
        title = f"{attendance}، وأطول يوم يمتد {duration(span)}"
    worse = reference is not None and scores[0] > reference[0]
    if worse:
        first = request.preferences[0].kind
        title = (f"أقل توافقاً مع تفضيلك الأول ({difference(first, scores[0], reference[0])}): "
                 + title)
    weekly = [dict(day=d, start=m.start, end=m.end, section_id=s.id, course_code=s.code)
              for d, rows in agenda.items() for m, s in rows]
    return dict(rank=rank, title=title, worse_on_first_preference=worse,
                explanation=f"يشمل هذا الخيار جميع المواد المطلوبة "
                f"بمجموع {_credit_words(credits)}. {title}.", campus_days=campus,
                sections=[asdict(s) for s in sections], week=weekly, preferences=assessments)


def _pair_reason(table, a, b):
    for x, y in product(a.meetings, b.meetings):
        if x.day == y.day and max(x.start, y.start) < min(x.end, y.end):
            return "overlap"
    physical = sorted((m, s.id, s.building) for s in (a, b) if s.building for m in s.meetings)
    for (x, _, src), (y, _, dst) in zip(physical, physical[1:]):
        if x.day == y.day and src != dst and y.start - x.end < table.travel.get((src, dst), 0):
            return "travel"
    return "other"


def conflict(table, codes):
    """State only causes that hold across the possible section choices."""
    names = [f"{table.names[c]} ({c})" for c in codes]
    if len(codes) == 1 and not table.sections.get(codes[0]):
        detail = f"لا توجد شعبة ذات مواعيد منشورة لمادة {names[0]}."
    elif len(codes) == 2:
        reasons = {_pair_reason(table, a, b) for a, b in
                   product(table.sections[codes[0]], table.sections[codes[1]])}
        if reasons == {"overlap"}:
            detail = f"كل شعبة من {names[0]} تتداخل زمنياً مع كل شعبة من {names[1]}."
        elif reasons == {"travel"}:
            detail = f"لا يكفي وقت التنقل بين شعبتي {names[0]} و{names[1]} في أي اختيار."
        else:
            detail = f"لا يمكن جمع {names[0]} و{names[1]} مع احترام المواعيد ووقت التنقل."
    else:
        detail = "لا توجد مجموعة شعب تجمع المواد التالية دون تداخل أو نقص في وقت التنقل: "
        detail += "، ".join(names) + "."
    return dict(courses=codes, explanation=detail)
