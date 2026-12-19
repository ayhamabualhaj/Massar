"""Optional instructor assignment, availability, and weekly teaching limits.

Department load rules, for teachers with a base load (نصاب):

* nobody teaches more than base + their extra-hours limit (six hours by default);
* extra hours come last: while any teacher is below their base load, nobody gets
  extra hours (switched off by ``teacher_extra_after_base = False``, from
  massar_data/input/rules.json; extra is then shared among teachers at base);
* extra hours are shared evenly: when anyone has extra hours, every teacher's extra
  is within ``teacher_extra_spread_minutes`` (one three-hour section) of the largest
  (switched off by ``teacher_extra_shared_evenly = False``).

A teacher who is qualified for fewer hours than their base load cannot reach it;
they are exempt from the last two rules and get no extra hours.
"""

from collections import defaultdict

DEFAULT_EXTRA_SPREAD_MINUTES = 180
# With extra hours allowed before every base load is full, the department rules
# become preferences: each extra minute, and the largest teacher's extra, cost this
# much in the timetable score (a minute of group idle time costs 100).
EXTRA_MINUTE_WEIGHT = 300
LARGEST_EXTRA_WEIGHT = 300
# With ``sections_may_have_no_teacher``, a section may be left without a teacher.
# Each one costs more than any realistic sum of the other preferences, so it
# happens only when no teacher assignment exists.
NO_TEACHER_WEIGHT = 10**9


def no_teacher_allowed(ctx):
    return ctx['data'].get('sections_may_have_no_teacher', False)


def _weekly_minutes(ctx, section):
    pattern = ctx['patterns'][section['pattern_id']]
    return len(pattern['days']) * pattern['duration']


def load_rules(ctx, sections):
    """Teachers under the base-load rules, the exempt ones, and the allowed extra spread."""
    reachable = defaultdict(int)
    for section in sections.values():
        for tid in section.get('teacher_ids') or ():
            reachable[tid] += _weekly_minutes(ctx, section)
    for row in ctx['data'].get('supervision', []):
        reachable[row['teacher_id']] += row['weekly_minutes']
    ruled = {tid: t for tid, t in ctx['teachers'].items() if t.get('base_weekly_minutes') is not None}
    exempt = {tid for tid, t in ruled.items() if reachable[tid] < t['base_weekly_minutes']}
    spread = ctx['data'].get('teacher_extra_spread_minutes', DEFAULT_EXTRA_SPREAD_MINUTES)
    return ruled, exempt, spread


def base_first(ctx):
    """Whether extra hours wait until every teacher who can reach their base load has."""
    return ctx['data'].get('teacher_extra_after_base', True)


def shared_evenly(ctx):
    """Whether extra hours must be within the spread of the largest extra."""
    return ctx['data'].get('teacher_extra_shared_evenly', True)


def load_score(ctx, workload):
    """Preference cost of extra hours when they may come before every base load is full."""
    ruled = {tid: t for tid, t in ctx['teachers'].items() if t.get('base_weekly_minutes') is not None}
    if base_first(ctx) or not ruled:
        return 0
    extra = [max(0, workload.get(tid, 0) - t['base_weekly_minutes']) for tid, t in ruled.items()]
    return EXTRA_MINUTE_WEIGHT * sum(extra) + LARGEST_EXTRA_WEIGHT * max(extra)


def _add_load_rules(model, ctx, sections, workload, opened):
    ruled, _, spread = load_rules(ctx, sections)
    if not ruled:
        return
    extras = {}
    reachable_base = {}
    for tid, teacher in ruled.items():
        base = teacher['base_weekly_minutes']
        limit = teacher.get('max_extra_minutes') or 0
        eligible = sum(
            _weekly_minutes(ctx, section) * (opened[sid] if opened is not None else 1)
            for sid, section in sections.items()
            if tid in (section.get('teacher_ids') or ())
        )
        eligible += sum(
            r['weekly_minutes'] for r in ctx['data'].get('supervision', []) if r['teacher_id'] == tid
        )
        reachable = model.new_bool_var(f'reachable@{tid}')
        model.add(eligible >= base).only_enforce_if(reachable)
        model.add(eligible < base).only_enforce_if(reachable.Not())
        reachable_base[tid] = reachable
        extras[tid] = model.new_int_var(0, limit, f'extra@{tid}')
        model.add_max_equality(extras[tid], [0, sum(workload[tid]) - base])
    largest = model.new_int_var(
        0, max(t.get('max_extra_minutes') or 0 for t in ruled.values()), 'largest_extra'
    )
    model.add_max_equality(largest, list(extras.values()))
    if not base_first(ctx):
        model.load_cost = EXTRA_MINUTE_WEIGHT * sum(extras.values()) + LARGEST_EXTRA_WEIGHT * largest
    overtime = model.new_bool_var('overtime')
    model.add(largest >= 1).only_enforce_if(overtime)
    model.add(largest == 0).only_enforce_if(overtime.Not())
    strict = base_first(ctx)
    for tid, teacher in ruled.items():
        if strict:
            model.add(sum(workload[tid]) >= teacher['base_weekly_minutes']).only_enforce_if(
                [overtime, reachable_base[tid]]
            )
            model.add(extras[tid] >= largest - spread).only_enforce_if(reachable_base[tid])
        elif shared_evenly(ctx):
            # Extra hours are allowed while others are below base; they are shared
            # evenly among the teachers who have reached their base load.
            at_base = model.new_bool_var(f'at_base@{tid}')
            model.add(sum(workload[tid]) >= teacher['base_weekly_minutes']).only_enforce_if(at_base)
            model.add(sum(workload[tid]) < teacher['base_weekly_minutes']).only_enforce_if(at_base.Not())
            model.add(extras[tid] >= largest - spread).only_enforce_if([reachable_base[tid], at_base])


def add_teacher_constraints(model, ctx, starts, sections=None, opened=None):
    """Enforce instructor availability, qualifications, and teaching limits when assigning classes."""
    choices = {}
    model.no_teacher = []
    if not ctx['data']['teachers_enabled']:
        return choices
    daily = defaultdict(list)
    workload = defaultdict(list)
    for sid, section in (sections if sections is not None else ctx['events']).items():
        pattern = ctx['patterns'][section['pattern_id']]
        choices[sid] = {}
        if not section.get('teacher_ids'):
            continue  # Teachers are not modeled for this section.
        for tid in section['teacher_ids']:
            selected = model.new_bool_var(f'teacher@{sid}@{tid}')
            choices[sid][tid] = selected
            workload[tid].append(len(pattern['days']) * pattern['duration'] * selected)
            for day in pattern['days']:
                daily[tid, day].append(
                    model.new_optional_fixed_size_interval_var(
                        starts[sid], pattern['duration'], selected, f'teacher@{sid}@{tid}@{day}'
                    )
                )
        needed = opened[sid] if opened is not None else 1
        if no_teacher_allowed(ctx):
            nobody = model.new_bool_var(f'no_teacher@{sid}')
            model.no_teacher.append(nobody)
            model.add(sum(choices[sid].values()) + nobody == needed)
        else:
            model.add(sum(choices[sid].values()) == needed)
    for row in ctx['data'].get('supervision', []):
        workload[row['teacher_id']].append(row['weekly_minutes'])
    for tid, teacher in ctx['teachers'].items():
        for i, closure in enumerate(teacher['blackouts']):
            daily[tid, closure['day']].append(
                model.new_fixed_size_interval_var(
                    closure['start'], closure['end'] - closure['start'], f'teacher_closed@{tid}@{i}'
                )
            )
        if teacher.get('max_weekly_minutes') is not None:
            model.add(sum(workload[tid]) <= teacher['max_weekly_minutes'])
    _add_load_rules(model, ctx, sections if sections is not None else ctx['events'], workload, opened)
    for intervals in daily.values():
        model.add_no_overlap(intervals)
    return choices


def check_teachers(ctx, scheduled, errors):
    """Independent validation; do not trust the solver's teacher choices.

    Returns the load preference cost (see :func:`load_score`) and the number of
    sections left without a teacher (allowed only with ``sections_may_have_no_teacher``).
    """
    if not ctx['data']['teachers_enabled']:
        return 0, 0
    no_teacher = 0
    daily = defaultdict(list)
    workload = defaultdict(int)
    for eid, assignment in scheduled.items():
        event = ctx['events'][eid]
        tid = assignment.get('teacher_id')
        if not event['teacher_ids']:
            if tid is not None:
                errors.append(f'{eid}: teacher assigned to a section with no qualified teachers.')
            continue
        if tid is None and no_teacher_allowed(ctx):
            no_teacher += 1
            continue
        if tid not in event['teacher_ids']:
            errors.append(f'{eid}: unknown or unqualified teacher.')
            continue
        start = assignment.get('start')
        if type(start) is not int:
            continue
        pattern = ctx['patterns'][event['pattern_id']]
        workload[tid] += len(pattern['days']) * pattern['duration']
        for day in pattern['days']:
            daily[tid, day].append((start, start + pattern['duration'], eid))
    for row in ctx['data'].get('supervision', []):
        workload[row['teacher_id']] += row['weekly_minutes']
    for tid, teacher in ctx['teachers'].items():
        maximum = teacher.get('max_weekly_minutes')
        if maximum is not None and workload[tid] > maximum:
            errors.append(f'{tid}: weekly teaching limit exceeded.')
    ruled, exempt, spread = load_rules(ctx, ctx['events'])
    extra = {tid: max(0, workload[tid] - t['base_weekly_minutes']) for tid, t in ruled.items()}
    counted = [tid for tid in ruled if tid not in exempt]
    for tid, minutes in extra.items():
        if minutes > (ruled[tid].get('max_extra_minutes') or 0) or (tid in exempt and minutes):
            errors.append(f'{tid}: excess teaching load exceeds the permitted overtime.')
    if any(extra.values()):
        if base_first(ctx):
            for tid in counted:
                if workload[tid] < ruled[tid]['base_weekly_minutes']:
                    errors.append(f'{tid}: below base teaching load while others teach extra hours.')
        else:
            counted = [tid for tid in counted if workload[tid] >= ruled[tid]['base_weekly_minutes']]
        largest = max(extra.values())
        for tid in counted if shared_evenly(ctx) else ():
            if extra[tid] < largest - spread:
                errors.append(
                    f'{tid}: extra hours not shared evenly ({extra[tid] // 60} h; largest {largest // 60} h).'
                )
    for tid, teacher in ctx['teachers'].items():
        for closure in teacher['blackouts']:
            daily[tid, closure['day']].append((closure['start'], closure['end'], 'BLACKOUT'))
    for (tid, day), meetings in daily.items():
        for i, first in enumerate(meetings):
            for second in meetings[i + 1 :]:
                if max(first[0], second[0]) < min(first[1], second[1]):
                    errors.append(f'Teacher clash {tid}, day {day}: {first[2]}, {second[2]}.')
    return load_score(ctx, workload), no_teacher
