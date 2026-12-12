"""Check a finished timetable for conflicts and measure its preferences."""

from collections import Counter, defaultdict
from itertools import combinations

from massar.core.errors import need
from massar.core.operations import inspect_operations, transit
from massar.core.scheduling.constraints import parallel_pairs
from massar.core.scheduling.staffing import NO_TEACHER_WEIGHT, check_teacher_days, check_teachers
from massar.core.sections import (
    largest_room,
    minimum_enrollment,
    planned_data,
    section_pool,
    with_result_supervision,
)
from massar.core.validation import prepare
from massar.core.weekdays import saved_pair
from massar.models.records import Context, Data, Record, Result


def _pool_demand(ctx):
    """Total students per interchangeable course pool, for the minimum-fill rule."""
    totals = defaultdict(int)
    for sid in ctx['section_event']:
        section = ctx['sections'][sid]
        totals[section_pool(section, ctx['patterns'])] += section['students']
    return totals


def _check_assignments(ctx, assignments, errors, metrics):
    """Check assigned times and rooms, and collect meetings for the conflict checks."""
    scheduled = {}
    room_meetings = defaultdict(list)
    fill = ctx['data'].get('minimum_section_fill', 0)
    demand = _pool_demand(ctx) if fill else {}

    for assignment in assignments:
        event_id = assignment.get('event_id')
        if event_id not in ctx['events'] or event_id in scheduled:
            errors.append(f'Unknown or repeated event: {event_id}')
            continue

        scheduled[event_id] = assignment
        event = ctx['events'][event_id]
        pattern = ctx['patterns'][event['pattern_id']]
        start = assignment.get('start')
        room_id = assignment.get('room_id')
        if type(start) is not int or start not in pattern['starts']:
            errors.append(f'{event_id}: invalid start time.')
            continue

        if event['delivery'] == 'online':
            if room_id is not None:
                errors.append(f'{event_id}: online event has a physical room.')
        elif room_id not in ctx['rooms']:
            errors.append(f'{event_id}: unknown room.')
        else:
            room = ctx['rooms'][room_id]
            if room['capacity'] < event['students']:
                errors.append(f'{event_id}: capacity exceeded.')
            allowed_types = ctx['data']['compatibility'][event['room_requirement']]
            if room['type'] not in allowed_types:
                errors.append(f'{event_id}: incompatible room.')
            if fill:
                for sid in event['source_ids']:
                    section = ctx['sections'][sid]
                    smallest = minimum_enrollment(
                        room['capacity'],
                        demand[section_pool(section, ctx['patterns'])],
                        fill,
                        largest_room(ctx['rooms'].values(), ctx['data']['compatibility'], event['room_requirement']),
                    )
                    if section['students'] < smallest:
                        errors.append(
                            f'{event_id}: under-filled section ({section["students"]} students; '
                            f'at least {smallest} required in {room_id}).'
                        )

        expected_meetings = [
            {'day': day, 'start': start, 'end': start + pattern['duration']} for day in pattern['days']
        ]
        if assignment.get('meetings') != expected_meetings:
            errors.append(f'{event_id}: recurring meetings were changed.')

        for meeting in expected_meetings:
            if room_id is not None:
                room_meetings[room_id, meeting['day']].append((meeting['start'], meeting['end'], event_id))

        late_minutes = max(0, start + pattern['duration'] - ctx['data']['late_after'])
        metrics['late_meeting_minutes'] += len(pattern['days']) * late_minutes

    if set(scheduled) != set(ctx['events']):
        errors.append('Not every event was scheduled exactly once.')

    return scheduled, room_meetings


def _check_room_clashes(ctx, room_meetings, errors):
    """Find meetings that overlap in a room or fall during a room closure."""
    for room_id, room in ctx['rooms'].items():
        for blackout in room.get('blackouts', []):
            room_meetings[room_id, blackout['day']].append((blackout['start'], blackout['end'], 'BLACKOUT'))

    for (room_id, day), meetings in room_meetings.items():
        for first, second in combinations(meetings, 2):
            if _overlap(first, second):
                errors.append(f'Room clash {room_id}, day {day}: {first[2]}, {second[2]}.')


def _overlap(first, second):
    """Return whether two time intervals share any time, allowing back-to-back meetings."""
    return max(first[0], second[0]) < min(first[1], second[1])


def _check_group_clashes(ctx, scheduled, errors, metrics):
    """Find overlapping classes and gaps in each student group's day."""
    group_report = []
    for group_id, group in ctx['groups'].items():
        daily_meetings = defaultdict(list)
        for event_id in group['event_ids']:
            if event_id not in scheduled:
                continue
            start = scheduled[event_id].get('start')
            if type(start) is not int:
                continue

            event = ctx['events'][event_id]
            pattern = ctx['patterns'][event['pattern_id']]
            for day in pattern['days']:
                daily_meetings[day].append((start, start + pattern['duration'], event_id))

        for day, meetings in daily_meetings.items():
            for first, second in combinations(meetings, 2):
                earlier, later = sorted((first, second))
                buffer = transit(ctx['data'], ctx['events'][earlier[2]], ctx['events'][later[2]])
                if buffer and 0 <= later[0] - earlier[1] < buffer:
                    errors.append(
                        f'{group_id}: insufficient travel time between {earlier[2]} and {later[2]}.'
                    )
                if _overlap(first, second):
                    errors.append(f'Student clash {group_id}, day {day}: {first[2]}, {second[2]}.')

            first_start = min(start for start, _, _ in meetings)
            last_end = max(end for _, end, _ in meetings)
            teaching_minutes = sum(end - start for start, end, _ in meetings)
            gap = last_end - first_start - teaching_minutes
            metrics['group_idle_minutes'] += gap
            metrics['student_idle_minutes'] += gap * group['students']
            group_report.append(
                {
                    'group_id': group_id,
                    'day': day,
                    'students': group['students'],
                    'idle_minutes': gap,
                }
            )

    return group_report


def _measure_preferences(ctx, scheduled, metrics):
    """Measure how well the timetable meets the configured scheduling preferences."""
    for section_id, event_id in ctx['section_event'].items():
        if event_id in scheduled and type(scheduled[event_id].get('start')) is int:
            original_start = ctx['sections'][section_id]['source_start']
            metrics['source_shift_minutes'] += abs(scheduled[event_id]['start'] - original_start)

    for first_id, second_id in parallel_pairs(ctx):
        if first_id in scheduled and second_id in scheduled:
            metrics['parallel_same_start'] += int(
                scheduled[first_id]['start'] == scheduled[second_id]['start']
            )


def inspect_solution(ctx: Context, assignments: list[Record]) -> dict:
    """Check assignments independently of the solver and calculate their score."""
    errors = []
    metrics = defaultdict(int)
    scheduled, room_meetings = _check_assignments(ctx, assignments, errors, metrics)
    for shared in ctx['data']['shared_classes']:
        counts = [ctx['sections'][sid]['students'] for sid in shared['section_ids']]
        if not max(counts) <= shared['students'] <= sum(counts):
            errors.append(f'{shared["id"]}: inconsistent shared-class headcount.')
    _check_room_clashes(ctx, room_meetings, errors)
    inspect_operations(ctx, scheduled, errors)
    load_cost, no_teacher = check_teachers(ctx, scheduled, errors)
    group_report = _check_group_clashes(ctx, scheduled, errors, metrics)
    _measure_preferences(ctx, scheduled, metrics)

    weights = ctx['data']['objective_weights']
    metrics['teacher_preference_score'] = check_teacher_days(ctx, scheduled, errors)
    metrics['teacher_load_score'] = load_cost
    if no_teacher:
        metrics['sections_without_teacher'] = no_teacher
    score = (
        metrics['teacher_preference_score']
        + load_cost
        + NO_TEACHER_WEIGHT * no_teacher
        + sum(weight * metrics[name] for name, weight in weights.items())
    )
    return {
        'valid': not errors,
        'hard_rule_violations': len(errors),
        'errors': errors,
        'metrics': dict(metrics),
        'weighted_score': score,
        'group_day_gaps': group_report,
    }


def check_enrollments(original: Context, planned: Context, missed=()) -> None:
    """Check enrollment conservation and group course membership independently.

    ``missed`` lists the registrations a group left out (``students_may_miss_courses``):
    those students are not seated in that course, and nobody else may go missing.
    """
    lost, skipped = defaultdict(int), defaultdict(set)
    for row in missed:
        pool = tuple(row['pool'])
        lost[pool] += row['students']
        skipped[row['group_id']].add(pool)

    def totals(ctx):
        """Count students across sections with the same teaching requirements."""
        result = defaultdict(int)
        for sid in ctx['section_event']:
            section = ctx['sections'][sid]
            result[section_pool(section, ctx['patterns'])] += section['students']
        return result

    expected = totals(original)
    for pool, students in lost.items():
        expected[pool] -= students
    expected = {pool: n for pool, n in expected.items() if n}
    need(expected == totals(planned), 'Section planning changed course enrollment totals.')
    members = defaultdict(list)
    for gid, group in planned['groups'].items():
        source = gid if gid in original['groups'] else group.get('source_group_id')
        need(source in original['groups'], 'Section planning invented a student group.')
        members[source].append(group)
    need(original['groups'].keys() == members.keys(), 'Section planning lost student groups.')
    for gid, group in original['groups'].items():
        need(
            sum(g['students'] for g in members[gid]) == group['students'],
            f'{gid}: section planning changed student population.',
        )
        need(group.get('splittable') or len(members[gid]) == 1, f'{gid}: intact group was split.')
        before = {
            section_pool(original['sections'][sid], original['patterns']) for sid in group['section_ids']
        }
        for new in members[gid]:
            after = [
                section_pool(planned['sections'][sid], planned['patterns']) for sid in new['section_ids']
            ]
            left_out = skipped.get(new['id'], set())
            need(
                len(after) == len(set(after))
                and set(after) | left_out == before
                and not set(after) & left_out,
                f'{gid}: section planning changed group enrollment.',
            )
    for row in missed:
        group = planned['groups'].get(row['group_id'])
        need(
            group is not None and group['students'] == row['students'],
            f'{row["group_id"]}: missed course does not match its student group.',
        )


# Share of the time budget spent choosing sections when preferences are optimized afterwards.


def check_saved_timetable(data: Data, result: Result) -> dict:
    """Reconcile a serialized result with its input before publication or replay."""
    data, result = saved_pair(data, result)
    data = with_result_supervision(data, result)
    original = prepare(data)
    effective = prepare(planned_data(data, result))
    missed = result.get('missed_courses', [])
    if 'planned_sections' in result:
        check_enrollments(original, effective, missed)
    validation = inspect_solution(effective, result['assignments'])
    need(validation['valid'], 'Archived assignment failed validation: ' + ', '.join(validation['errors']))
    # Recount directly from the serialized source and allocated records. This also
    # catches a corrupt result whose checker context was built from altered sections.
    source = [s for s in data['sections'] if s['status'] == 'scheduled']
    assigned = [s for s in effective['sections'].values() if s['status'] == 'scheduled']

    def enrollments(sections):
        counts = Counter()
        for s in sections:
            counts[s['course_code']] += s['students']
        return counts

    expected = enrollments(source)
    for row in missed:
        expected[row['course_code']] -= row['students']
    # Counters compare missing entries as zero; a negative count never matches.
    need(expected == enrollments(assigned), 'Published course enrollments differ from input.')
    for event in data.get('shared_classes', []):
        members = [s['students'] for s in source if s['id'] in event['section_ids']]
        need(
            max(members) <= event['students'] <= sum(members),
            f'{event["id"]}: invalid shared enrollment in source.',
        )
    return validation
