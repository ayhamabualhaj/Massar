"""Compact placement search for large, splittable student-demand scenarios.

A route represents any number of students following the same complete course
schedule. Each route chooses course meeting times; seats at that time can be
distributed between compatible rooms after search without changing attendance.
The bounded route count is a search restriction, never an infeasibility proof.
"""

import copy
import math
import time
from collections import defaultdict
from itertools import combinations, pairwise

from ortools.sat.python import cp_model

from massar.budget import remaining
from massar.errors import need
from massar.operations import section_limit, transit
from massar.records import Data, Result
from massar.sections import minimum_enrollment, planned_data, section_pool
from massar.validation import prepare

from . import fixed
from .checker import check_enrollments, inspect_solution
from .memory import solve_with_memory_limit
from .resources import room_requirements


def _commit_slots(model, data, opened):
    choices = defaultdict(list)
    used = defaultdict(list)
    codes = {s['course_code'] for s in data['sections'] if s['status'] == 'scheduled'}
    for lock in data.get('commitments', []):
        if lock['course_code'] not in codes:
            continue
        sid = lock['section_id']
        for tag, active in opened.items():
            (key, pattern, start), room = tag
            if (
                key[0] == lock['course_code']
                and lock.get('pattern_id', pattern) == pattern
                and lock.get('start', start) == start
                and lock.get('room_id', room) == room
            ):
                selected = model.new_bool_var(f'commit@{sid}@{tag}')
                choices[sid].append((tag, selected))
                used[tag].append(selected)
                model.add(selected <= active)
        model.add_exactly_one([flag for _, flag in choices[sid]])
    for tag, active in opened.items():
        if data.get('course_rules', {}).get(tag[0][0][0], {}).get('external_fixed'):
            model.add(sum(used[tag]) == active)
        elif used[tag]:
            model.add_at_most_one(used[tag])
    return choices


def _travel_conflicts(ctx, pools, options):
    """Precompute incompatible pairs of meeting options once across all routes."""
    if not ctx['data'].get('travel_minutes'):
        return {}
    conflicts = defaultdict(list)
    for left, right in combinations(sorted(options), 2):
        a, b = pools[left][0], pools[right][0]
        ab, ba = transit(ctx['data'], a, b), transit(ctx['data'], b, a)
        if not (ab or ba):
            continue
        for x in options[left]:
            for y in options[right]:
                px, py = ctx['patterns'][x[1]], ctx['patterns'][y[1]]
                if (
                    x[2] + px['duration'] + ab > y[2]
                    and y[2] + py['duration'] + ba > x[2]
                    and set(px['days']).intersection(py['days'])
                ):
                    conflicts[left, right].append((x, y))
    return conflicts


def _build(ctx, route_limit):
    """Model possible room and time assignments and the routes students can take through them."""
    data = ctx['data']
    model = cp_model.CpModel()
    pools = defaultdict(list)
    for sid in ctx['section_event']:
        section = ctx['sections'][sid]
        pools[section_pool(section, ctx['patterns'])].append(section)
    options, opened, loads, sources = {}, {}, {}, {}
    daily, supply = defaultdict(list), defaultdict(list)
    for key, sections in pools.items():
        demand = sum(s['students'] for s in sections)
        patterns = {
            pid
            for section in sections
            for pid in [
                section['pattern_id'],
                *data.get('section_pattern_options', {}).get(section['id'], []),
            ]
        }
        options[key] = []
        pool_opened = []
        for pid in sorted(patterns):
            pattern = ctx['patterns'][pid]
            for start in pattern['starts']:
                option = (key, pid, start)
                options[key].append(option)
                rooms = (
                    [None]
                    if key[1] == 'online'
                    else [
                        rid
                        for rid, room in ctx['rooms'].items()
                        if room['type'] in data['compatibility'][key[2]]
                        and not any(
                            b['day'] in pattern['days']
                            and max(start, b['start']) < min(start + pattern['duration'], b['end'])
                            for b in room['blackouts']
                        )
                    ]
                )
                for rid in rooms:
                    tag = (option, rid)
                    chosen = model.new_bool_var(f'open@{tag}')
                    capacity = demand if rid is None else ctx['rooms'][rid]['capacity']
                    students = model.new_int_var(
                        0, min(demand, capacity, section_limit(data, key[0])), f'load@{tag}'
                    )
                    smallest = (
                        1
                        if rid is None
                        else minimum_enrollment(capacity, demand, data.get('minimum_section_fill', 0))
                    )
                    model.add(students >= smallest * chosen)
                    model.add(students <= capacity * chosen)
                    opened[tag], loads[tag], sources[tag] = chosen, students, sections[0]
                    pool_opened.append(chosen)
                    supply[option].append(students)
                    if rid is not None:
                        for day in pattern['days']:
                            daily[rid, day].append(
                                model.new_optional_fixed_size_interval_var(
                                    start, pattern['duration'], chosen, f'room@{tag}@{day}'
                                )
                            )
        model.add(sum(load for (option, _), load in loads.items() if option[0] == key) == demand)
        # Expose the proven per-course capacity bound to search directly.
        maximum = (
            demand
            if key[1] == 'online'
            else max(
                (
                    room['capacity']
                    for room in ctx['rooms'].values()
                    if room['type'] in data['compatibility'][key[2]]
                ),
                default=0,
            )
        )
        if maximum:
            minimum = math.ceil(demand / maximum)
            model.add(sum(pool_opened) >= minimum)
            if key[1] != 'online':
                # At the capacity minimum, some courses must use the scarce
                # larger rooms. Expose those integer covers directly; extra
                # sections remain allowed when a larger room is unavailable.
                capacities = sorted(
                    {
                        room['capacity']
                        for room in ctx['rooms'].values()
                        if room['type'] in data['compatibility'][key[2]]
                    }
                )
                tight = None
                for threshold in capacities[:-1]:
                    large_required = math.ceil(max(0, demand - threshold * minimum) / (maximum - threshold))
                    if not large_required:
                        continue
                    if tight is None:
                        tight = model.new_bool_var(f'minimum_count@{key}')
                        model.add(sum(pool_opened) == minimum).only_enforce_if(tight)
                        model.add(sum(pool_opened) >= minimum + 1).only_enforce_if(tight.Not())
                    large = [
                        var
                        for (option, rid), var in opened.items()
                        if option[0] == key and ctx['rooms'][rid]['capacity'] > threshold
                    ]
                    model.add(sum(large) >= large_required).only_enforce_if(tight)
    for intervals in daily.values():
        model.add_no_overlap(intervals)
    model.committed_slots = _commit_slots(model, data, opened)
    _add_teacher_hour_limits(model, ctx, opened)

    conflicts = _travel_conflicts(ctx, pools, options)
    routes, demand_by_time = [], defaultdict(list)
    for gid, group in ctx['groups'].items():
        keys = sorted({section_pool(ctx['sections'][sid], ctx['patterns']) for sid in group['section_ids']})
        sizes = []
        for index in range(min(route_limit, group['students'])):
            name = f'{gid}@route{index}'
            size = model.new_int_var(0, group['students'], f'size@{name}')
            active = model.new_bool_var(f'active@{name}')
            model.add(size >= active)
            model.add(size <= group['students'] * active)
            sizes.append(size)
            flags, daily = {}, defaultdict(list)
            for key in keys:
                flags[key] = {}
                for option in options[key]:
                    _, pid, start = option
                    pattern = ctx['patterns'][pid]
                    selected = model.new_bool_var(f'attend@{name}@{option}')
                    count = model.new_int_var(0, group['students'], f'count@{name}@{option}')
                    model.add(count == size).only_enforce_if(selected)
                    model.add(count == 0).only_enforce_if(selected.Not())
                    demand_by_time[option].append(count)
                    flags[key][option] = selected
                    if not supply[option]:
                        model.add(selected == 0)
                    for day in pattern['days']:
                        daily[day].append(
                            model.new_optional_fixed_size_interval_var(
                                start, pattern['duration'], selected, f'attend@{name}@{option}@{day}'
                            )
                        )
                model.add(sum(flags[key].values()) == active)
            for intervals in daily.values():
                model.add_no_overlap(intervals)
            for (left, right), pairs in conflicts.items():
                if left in flags and right in flags:
                    for x, y in pairs:
                        model.add(flags[left][x] + flags[right][y] <= 1)
            routes.append((group, size, flags))
        model.add(sum(sizes) == group['students'])
        for first, second in pairwise(sizes):
            model.add(first >= second)
    for course_options in options.values():
        for option in course_options:
            model.add(sum(demand_by_time[option]) <= sum(supply[option]))
    model.minimize(sum(opened.values()))
    return model, opened, loads, sources, routes


SMALL_TEACHER_GROUP = 3


def _teacher_rules(ctx, keys):
    """The aggregate teacher rules the section search must respect.

    Returns the qualified teachers of each course pool, the teacher groups whose
    exclusive courses must fit within their combined weekly limits, and the small
    teacher groups whose exclusive sections cannot run more at once than they have
    members. Teachers are assigned after the search, so these are necessary
    conditions; the teacher assignment still checks clashes and individual limits.
    """
    teachers = {t['id']: t for t in ctx['data'].get('teachers', [])}
    qualified = {}
    for sid in ctx['section_event']:
        section = ctx['sections'][sid]
        qualified[section_pool(section, ctx['patterns'])] = tuple(sorted(section.get('teacher_ids') or ()))
    groups = {qualified[key] for key in keys if qualified.get(key)}
    hours = []
    for limited in sorted(
        groups | ({tuple(sorted({t for ids in groups for t in ids}))} if groups else set())
    ):
        limits = [teachers[t].get('max_weekly_minutes') for t in limited if t in teachers]
        bases = [teachers[t].get('base_weekly_minutes') for t in limited if t in teachers]
        if limits and all(limit is not None for limit in limits):
            base = sum(bases) if all(b is not None for b in bases) else sum(limits)
            hours.append((set(limited), sum(limits), base))
    concurrent = [set(ids) for ids in sorted(groups) if len(ids) <= SMALL_TEACHER_GROUP]
    bases = {
        tid: t['base_weekly_minutes']
        for tid, t in teachers.items()
        if t.get('base_weekly_minutes') is not None
    }
    return qualified, hours, concurrent, bases


def _add_teacher_hour_limits(model, ctx, opened):
    """Open no more teaching than the qualified teachers can cover, in hours and at once."""
    qualified, hours, concurrent, bases = _teacher_rules(ctx, {option[0] for option, _ in opened})

    def exclusive(key, limited):
        return bool(qualified.get(key)) and set(qualified[key]) <= limited

    # Extra hours (above base loads) exist only once every teacher who can reach
    # their base load has; until then each teacher's limit is the base load.
    extra = model.new_bool_var('teacher_extra_hours')
    for limited, limit, base in hours:
        model.add(
            sum(key[3] * chosen for ((key, _, _), _), chosen in opened.items() if exclusive(key, limited))
            <= base + (limit - base) * extra
        )
    if not ctx['data'].get('teacher_extra_after_base', True):
        model.add(extra == 1)  # Extra hours do not wait for every base load.
    elif bases:
        total = sum(key[3] * chosen for ((key, _, _), _), chosen in opened.items() if qualified.get(key))
        reached = []
        for tid, base in bases.items():
            reach = model.new_int_var(0, 7 * 1440 * 50, f'reach@{tid}')
            model.add(
                reach
                == sum(
                    key[3] * chosen
                    for ((key, _, _), _), chosen in opened.items()
                    if tid in (qualified.get(key) or ())
                )
            )
            at_base = model.new_int_var(0, base, f'at_base@{tid}')
            model.add_min_equality(at_base, [reach, base])
            reached.append(at_base)
        model.add(total >= sum(reached)).only_enforce_if(extra)
    else:
        model.add(extra == 1)
    # Exact for single-teacher courses.
    for limited in concurrent:
        daily = defaultdict(list)
        for (option, room), chosen in opened.items():
            key, pid, start = option
            if exclusive(key, limited):
                pattern = ctx['patterns'][pid]
                for day in pattern['days']:
                    daily[day].append(
                        model.new_optional_fixed_size_interval_var(
                            start,
                            pattern['duration'],
                            chosen,
                            f'teach@{sorted(limited)}@{option}@{room}@{day}',
                        )
                    )
        for intervals in daily.values():
            model.add_cumulative(intervals, [1] * len(intervals), len(limited))


def _meets_teacher_rules(ctx, tags):
    """Whether chosen (option, room) placements satisfy the same aggregate teacher rules."""
    if not ctx['data'].get('teachers'):
        return True
    model = cp_model.CpModel()
    _add_teacher_hour_limits(model, ctx, dict.fromkeys(tags, 1))
    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.max_time_in_seconds = remaining(1)
    return solver.solve(model) in (cp_model.FEASIBLE, cp_model.OPTIMAL)


def _apply_hint(ctx, model, opened, loads, routes, hint):
    """Seed an unchanged or expanded search from a fully checked timetable.

    Check both allowed meeting options and complete student bundles before
    using an incumbent as an upper bound. Incompatible hints are ignored.
    """
    if not isinstance(hint, dict) or not hint.get('has_solution'):
        return False
    try:
        planned = prepare(planned_data(ctx['data'], hint))
        check_enrollments(ctx, planned)
        if not inspect_solution(planned, hint['assignments'])['valid']:
            return False
        sections = planned['sections']
        assignments = {a['event_id']: a for a in hint['assignments']}
        previous = {}
        for sid in planned['section_event']:
            section = sections[sid]
            assignment = assignments[sid]
            option = (section_pool(section, ctx['patterns']), section['pattern_id'], assignment['start'])
            tag = (option, assignment['room_id'])
            if tag not in opened or tag in previous:
                return False
            previous[tag] = section['students']
        bundles = defaultdict(lambda: defaultdict(int))
        for group in planned['groups'].values():
            source = group['id'] if group['id'] in ctx['groups'] else group['source_group_id']
            bundle = tuple(
                sorted(
                    (
                        section_pool(sections[sid], ctx['patterns']),
                        sections[sid]['pattern_id'],
                        assignments[sid]['start'],
                    )
                    for sid in group['section_ids']
                )
            )
            bundles[source][bundle] += group['students']
        available = defaultdict(list)
        for group, size, flags in routes:
            available[group['id']].append((size, flags))
        values = []
        for gid, candidates in available.items():
            choices = sorted(bundles[gid].items(), key=lambda pair: (-pair[1], pair[0]))
            if len(choices) > len(candidates):
                return False
            for index, (size, flags) in enumerate(candidates):
                bundle, count = choices[index] if index < len(choices) else ((), 0)
                selected = {option[0]: option for option in bundle}
                if count and (
                    set(selected) != set(flags) or any(selected[key] not in flags[key] for key in flags)
                ):
                    return False
                values.append((size, count))
                for key, alternatives in flags.items():
                    values.extend(
                        (flag, int(option == selected.get(key))) for option, flag in alternatives.items()
                    )
        values.extend((var, int(tag in previous)) for tag, var in opened.items())
        values.extend((var, previous.get(tag, 0)) for tag, var in loads.items())
    except (KeyError, TypeError, ValueError):
        return False
    for variable, value in values:
        model.add_hint(variable, value)
    if hint.get('hint_only') or not _meets_teacher_rules(ctx, previous):
        # Built under other teacher settings: a starting point only, not an upper
        # bound on sections and never a fallback result.
        return 'partial'
    model.add(sum(opened.values()) <= len(previous))
    return True


def _extract(ctx, solver, opened, loads, sources, routes, lock_options):
    """Turn the solver's choices into sections, student groups, and timetable assignments."""
    sections, assignments, groups = [], [], []
    seats, serial = defaultdict(list), defaultdict(int)
    by_tag = {
        tag: sid
        for sid, options in lock_options.items()
        for tag, flag in options
        if solver.boolean_value(flag)
    }
    locks = {lock['section_id']: lock for lock in ctx['data'].get('commitments', [])}
    reserved = {
        (lock['course_code'], lock['section_number']) for lock in locks.values() if 'section_number' in lock
    }
    for tag, chosen in opened.items():
        if not solver.boolean_value(chosen):
            continue
        option, rid = tag
        key, pid, start = option
        serial[key[0]] += 1
        while (key[0], serial[key[0]]) in reserved or f'{key[0]}_slot_{serial[key[0]]}' in locks:
            serial[key[0]] += 1
        sid = by_tag.get(tag, f'{key[0]}_slot_{serial[key[0]]}')
        number = locks.get(sid, {}).get('section_number', serial[key[0]])
        section = copy.deepcopy(sources[tag])
        section.update(id=sid, section_number=number, students=solver.value(loads[tag]), pattern_id=pid)
        section['assumptions'] = [
            a for a in section.get('assumptions', []) if not a.startswith('Enrollment is synthetic:')
        ]
        section['assumptions'].append(
            'Enrollment assigned by compact section planning; instructor assignments are recorded separately.'
        )
        sections.append(section)
        seats[option].append([sid, section['students']])
        pattern = ctx['patterns'][pid]
        assignments.append(
            dict(
                event_id=sid,
                source_ids=[sid],
                start=start,
                room_id=rid,
                meetings=[
                    dict(day=day, start=start, end=start + pattern['duration']) for day in pattern['days']
                ],
            )
        )

    serial = defaultdict(int)
    used_ids = set(ctx['groups'])
    for source, size, flags in routes:
        unassigned = solver.value(size)
        if not unassigned:
            continue
        options = [
            next(option for option, selected in alternatives.items() if solver.boolean_value(selected))
            for alternatives in flags.values()
        ]
        while unassigned:
            selected_seats = [next(seat for seat in seats[option] if seat[1] > 0) for option in options]
            count = min([unassigned] + [seat[1] for seat in selected_seats])
            serial[source['id']] += 1
            gid = f'{source["id"]}@part{serial[source["id"]]}'
            while gid in used_ids:
                gid += '_'
            used_ids.add(gid)
            group = {k: copy.deepcopy(v) for k, v in source.items() if k != 'event_ids'}
            group.update(
                id=gid,
                source_group_id=source['id'],
                students=count,
                section_ids=[seat[0] for seat in selected_seats],
            )
            groups.append(group)
            for seat in selected_seats:
                seat[1] -= count
            unassigned -= count
    enrolled = defaultdict(int)
    for group in groups:
        for sid in group['section_ids']:
            enrolled[sid] += group['students']
    for section in sections:
        section['unmodeled_student_count'] = section['students'] - enrolled[section['id']]
    return dict(ctx['data'], sections=sections, groups=groups, section_pattern_options={}), assignments


def _section_summary(ctx, effective, lower, bound, seconds):
    count = len(effective['sections'])
    minimum_proven = count == lower
    courses = defaultdict(lambda: dict(students=0, input_sections=0, opened_sections=0))
    for sid in ctx['section_event']:
        source = ctx['sections'][sid]
        courses[source['course_code']]['students'] += source['students']
        courses[source['course_code']]['input_sections'] += 1
    for section in effective['sections']:
        courses[section['course_code']]['opened_sections'] += 1
    return dict(
        minimum_proven=minimum_proven,
        opened_sections=count,
        section_count_bound=lower,
        restricted_search_bound=bound,
        courses=[dict(course_code=code, **counts) for code, counts in sorted(courses.items())],
        unplanned_section_ids=[s['id'] for s in ctx['data']['sections'] if s['status'] == 'no_meeting_days'],
        planning_seconds=seconds,
    )


def _current_hint(ctx, hint):
    """Rebuild descriptive and eligibility fields from the current input before checking a seed."""
    if not hint or not hint.get('planned_sections') or 'planned_groups' not in hint:
        return None
    try:
        sources = {
            section_pool(s, ctx['patterns']): s
            for s in ctx['sections'].values()
            if s['status'] == 'scheduled'
        }
        sections = []
        for old in hint['planned_sections']:
            source = sources[section_pool(old, ctx['patterns'])]
            sections.append(
                dict(
                    copy.deepcopy(source),
                    **{
                        k: old[k]
                        for k in ('id', 'section_number', 'pattern_id', 'students', 'unmodeled_student_count')
                    },
                )
            )
        groups = []
        for old in hint['planned_groups']:
            gid = old['id'] if old['id'] in ctx['groups'] else old['source_group_id']
            group = dict(
                copy.deepcopy(ctx['groups'][gid]),
                id=old['id'],
                students=old['students'],
                section_ids=list(old['section_ids']),
            )
            group.pop('event_ids', None)
            if gid != group['id']:
                group['source_group_id'] = gid
            groups.append(group)
        return dict(hint, planned_sections=sections, planned_groups=groups)
    except (KeyError, TypeError):
        return None


def solve_slot_sections(
    data: Data,
    seconds: float = 120,
    route_limit: int = 3,
    progress=None,
    hints: Result | None = None,
    exclude: Result | None = None,
    *,
    handoff_at: float | None = None,
) -> Result:
    """Find and check a complete timetable; restricted failure means UNKNOWN.

    This backend supports splittable groups without teacher/shared-class inputs.
    Any size of group can be seated across rooms at the same meeting time.
    """
    need(type(seconds) in (int, float) and math.isfinite(seconds) and seconds > 0, 'Invalid search time.')
    need(type(route_limit) is int and route_limit > 0, 'Invalid route limit.')
    beginning = time.monotonic()
    ctx = prepare(data)
    need(
        not data['teachers_enabled'] and not data['shared_classes'],
        'Compact search requires separate courses without teachers.',
    )
    need(all(g.get('splittable') for g in data['groups']), 'Compact search requires splittable groups.')
    requirements, proofs = room_requirements(ctx)
    lower = sum(r['minimum_sections'] or 0 for r in requirements)
    result = dict(
        status='UNKNOWN',
        has_solution=False,
        assignments=[],
        validation=None,
        diagnostics=[],
        mode='minimum_sections_compact',
        objective_bound=None,
        section_requirements=requirements,
        required_sections_lower_bound=lower,
    )
    if proofs:
        return dict(
            result,
            status='INFEASIBLE',
            resource_diagnostics=proofs,
            diagnostics=[p['message'] for p in proofs],
            solver_seconds=time.monotonic() - beginning,
        )
    model, opened, loads, sources, routes = _build(ctx, route_limit)
    if exclude:
        # Try a different set of placements after the chosen sections could not be staffed.
        old_sections = {s['id']: s for s in exclude['planned_sections']}
        old_tags = {
            (
                (
                    section_pool(old_sections[a['event_id']], ctx['patterns']),
                    old_sections[a['event_id']]['pattern_id'],
                    a['start'],
                ),
                a['room_id'],
            )
            for a in exclude['assignments']
        }
        model.add(sum(var.Not() if tag in old_tags else var for tag, var in opened.items()) >= 1)
    hints = _current_hint(ctx, hints)
    hint_applied = _apply_hint(ctx, model, opened, loads, routes, hints)
    build_seconds = time.monotonic() - beginning
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(0.001, seconds - build_seconds)
    if hint_applied is True and handoff_at is not None:
        # This validated plan can go straight to staffing even if search finds no improvement.
        solver.parameters.max_time_in_seconds = min(
            solver.parameters.max_time_in_seconds, max(0.001, handoff_at - time.monotonic())
        )
    workers = data.get('solver_workers', 4)
    need(type(workers) is int and workers in (1, 2, 4, 8), 'Invalid worker count.')
    solver.parameters.num_workers = workers
    solver.parameters.random_seed = 0
    if progress:
        solver.parameters.log_search_progress = True
        solver.parameters.log_to_stdout = False
        last = [-10.0]

        def log(line):
            """Forward occasional progress updates when the solver has a timetable to report."""
            now = time.monotonic() - beginning
            if (
                line.startswith('#')
                and 'best:' in line
                and 'best:inf' not in line
                and not line.startswith('#Bound')
                and now - last[0] >= 5
            ):
                progress(line.strip())
                last[0] = now

        solver.log_callback = log
    memory_limit = data.get('solver_memory_limit_mb', 16384)
    need(type(memory_limit) is int and memory_limit >= 256, 'Invalid memory limit.')
    status, memory_stopped, peak = solve_with_memory_limit(solver, model, memory_limit, handoff_at=handoff_at)
    result['restricted_search_status'] = solver.status_name(status)
    result['search_statistics'] = dict(
        build_seconds=build_seconds,
        search_seconds=time.monotonic() - beginning - build_seconds,
        student_units=len(routes),
        candidate_sections=len(opened),
        variables=len(model.proto.variables),
        workers=solver.parameters.num_workers,
        observed_peak_rss_mb=peak,
        memory_limit_mb=memory_limit,
        stopped_for_memory=memory_stopped,
        backend='room_time_slots',
        route_limit=route_limit,
        incumbent_hint_applied=hint_applied,
    )
    if status not in (cp_model.FEASIBLE, cp_model.OPTIMAL):
        if hint_applied is True and status == cp_model.UNKNOWN:
            retained = dict(result)
            for key in ('assignments', 'planned_sections', 'planned_groups'):
                retained[key] = copy.deepcopy(hints[key])
            retained.update(has_solution=True, preference_status='NOT_RUN')
            effective = planned_data(data, retained)
            retained['coverage'] = fixed.group_coverage(prepare(effective))
            retained['section_plan'] = _section_summary(
                ctx, effective, lower, None, result['search_statistics']['search_seconds']
            )
            retained['planning_status'] = (
                'OPTIMAL' if retained['section_plan']['minimum_proven'] else 'FEASIBLE'
            )

            retained.update(
                status='OPTIMAL' if len(hints['planned_sections']) == lower else 'FEASIBLE',
                validation=inspect_solution(
                    prepare(
                        dict(
                            data,
                            sections=hints['planned_sections'],
                            groups=hints['planned_groups'],
                            shared_classes=[],
                            section_pattern_options={},
                        )
                    ),
                    hints['assignments'],
                ),
                restricted_search_status=result['restricted_search_status'],
                search_statistics=dict(result['search_statistics'], incumbent_retained=True),
                solver_seconds=time.monotonic() - beginning,
                diagnostics=[
                    'Search stopped without a new incumbent; the independently validated starting timetable was retained.'
                ],
            )
            return retained
        if status == cp_model.MODEL_INVALID:
            result.update(status='MODEL_INVALID', diagnostics=[model.validate()])
        else:
            result['diagnostics'] = (
                [
                    f'Search stopped at the {memory_limit} MB process memory budget; feasibility remains unknown.'
                ]
                if memory_stopped
                else ['No timetable found in the bounded-route search; full feasibility remains unknown.']
            )
        result['solver_seconds'] = time.monotonic() - beginning
        return result
    effective, assignments = _extract(ctx, solver, opened, loads, sources, routes, model.committed_slots)
    planned = prepare(effective)
    check_enrollments(ctx, planned)
    validation = inspect_solution(planned, assignments)
    need(validation['valid'], 'Compact timetable failed independent validation: ' + str(validation['errors']))
    # A restricted search optimum is not a proof of the unrestricted minimum.
    # Equality to the independent room-capacity bound IS a global proof.
    count = len(effective['sections'])
    minimum_proven = count == lower
    result.update(
        status='OPTIMAL' if minimum_proven else 'FEASIBLE',
        has_solution=True,
        assignments=assignments,
        validation=validation,
        coverage=fixed.group_coverage(planned),
        planned_sections=effective['sections'],
        planned_groups=effective['groups'],
        planning_status='OPTIMAL' if minimum_proven else 'FEASIBLE',
        preference_status='NOT_RUN',
        section_plan=_section_summary(ctx, effective, lower, solver.best_objective_bound, solver.wall_time),
        solver_seconds=time.monotonic() - beginning,
    )
    if not minimum_proven:
        result['diagnostics'].append(
            'Complete timetable validated; global minimum section count is not proven.'
        )
    return result
