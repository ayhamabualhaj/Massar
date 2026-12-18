"""Check the scheduling input and organize it for the solver."""

from collections import defaultdict

from college_optimizer.core.shared.errors import need, whole
from college_optimizer.core.shared.sections import (
    PROJECT_TEAMS_PER_TEACHER,
    activity_type,
    largest_room,
    minimum_enrollment,
    section_pool,
)
from college_optimizer.core.shared.weekdays import sunday_input
from college_optimizer.models.constants import GRADUATION_PROJECT, NO_MEETING_DAYS, SCHEDULED
from college_optimizer.models.records import Context, Data, Record

OBJECTIVE_KEYS = {
    'group_idle_minutes',
    'late_meeting_minutes',
    'source_shift_minutes',
    'parallel_same_start',
}
# Optional: idle minutes multiplied by the number of students who wait (total student waiting).
OPTIONAL_OBJECTIVE_KEYS = {'student_idle_minutes'}


def index_records(records: list[Record], label: str) -> dict[str, Record]:
    """Look up records by ID and reject missing or duplicate identifiers."""
    need(isinstance(records, list), f'{label} must be a list.')
    indexed = {}
    for record in records:
        need(isinstance(record, dict), f'{label}: each record must be an object.')
        record_id = record.get('id')
        need(
            isinstance(record_id, str) and record_id and record_id not in indexed,
            f'{label}: missing or duplicate string id: {record_id}.',
        )
        indexed[record_id] = record
    return indexed


def _validate_rooms(rooms):
    """Check room types, capacities, and closure times."""
    for room_id, room in rooms.items():
        need(isinstance(room.get('type'), str), f'{room_id}: missing room type.')
        need(whole(room.get('capacity'), 1, 100000), f'{room_id}: invalid capacity.')
        need(
            isinstance(room.get('blackouts', []), list),
            f'{room_id}: blackouts must be a list.',
        )
        for blackout in room.get('blackouts', []):
            need(
                isinstance(blackout, dict)
                and whole(blackout.get('day'), 1, 7)
                and whole(blackout.get('start'))
                and whole(blackout.get('end'))
                and blackout['start'] < blackout['end'],
                f'{room_id}: invalid blackout.',
            )


def _merge_blackouts(rooms):
    """Merge overlapping closures so they do not clash with each other."""
    normalized_rooms = {}
    for room_id, room in rooms.items():
        daily_closures = defaultdict(list)
        for blackout in room.get('blackouts', []):
            daily_closures[blackout['day']].append((blackout['start'], blackout['end']))

        merged = []
        for day, periods in daily_closures.items():
            for start, end in sorted(periods):
                if merged and merged[-1]['day'] == day and start <= merged[-1]['end']:
                    merged[-1]['end'] = max(merged[-1]['end'], end)
                else:
                    merged.append({'day': day, 'start': start, 'end': end})
        normalized_rooms[room_id] = dict(room, blackouts=merged)

    return normalized_rooms


def _validate_patterns(patterns):
    """Check the days, durations, and possible start times for weekly meetings."""
    for pattern_id, pattern in patterns.items():
        need(isinstance(pattern, dict), f'{pattern_id}: pattern must be an object.')
        days = pattern.get('days')
        starts = pattern.get('starts')
        duration = pattern.get('duration')
        need(
            isinstance(days, list) and days and all(whole(day, 1, 7) for day in days),
            f'{pattern_id}: invalid days.',
        )
        need(len(days) == len(set(days)), f'{pattern_id}: duplicate days.')
        need(whole(duration, 1), f'{pattern_id}: invalid duration.')
        need(
            isinstance(starts, list)
            and bool(starts)
            and all(whole(start) and start + duration <= 1440 for start in starts),
            f'{pattern_id}: invalid starts.',
        )
        need(len(starts) == len(set(starts)), f'{pattern_id}: duplicate starts.')


def _active_sections(sections, patterns, compatibility):
    """Check section details and collect the sections that require a scheduled meeting."""
    active = {}
    for section_id, section in sections.items():
        need(
            isinstance(section.get('course_code'), str) and isinstance(section.get('name_ar'), str),
            f'{section_id}: missing course identity.',
        )
        need(
            section.get('status') in (SCHEDULED, NO_MEETING_DAYS),
            f'{section_id}: unknown status.',
        )
        need(whole(section.get('section_number', 1), 1, 100000), f'{section_id}: invalid section_number.')
        if section['status'] == SCHEDULED:
            need('section_number' in section, f'{section_id}: missing section_number.')
        if section['status'] == NO_MEETING_DAYS:
            if activity_type(section) == GRADUATION_PROJECT and section.get('students') is not None:
                need(
                    whole(section['students'], 1, 5),
                    f'{section_id}: a graduation project team must have one to five students.',
                )
            continue

        pattern_id = section.get('pattern_id')
        requirement = section.get('room_requirement')
        need(
            isinstance(pattern_id, str) and pattern_id in patterns,
            f'{section_id}: unknown pattern.',
        )
        need(
            isinstance(requirement, str) and requirement in compatibility,
            f'{section_id}: unknown room requirement.',
        )
        need(
            section.get('delivery') in ('online', 'in_person'),
            f'{section_id}: invalid delivery.',
        )
        need(
            whole(section.get('students'), 1, 100000),
            f'{section_id}: invalid students.',
        )
        need(
            whole(section.get('source_start'), 0, 1439),
            f'{section_id}: invalid source time.',
        )
        active[section_id] = section

    need(bool(active), 'No sections with meeting days.')
    return active


def _resolve_events(sections, active, shared_classes):
    """Map sections taught together to the same scheduling event."""
    section_events = {section_id: section_id for section_id in active}
    used_sections = set()

    for event_id, shared_class in shared_classes.items():
        section_ids = shared_class.get('section_ids')
        need(
            event_id not in sections,
            f'{event_id}: shared event ID collides with a source section ID.',
        )
        need(
            isinstance(section_ids, list)
            and len(section_ids) >= 2
            and all(isinstance(section_id, str) and section_id in active for section_id in section_ids),
            f'{event_id}: invalid shared-class members.',
        )
        need(
            len(section_ids) == len(set(section_ids)) and not used_sections.intersection(section_ids),
            f'{event_id}: duplicate shared members.',
        )
        need(
            whole(shared_class.get('students'), 1, 100000),
            f'{event_id}: explicit total enrollment required.',
        )
        counts = [active[sid]['students'] for sid in section_ids]
        need(
            max(counts) <= shared_class['students'] <= sum(counts),
            f'{event_id}: shared enrollment must be between the largest member and the sum of its members.',
        )
        for field in ('pattern_id', 'delivery', 'room_requirement'):
            need(
                len({active[section_id][field] for section_id in section_ids}) == 1,
                f'{event_id}: inconsistent {field}.',
            )
        for section_id in section_ids:
            section_events[section_id] = event_id
        used_sections.update(section_ids)

    event_members = defaultdict(list)
    for section_id, event_id in section_events.items():
        event_members[event_id].append(section_id)

    events = {}
    for event_id, section_ids in event_members.items():
        first_section = active[section_ids[0]]
        enrollment = (
            shared_classes[event_id]['students'] if event_id in shared_classes else first_section['students']
        )
        events[event_id] = dict(first_section, id=event_id, source_ids=section_ids, students=enrollment)

    return events, section_events


def _resolve_groups(groups, active, events, section_events):
    """Match student groups to their teaching events and check their enrollments."""
    enrollment_totals = defaultdict(int)
    resolved = {}
    for group_id, group in groups.items():
        section_ids = group.get('section_ids')
        need(
            isinstance(section_ids, list)
            and section_ids
            and all(isinstance(section_id, str) and section_id in active for section_id in section_ids),
            f'{group_id}: unknown or unscheduled section in group.',
        )
        need(
            len(section_ids) == len(set(section_ids)),
            f'{group_id}: repeated section.',
        )
        need(whole(group.get('students'), 1, 100000), f'{group_id}: invalid students.')
        need(type(group.get('splittable', False)) is bool, f'{group_id}: splittable must be Boolean.')
        event_ids = sorted({section_events[section_id] for section_id in section_ids})
        resolved[group_id] = dict(group, event_ids=event_ids)
        for event_id in event_ids:
            enrollment_totals[event_id] += group['students']

    need(
        all(enrollment_totals[event_id] <= events[event_id]['students'] for event_id in enrollment_totals),
        'Student groups are disjoint: their enrollment totals cannot exceed section/event enrollment.',
    )
    return resolved


def _validate_objective(data):
    """Check that the timetable preference weights are valid."""
    weights = data.get('objective_weights')
    need(
        isinstance(weights, dict)
        and OBJECTIVE_KEYS <= set(weights) <= OBJECTIVE_KEYS | OPTIONAL_OBJECTIVE_KEYS,
        'Unsupported objective keys.',
    )
    need(
        all(whole(weight, 0, 1000000) for weight in weights.values()),
        'Objective weights must be nonnegative integers.',
    )
    need(
        whole(data.get('late_after')),
        'late_after must be minutes after midnight.',
    )


def _eligible_rooms(events, rooms, compatibility, sections=None, patterns=None, fill=0):
    """List the rooms that meet each event's type, capacity and minimum-fill requirements.

    With a minimum fill, a room is too large for a section holding fewer than that share
    of its seats (unless the section holds its course's whole demand).
    """
    demand = defaultdict(int)
    if fill:
        for section in sections.values():
            demand[section_pool(section, patterns)] += section['students']

    def fits(event, room):
        if not fill:
            return True
        return all(
            sections[sid]['students']
            >= minimum_enrollment(
                room['capacity'],
                demand[section_pool(sections[sid], patterns)],
                fill,
                largest_room(rooms.values(), compatibility, event['room_requirement']),
            )
            for sid in event['source_ids']
        )

    return {
        event_id: [
            room_id
            for room_id, room in rooms.items()
            if room['type'] in compatibility[event['room_requirement']]
            and room['capacity'] >= event['students']
            and fits(event, room)
        ]
        for event_id, event in events.items()
        if event['delivery'] != 'online'
    }


def prepare(data: Data) -> Context:
    """Validate configuration and prepare events, groups, and eligible rooms."""
    need(
        isinstance(data, dict) and data.get('schema_version') == '2.0',
        'Expected schema_version 2.0.',
    )
    data = sunday_input(data)
    need(type(data.get('teachers_enabled')) is bool, 'teachers_enabled must be Boolean.')
    need(
        type(data.get('teacher_extra_after_base', True)) is bool, 'teacher_extra_after_base must be Boolean.'
    )
    need(
        type(data.get('sections_may_have_no_teacher', False)) is bool,
        'sections_may_have_no_teacher must be Boolean.',
    )
    need(
        type(data.get('teacher_extra_shared_evenly', True)) is bool,
        'teacher_extra_shared_evenly must be Boolean.',
    )
    teachers = index_records(data.get('teachers', []), 'teachers')
    for tid, teacher in teachers.items():
        for field in ('max_weekly_minutes', 'base_weekly_minutes', 'max_extra_minutes'):
            value = teacher.get(field)
            need(value is None or whole(value, 0, 7 * 1440), f'{tid}: invalid teaching load ({field}).')
    # Availability uses the same interval validation/normalization as rooms.
    if teachers:
        _validate_rooms({tid: dict(t, type='teacher', capacity=1) for tid, t in teachers.items()})
    teachers = _merge_blackouts(teachers)
    rooms = index_records(data.get('rooms'), 'rooms')
    sections = index_records(data.get('sections'), 'sections')
    groups = index_records(data.get('groups'), 'groups')
    shared_classes = index_records(data.get('shared_classes'), 'shared_classes')
    patterns = data.get('patterns')
    compatibility = data.get('compatibility')
    need(
        isinstance(patterns, dict) and patterns,
        'patterns must be a nonempty object.',
    )
    need(isinstance(compatibility, dict), 'compatibility must be an object.')

    _validate_rooms(rooms)
    rooms = _merge_blackouts(rooms)
    for requirement, room_types in compatibility.items():
        need(
            isinstance(room_types, list) and all(isinstance(room_type, str) for room_type in room_types),
            f'{requirement}: invalid room type list.',
        )
    _validate_patterns(patterns)
    active = _active_sections(sections, patterns, compatibility)
    if data['teachers_enabled']:
        for sid, section in active.items():
            ids = section.get('teacher_ids')
            need(
                isinstance(ids, list)
                and ids
                and all(isinstance(t, str) and t in teachers for t in ids)
                and len(set(ids)) == len(ids),
                f'{sid}: explicit qualified teacher_ids required.',
            )
    _check_supervision(data, teachers)
    options = data.get('section_pattern_options', {})
    need(isinstance(options, dict), 'section_pattern_options must be an object.')
    for sid, ids in options.items():
        need(
            sid in active
            and isinstance(ids, list)
            and ids
            and all(isinstance(pid, str) and pid in patterns for pid in ids),
            f'{sid}: unknown or invalid pattern option.',
        )
        source = patterns[active[sid]['pattern_id']]
        minutes = len(source['days']) * source['duration']
        need(
            all(len(patterns[pid]['days']) * patterns[pid]['duration'] == minutes for pid in ids),
            f'{sid}: pattern option changes weekly teaching hours.',
        )
    events, section_events = _resolve_events(sections, active, shared_classes)
    if data['teachers_enabled']:
        for eid, event in events.items():
            qualified = set.intersection(*(set(active[sid]['teacher_ids']) for sid in event['source_ids']))
            need(bool(qualified), f'{eid}: shared members have no common qualified teacher.')
            event['teacher_ids'] = sorted(qualified)
    resolved_groups = _resolve_groups(groups, active, events, section_events)
    _validate_objective(data)
    fill = data.get('minimum_section_fill', 0)
    need(
        type(fill) in (int, float) and 0 <= fill < 1,
        'minimum_section_fill must be a fraction from 0 up to (not including) 1.',
    )

    return {
        'data': data,
        'rooms': rooms,
        'teachers': teachers,
        'sections': sections,
        'patterns': patterns,
        'events': events,
        'groups': resolved_groups,
        'section_event': section_events,
        'eligible': _eligible_rooms(
            events, rooms, compatibility, active, patterns, data.get('minimum_section_fill', 0)
        ),
    }


def _check_supervision(data, teachers):
    """Supervisor rows chosen after solving: known teachers, one row per activity, three teams at most."""
    supervision = data.get('supervision', [])
    need(isinstance(supervision, list), 'supervision must be a list.')
    ids = set()
    for row in supervision:
        need(
            isinstance(row, dict)
            and set(row) == {'section_id', 'teacher_id', 'weekly_minutes'}
            and data['teachers_enabled']
            and row['teacher_id'] in teachers
            and whole(row['weekly_minutes'], 1, 10080)
            and isinstance(row['section_id'], str)
            and row['section_id'] not in ids,
            'Invalid supervision assignment.',
        )
        ids.add(row['section_id'])
    projects = {s['id'] for s in data['sections'] if activity_type(s) == GRADUATION_PROJECT}
    teams = defaultdict(int)
    for row in supervision:
        teams[row['teacher_id']] += row['section_id'] in projects
    for tid, count in sorted(teams.items()):
        need(
            count <= PROJECT_TEAMS_PER_TEACHER,
            f'{tid}: supervises {count} graduation project teams; the limit is {PROJECT_TEAMS_PER_TEACHER}.',
        )
