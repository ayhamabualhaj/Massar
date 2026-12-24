"""Labs meet once a week, for one hour, on the lab days only (Tuesday and Thursday).

The days are ``lab_days`` in ``data/meeting_patterns.json``. The rule is for lab courses (``kind``
lab in ``massar_data/input/courses.json``), not for lectures held in a lab room. A strict rule: the
search is given no other day, and the checker refuses a timetable that breaks it.
"""

from collections import Counter

from college_optimizer.core.shared.errors import need
from college_optimizer.models.constants import SCHEDULED
from college_optimizer.models.records import Context, Data, Result

LAB_MINUTES = 60


def is_lab_pattern(pattern, days) -> bool:
    """One meeting of one hour, on a lab day."""
    return len(pattern['days']) == 1 and pattern['days'][0] in days and pattern['duration'] == LAB_MINUTES


def with_lab_days(data: Data, lab_codes: set[str], days: list[int]) -> Data:
    """Let every section of the ``lab_codes`` courses meet on ``days`` only, for one hour.

    Both days are offered to every lab, whatever its past sections used.
    """
    allowed = {}
    for day in days:
        same_day = [pid for pid, p in data['patterns'].items() if is_lab_pattern(p, [day])]
        need(same_day, f'data/meeting_patterns.json: no one-hour meeting pattern on lab day {day}.')
        # The pattern with the most start times: an evening-only one would leave the lab no choice.
        allowed[day] = max(same_day, key=lambda pid: len(data['patterns'][pid]['starts']))
    patterns = list(allowed.values())
    options = dict(data.get('section_pattern_options', {}))
    sections, codes = [], set()
    for section in data['sections']:
        if section['course_code'] in lab_codes and section['status'] == SCHEDULED:
            codes.add(section['course_code'])
            options[section['id']] = list(patterns)
            sections.append(dict(section, pattern_id=patterns[0]))
        else:
            sections.append(section)
    output = dict(
        data,
        sections=sections,
        section_pattern_options=options,
        lab_days=dict(days=list(days), course_codes=sorted(codes)),
    )
    if 'estimated_meeting_patterns' in data:
        output['estimated_meeting_patterns'] = [
            dict(row, pattern_ids=list(patterns)) if row['course_code'] in codes else row
            for row in data['estimated_meeting_patterns']
        ]
    return output


def lab_day_errors(ctx: Context, event_id: str, pattern: dict) -> list[str]:
    """What is wrong with this event's weekly meetings when it is a lab."""
    rule = ctx['data'].get('lab_days')
    if not rule or is_lab_pattern(pattern, rule['days']):
        return []
    codes = {ctx['sections'][sid]['course_code'] for sid in ctx['events'][event_id]['source_ids']}
    return [f'{event_id}: a lab must meet once, for one hour, on a lab day.'] * bool(
        codes & set(rule['course_codes'])
    )


def move_labs_in_hint(data: Data, hints: Result | None) -> Result | None:
    """The previous timetable with each lab on another day moved to the lab day with fewest labs.

    A starting point for the search only: a moved lab may clash there, and the search or the
    staffing step then gives it another time.
    """
    rule = data.get('lab_days')
    if not rule or not isinstance(hints, dict) or not hints.get('planned_sections'):
        return hints
    labs = [s for s in hints['planned_sections'] if s.get('course_code') in rule['course_codes']]
    options = data['section_pattern_options']
    allowed = next(
        (options[s['id']] for s in data['sections'] if s['course_code'] in rule['course_codes']), []
    )
    if not allowed:
        return hints
    day_of = {pid: p['days'][0] for pid, p in data['patterns'].items() if is_lab_pattern(p, rule['days'])}
    counts = Counter(day_of[s['pattern_id']] for s in labs if s['pattern_id'] in day_of)
    moved = {}
    for section in labs:
        if section['pattern_id'] in allowed:
            continue
        same_day = [pid for pid in allowed if day_of[pid] == day_of.get(section['pattern_id'])]
        if same_day:
            moved[section['id']] = same_day[0]
            continue
        moved[section['id']] = min(allowed, key=lambda pid: counts[day_of[pid]])
        counts[day_of[moved[section['id']]]] += 1
    if not moved:
        return hints
    assignments = []
    for a in hints['assignments']:
        if a['event_id'] in moved:
            pattern = data['patterns'][moved[a['event_id']]]
            end = a['start'] + pattern['duration']
            meetings = [dict(day=day, start=a['start'], end=end) for day in pattern['days']]
            assignments.append(dict(a, meetings=meetings))
        else:
            assignments.append(a)
    return dict(
        hints,
        planned_sections=[
            dict(s, pattern_id=moved.get(s['id'], s['pattern_id'])) for s in hints['planned_sections']
        ],
        assignments=assignments,
    )
