"""Department commitments, teaching limits and student travel rules."""

import copy
from collections import defaultdict
from itertools import combinations

from massar.core.errors import need, whole
from massar.core.sections import PROJECT_TEAMS_PER_TEACHER, activity_type, section_pool
from massar.models.records import Data

CONTROL_FIELDS = {
    'commitments',
    'course_rules',
    'travel_minutes',
    'teacher_policies',
    'supervision',
    'verification',
    'timetable_columns',
    'approved_unrestricted_courses',
}


def validate_operations(data, rooms, patterns, teachers):
    rules = data.get('course_rules', {})
    need(isinstance(rules, dict), 'course_rules must be an object.')
    for code, rule in rules.items():
        need(
            isinstance(rule, dict) and set(rule) <= {'section_cap', 'building', 'external_fixed'},
            f'{code}: unknown course rule.',
        )
        if 'section_cap' in rule:
            need(whole(rule['section_cap'], 1, 100000), f'{code}: invalid section_cap.')
        if 'building' in rule:
            need(isinstance(rule['building'], str) and rule['building'], f'{code}: invalid building.')
        if 'external_fixed' in rule:
            need(type(rule['external_fixed']) is bool, f'{code}: invalid external_fixed.')
    routes = data.get('travel_minutes', {})
    need(isinstance(routes, dict), 'travel_minutes must map buildings to destinations.')
    for source, targets in routes.items():
        need(
            isinstance(targets, dict) and all(whole(v) for v in targets.values()),
            f'{source}: invalid travel_minutes.',
        )
    # A misspelled building would silently give a zero-minute buffer.
    known = (
        {'it_college', 'outside_it'}
        | {r['building'] for r in rules.values() if 'building' in r}
        | {room['building'] for room in rooms.values() if isinstance(room, dict) and room.get('building')}
    )
    for name in sorted({*routes, *(t for targets in routes.values() for t in targets)} - known):
        need(False, f'travel_minutes: unknown building {name!r}; use one of {sorted(known)}.')
    policies = data.get('teacher_policies', {})
    need(isinstance(policies, dict), 'teacher_policies must be an object.')
    for tid, fields in policies.items():
        need(
            data['teachers_enabled'] and tid in teachers and isinstance(fields, dict),
            f'{tid}: unknown teacher or invalid teacher policy.',
        )
        need(
            set(fields)
            <= {
                'idle_weight',
                'preference_weight',
                'preferred_start',
                'preferred_end',
                'max_daily_minutes',
                'max_daily_span',
            }
            and all(whole(v) for v in fields.values()),
            f'{tid}: invalid teacher policy.',
        )
        need(
            fields.get('preferred_start', 0) <= fields.get('preferred_end', 1440),
            f'{tid}: invalid preference window.',
        )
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
    projects = {s['id'] for s in data['sections'] if activity_type(s) == 'graduation_project'}
    teams = defaultdict(int)
    for row in supervision:
        teams[row['teacher_id']] += row['section_id'] in projects
    for tid, count in sorted(teams.items()):
        need(
            count <= PROJECT_TEAMS_PER_TEACHER,
            f'{tid}: supervises {count} graduation project teams; the limit is {PROJECT_TEAMS_PER_TEACHER}.',
        )
    unrestricted = data.get('approved_unrestricted_courses', [])
    need(
        isinstance(unrestricted, list) and all(isinstance(code, str) for code in unrestricted),
        'approved_unrestricted_courses must contain course codes.',
    )
    verify = data.get('verification', {})
    need(
        isinstance(verify, dict) and all(type(v) is bool for v in verify.values()),
        'verification must map named checks to Boolean values.',
    )
    locks = data.get('commitments', [])
    need(isinstance(locks, list), 'commitments must be a list.')
    ids = set()
    numbers = set()
    for lock in locks:
        need(
            isinstance(lock, dict)
            and set(lock)
            <= {
                'section_id',
                'course_code',
                'room_id',
                'teacher_id',
                'start',
                'pattern_id',
                'section_number',
            },
            'Invalid commitment fields.',
        )
        sid = lock.get('section_id')
        need(isinstance(sid, str) and sid and sid not in ids, f'Duplicate or empty commitment ID {sid}.')
        ids.add(sid)
        if rules.get(lock.get('course_code'), {}).get('external_fixed'):
            need({'pattern_id', 'start', 'room_id'} <= lock.keys(), f'{sid}: incomplete external commitment.')
        need(isinstance(lock.get('course_code'), str) and lock['course_code'], f'{sid}: missing course_code.')
        need(
            'section_number' not in lock or whole(lock['section_number'], 1, 100000),
            f'{sid}: invalid section_number.',
        )
        if 'section_number' in lock:
            key = lock['course_code'], lock['section_number']
            need(key not in numbers, f'{sid}: duplicate committed section number for {key[0]}.')
            numbers.add(key)
        need('room_id' not in lock or lock['room_id'] in rooms, f'{sid}: unknown room.')
        need('pattern_id' not in lock or lock['pattern_id'] in patterns, f'{sid}: unknown pattern.')
        need(
            'teacher_id' not in lock or (data['teachers_enabled'] and lock['teacher_id'] in teachers),
            f'{sid}: unknown teacher.',
        )
        need('start' not in lock or whole(lock['start'], 0, 1439), f'{sid}: invalid start.')


def section_limit(data: Data, code: str) -> int:
    return data.get('course_rules', {}).get(code, {}).get('section_cap', 100000)


def building(data, section):
    if section['delivery'] == 'online':
        return None
    return (
        data.get('course_rules', {})
        .get(section['course_code'], {})
        .get('building', section.get('teaching_location', 'it_college'))
    )


def transit(data, left, right):
    source, target = building(data, left), building(data, right)
    if not source or not target or source == target:
        return 0
    return data.get('travel_minutes', {}).get(source, {}).get(target, 0)


def add_travel(model, ctx, sections, starts, members):
    if not ctx['data'].get('travel_minutes'):
        return
    for (a, flag_a), (b, flag_b) in combinations(members, 2):
        left, right = sections[a], sections[b]
        forward = transit(ctx['data'], left, right)
        backward = transit(ctx['data'], right, left)
        if not (forward or backward):
            continue
        pa, pb = (ctx['patterns'][s['pattern_id']] for s in (left, right))
        if not set(pa['days']).intersection(pb['days']):
            continue
        order = model.new_bool_var(f'travel@{a}@{b}')
        present = [v for v in (flag_a, flag_b) if v is not None]
        model.add(starts[a] + pa['duration'] + forward <= starts[b]).only_enforce_if([*present, order])
        model.add(starts[b] + pb['duration'] + backward <= starts[a]).only_enforce_if([*present, order.Not()])


def lock_candidates(ctx, candidates, pools, options):
    """Give each commitment one mandatory candidate. Its pool retains the same demand."""
    by_id = {}
    for lock in ctx['data'].get('commitments', []):
        code = lock['course_code']
        keys = [key for key in pools if key[0] == code]
        if not keys:
            continue  # The term's settings may include a course with no demand.
        matches = [
            sid
            for key in keys
            for sid in pools[key]
            if ('pattern_id' not in lock or candidates[sid]['pattern_id'] == lock['pattern_id'])
            and ('room_id' not in lock or lock['room_id'] in options[sid])
        ]
        need(matches, f'{lock["section_id"]}: no compatible section template for commitment.')
        keys = {section_pool(candidates[sid], ctx['patterns']) for sid in matches}
        need(len(keys) == 1, f'{lock["section_id"]}: specify a pattern or room to select one teaching pool.')
        key = keys.pop()
        # Preserve an existing section's identity when applying a partial lock.
        if lock['section_id'] in matches:
            matches = [lock['section_id']]
        # An unspecified pattern follows the source template.
        source = matches[0]
        sid = lock['section_id']
        need(sid not in candidates or sid in matches, f'{sid}: conflicting commitment ID.')
        if sid not in candidates:
            number = max(s['section_number'] for s in candidates.values() if s['course_code'] == code) + 1
            candidates[sid] = dict(
                copy.deepcopy(candidates[source]), id=sid, section_number=lock.get('section_number', number)
            )
            pools[key].append(sid)
            options[sid] = list(options[source])
        if 'section_number' in lock:
            candidates[sid]['section_number'] = lock['section_number']
        by_id[sid] = lock
    return by_id


def enforce_commitments(model, ctx, sections, starts, room_choices, teacher_choices, locks, opened=None):
    for sid, section in sections.items():
        members = section.get('source_ids', [sid])
        for member in members:
            lock = locks.get(member)
            source = ctx['sections'].get(member, section)
            fixed = ctx['data'].get('course_rules', {}).get(source['course_code'], {}).get('external_fixed')
            if fixed and not lock:
                if opened is None:
                    need(False, f'{member}: missing external department commitment.')
                model.add(opened[sid] == 0)
            if not lock:
                continue
            need(source['course_code'] == lock['course_code'], f'{member}: commitment course mismatch.')
            if fixed:
                need(
                    {'pattern_id', 'start', 'room_id'} <= lock.keys(),
                    f'{member}: incomplete external placement.',
                )
            if 'pattern_id' in lock:
                need(section['pattern_id'] == lock['pattern_id'], f'{member}: commitment pattern mismatch.')
            if opened is not None:
                model.add(opened[sid] == 1)
            if 'start' in lock:
                model.add(starts[sid] == lock['start'])
            for field, choices in [('room_id', room_choices), ('teacher_id', teacher_choices)]:
                if field in lock:
                    selected = choices.get(sid, {}).get(lock[field])
                    if selected is None:
                        model.add_bool_or([])
                    else:
                        model.add(selected == 1)


def inspect_operations(ctx, scheduled, errors):
    data = ctx['data']
    for lock in data.get('commitments', []):
        if lock['course_code'] not in {s['course_code'] for s in ctx['events'].values()}:
            continue
        sid = lock['section_id']
        assignment = scheduled.get(ctx['section_event'].get(sid))
        if not assignment or any(
            assignment.get(k) != lock[k] for k in ('room_id', 'teacher_id', 'start') if k in lock
        ):
            errors.append(f'{sid}: department commitment was not met.')
        elif 'pattern_id' in lock and ctx['sections'][sid]['pattern_id'] != lock['pattern_id']:
            errors.append(f'{sid}: committed meeting pattern changed.')
    locked = {r['section_id'] for r in data.get('commitments', [])}
    for sid, eid in ctx['section_event'].items():
        section = ctx['sections'][sid]
        if ctx['events'][eid]['students'] > section_limit(data, section['course_code']):
            errors.append(f'{sid}: class size limit exceeded.')
        if (
            data.get('course_rules', {}).get(section['course_code'], {}).get('external_fixed')
            and sid not in locked
        ):
            errors.append(f'{sid}: unconfirmed external section.')


def apply_controls(data: Data, controls: dict, fixed: bool = False) -> None:
    """Attach department settings and import recurring section times into the model."""
    need(isinstance(controls, dict) and set(controls) <= CONTROL_FIELDS, 'Unknown operational settings.')
    data.update(copy.deepcopy(controls))
    by_course = defaultdict(list)
    sections = {s['id']: s for s in data['sections'] if s['status'] == 'scheduled'}
    for lock in data.get('commitments', []):
        need(isinstance(lock, dict) and 'course_code' in lock and 'section_id' in lock, 'Invalid commitment.')
        if 'days' in lock or 'duration' in lock:
            need(
                {'days', 'duration', 'start'} <= lock.keys() and 'pattern_id' not in lock,
                f'{lock["section_id"]}: specify days, duration and start together.',
            )
            pid = 'committed@' + lock['section_id']
            pattern = dict(days=lock.pop('days'), duration=lock.pop('duration'), starts=[lock['start']])
            need(
                pid not in data['patterns'] or data['patterns'][pid] == pattern, f'{pid}: pattern collision.'
            )
            data['patterns'][pid] = pattern
            lock['pattern_id'] = pid
        by_course[lock['course_code']].append(lock)
        if fixed:
            need(lock['section_id'] in sections, f'{lock["section_id"]}: unknown fixed section.')
            if 'section_number' in lock:
                sections[lock['section_id']]['section_number'] = lock['section_number']
            if 'pattern_id' in lock:
                sections[lock['section_id']]['pattern_id'] = lock['pattern_id']
    room_buildings = {room['id']: room.get('building') for room in data['rooms']}
    if any(room_buildings.values()):
        # Restrict each course with an assigned building to its room inventory.
        # All existing backends already respect room types through compatibility.
        for section in sections.values():
            name = building(data, section)
            if not name:
                continue
            original = section['room_requirement']
            base = section.get('base_room_requirement', original)
            section['base_room_requirement'] = base
            requirement = f'{base}@building={name}'
            data['compatibility'][requirement] = [
                f'{kind}@building={name}' for kind in data['compatibility'][base]
            ]
            section['room_requirement'] = requirement
        for room in data['rooms']:
            kind = room.get('base_type', room['type'])
            room['base_type'] = kind
            room['type'] = f'{kind}@building={room.get("building", room.get("location", "it_college"))}'
    if fixed:
        return
    for sid, section in sections.items():
        code = section['course_code']
        locks = by_course.get(code, [])
        pids = [r['pattern_id'] for r in locks if 'pattern_id' in r]
        if pids:
            need(all(p in data['patterns'] for p in pids), f'{code}: unknown commitment pattern.')
            options = data.setdefault('section_pattern_options', {})
            if data.get('course_rules', {}).get(code, {}).get('external_fixed'):
                section['pattern_id'] = pids[0]
                options[sid] = sorted(set(pids))
            else:
                options[sid] = sorted(set(options.get(sid, []) + pids))
