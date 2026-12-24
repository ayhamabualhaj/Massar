"""Choose sections and enrollments jointly with room and student feasibility."""

import math
import time
from collections import defaultdict

from college_optimizer.core.shared.budget import phase_time
from college_optimizer.core.shared.errors import InputError, need
from college_optimizer.core.shared.lab_days import move_labs_in_hint
from college_optimizer.core.shared.scheduling import fixed
from college_optimizer.core.shared.scheduling.checker import check_enrollments, inspect_solution
from college_optimizer.core.shared.scheduling.full_search import full_search
from college_optimizer.core.shared.scheduling.preferences import PLANNING_SHARE, improve_preferences
from college_optimizer.core.shared.scheduling.resources import room_requirements
from college_optimizer.core.shared.scheduling.room_fit import fit_rooms
from college_optimizer.core.shared.scheduling.slot_planning import (
    current_hint,
    section_summary,
    solve_slot_sections,
)
from college_optimizer.core.shared.sections import (
    planned_data,
    section_pool,
)
from college_optimizer.core.shared.validation import prepare
from college_optimizer.core.shared.weekdays import SUNDAY_FIRST, sunday_input, sunday_result
from college_optimizer.models.constants import SCHEDULED
from college_optimizer.models.records import Data, Result

# Above this many students (all in splittable groups, no teachers) the compact
# room-time-slot search is used; the member-level model becomes too large.
COMPACT_SEARCH_MIN_STUDENTS = 200


# Target handoff to staffing once a feasible section plan exists.
TEACHER_PLANNING_SHARE = 0.6


def _refresh_teachers(effective, data):
    """Use the current teacher qualifications, even for sections kept from a previous run."""
    current = defaultdict(list)
    for section in data['sections']:
        if section['status'] == SCHEDULED:
            current[section_pool(section, data['patterns'])].append(section)
    for section in effective['sections']:
        sources = current[section_pool(section, data['patterns'])]
        section['teacher_ids'] = sorted({tid for source in sources for tid in source.get('teacher_ids', [])})


def assign_teachers(result: Result, effective: Data, seconds: float, workers: int = 1, optimize: bool = True):
    """Assign qualified teachers to the chosen sections; times and rooms may move.

    Section choice and student membership stay fixed. Without a teacher assignment
    the timetable is not complete, so failure here leaves the run unpublishable.
    """

    before = result['validation']
    try:
        if phase_time(seconds) <= 0:
            raise TimeoutError('Run time budget exhausted before staffing.')
        stage = fixed.solve_fixed(
            effective,
            optimize=optimize,
            seconds=max(0.001, seconds),
            hints=result['assignments'],
            workers=workers,
        )
        if not stage['has_solution'] and stage.get('clash_pairs_kept_apart') and phase_time(seconds) > 0:
            # The kept-apart clash pairs may leave no staffable timetable: try again without them.
            result['diagnostics'].append(
                f'Teacher search with {stage["clash_pairs_kept_apart"]} clash pairs kept apart '
                f'ended {stage["status"]}; retried without them.'
            )
            stage = fixed.solve_fixed(
                effective,
                optimize=optimize,
                seconds=max(0.001, seconds / 2),
                hints=result['assignments'],
                workers=workers,
                keep_apart=False,
            )
    except TimeoutError:
        stage = dict(
            status='UNKNOWN',
            has_solution=False,
            validation=None,
            diagnostics=['Time budget exhausted before the teacher search could run.'],
        )
    result['teacher_status'] = stage['status']
    result['teacher_search'] = stage.get('search_statistics', {})
    if not stage['has_solution'] and stage['status'] == 'UNKNOWN':
        # A retained incumbent can already contain a full current staff assignment.
        checked = inspect_solution(prepare(effective), result['assignments'])
        if checked['valid']:
            result.update(validation=checked, teacher_status='FEASIBLE', preference_status='NOT_RUN')
            result['diagnostics'].append('Retained the independently checked staffed timetable.')
            return result
    if not stage['has_solution']:
        reason = {
            'INFEASIBLE': 'these sections cannot all be staffed under the teacher qualifications, '
            'availability and weekly limits',
            'VALIDATION_FAILED': 'the staffed timetable failed independent validation',
        }.get(stage['status'], 'no teacher assignment was found before the time limit')
        # Infeasible for these chosen sections only; another section plan might be staffable.
        result.update(
            status='UNKNOWN',
            has_solution=False,
            validation=stage['validation'],
            diagnostics=[
                f'Sections, times and rooms were found, but {reason}. '
                'Check massar_data/input/teachers.json (courses, '
                'base_weekly_hours, max_extra_hours) or allow a longer run.'
            ]
            + stage['diagnostics'],
        )
        return result
    result.update(
        assignments=stage['assignments'],
        validation=stage['validation'],
        objective_bound=stage['objective_bound'],
    )
    result['preference_status'] = stage['status'] if optimize else 'NOT_RUN'
    result['preference_score_before'] = before['weighted_score']
    result['preference_score_after'] = stage['validation']['weighted_score']
    result['preference_metrics_before'] = before['metrics']
    result['mode'] = result['mode'] + '_then_teacher_assignment'
    _note_sections_without_teacher(result, effective)
    return result


def _note_sections_without_teacher(result, effective):
    """List the sections published without a teacher (sections_may_have_no_teacher)."""
    sections = {s['id']: s for s in effective['sections']}
    missing = [
        a['event_id']
        for a in result['assignments']
        if a.get('teacher_id') is None
        and any(sections.get(sid, {}).get('teacher_ids') for sid in a.get('source_ids', [a['event_id']]))
    ]
    result['sections_without_teacher'] = missing
    if missing:
        result['diagnostics'].append(
            f'{len(missing)} sections have no teacher (غير مسند): no qualified teacher had room for them '
            'under massar_data/input/teachers.json. They are listed under sections_without_teacher.'
        )


# Share of the search time for a new section plan when previous sections can be re-staffed.
RESTAFF_SEARCH_SHARE = 0.5


def _previous_sections(data, hints):
    """The previous timetable's sections if they still carry exactly this term's students.

    Returns (context, rebuilt hint, effective data), or None when the demand or the courses
    changed and the previous sections no longer fit.
    """
    if not (hints or {}).get('planned_sections'):
        return None
    ctx = prepare(data)
    hint = current_hint(ctx, hints)
    if hint is None:
        return None
    try:
        effective = planned_data(data, hint)
        check_enrollments(ctx, prepare(effective), hint.get('missed_courses', []))
    except (InputError, KeyError, ValueError):
        return None
    return ctx, hint, effective


def _restaff_previous(data, hints, result, seconds, workers, optimize):
    """Re-time and staff the previous timetable's sections when no new plan was found.

    The previous sections must still carry exactly the current students; times,
    rooms and teachers are chosen again, and the result is checked independently.
    Returns the data the result was checked with, or None when nothing was re-staffed.
    """

    previous = _previous_sections(data, hints)
    if previous is None:
        return None
    ctx, hint, effective = previous
    _refresh_teachers(effective, data)
    starts = [{k: v for k, v in a.items() if k != 'teacher_id'} for a in hints.get('assignments', [])]
    try:
        stage = fixed.solve_fixed(
            effective, optimize=optimize, seconds=max(0.001, seconds), hints=starts, workers=workers
        )
    except TimeoutError:
        return None
    if not stage['has_solution']:
        result['diagnostics'].append(f'The previous sections could not be re-staffed ({stage["status"]}).')
        return None
    lower = result.get('required_sections_lower_bound') or 0
    result.update(
        status='FEASIBLE',
        has_solution=True,
        assignments=stage['assignments'],
        validation=stage['validation'],
        objective_bound=stage['objective_bound'],
        planned_sections=effective['sections'],
        planned_groups=effective['groups'],
        coverage=fixed.group_coverage(prepare(effective)),
        planning_status='FEASIBLE',
        section_plan=section_summary(ctx, effective, lower, None, None),
        missed_courses=hint.get('missed_courses', []),
        preference_status=stage['status'] if optimize else 'NOT_RUN',
        teacher_status=stage['status'],
        mode=result['mode'] + '_previous_sections_restaffed',
        diagnostics=[
            'No new section plan was found; the previous sections were re-timed and staffed '
            'under the current teacher settings and checked independently.'
        ],
    )
    _note_sections_without_teacher(result, effective)
    return effective


def solve_sections(
    data: Data, optimize: bool = True, seconds: float = 30, hints: Result | None = None
) -> Result:
    """Search for a feasible timetable using as few sections as possible."""

    result = _solve_sections(
        sunday_input(data), optimize, seconds, sunday_result(hints) if isinstance(hints, dict) else hints
    )
    return dict(result, day_numbering=SUNDAY_FIRST)


def _solve_sections(data, optimize, seconds, hints):
    need(type(optimize) is bool, 'optimize must be Boolean.')
    need(
        type(seconds) in (int, float) and math.isfinite(seconds) and seconds > 0,
        'seconds must be finite and positive.',
    )
    beginning = time.monotonic()
    hints = move_labs_in_hint(data, hints)
    ctx = prepare(data)
    need(
        not data['shared_classes'],
        'Section planning requires separate courses; use plan_sections=False for explicit shared classes.',
    )
    requirements, resource_diagnostics = room_requirements(ctx)
    if resource_diagnostics:
        return dict(
            status='INFEASIBLE',
            has_solution=False,
            assignments=[],
            validation=None,
            diagnostics=[item['message'] for item in resource_diagnostics],
            mode='minimum_sections',
            objective_bound=None,
            section_requirements=requirements,
            resource_diagnostics=resource_diagnostics,
            required_sections_lower_bound=sum(r['minimum_sections'] or 0 for r in requirements),
            solver_seconds=time.monotonic() - beginning,
        )
    workers = data.get('solver_workers', 4 if sum(g['students'] for g in data['groups']) > 200 else 1)
    need(type(workers) is int and workers >= 1, 'workers must be a whole number, at least 1.')
    if _uses_compact_search(data):
        result = _compact_search(data, optimize, seconds, hints, beginning, workers)
    else:
        result = full_search(data, optimize, seconds, beginning, workers, ctx, requirements)
    result['solver_seconds'] = time.monotonic() - beginning
    return result


def _uses_compact_search(data):
    """Large demand made of splittable groups uses the compact search; small cases use the full model."""
    return (
        sum(g['students'] for g in data['groups']) > COMPACT_SEARCH_MIN_STUDENTS
        and not data['shared_classes']
        and all(g.get('splittable') for g in data['groups'])
    )


def _compact_search(data, optimize, seconds, hints, beginning, workers):
    """Choose sections, times and rooms without teachers, then staff them (or improve preferences).

    Once times and teachers are final, every section moves to the smallest free room that fits.
    """
    result, effective = _compact_plan(data, optimize, seconds, hints, beginning, workers)
    if effective is not None:
        fit_rooms(result, effective, workers)
    return result


def _compact_plan(data, optimize, seconds, hints, beginning, workers):
    """The compact search and its staffing; returns the result and the data it was checked with."""
    teachers = data['teachers_enabled']
    remaining = seconds - (time.monotonic() - beginning)
    share = TEACHER_PLANNING_SHARE if teachers else PLANNING_SHARE if optimize else 1.0
    # The compact search chooses sections, times and rooms without teachers;
    # teachers are then assigned with times and rooms still free to move.
    compact = dict(
        data,
        teachers_enabled=False,
        supervision=[],
    )
    if data.get('supervision'):
        # Aggregate load feasibility is evaluated during detailed staffing with supervision included.
        compact = dict(compact, teachers=[])
    handoff_at = time.monotonic() + remaining * share if share < 1 else None
    # Keep time to re-time and staff the previous sections if no new plan is found, but only
    # when they still fit this term's demand; otherwise the search gets all the time.
    fallback = teachers and _previous_sections(data, hints) is not None
    result = solve_slot_sections(
        compact,
        seconds=max(0.001, remaining * (RESTAFF_SEARCH_SHARE if fallback else 1)),
        handoff_at=handoff_at,
        route_limit=data.get('solver_route_limit', 3),
        hints=hints,
    )
    if fallback and not result.get('has_solution'):
        effective = _restaff_previous(
            data, hints, result, seconds - (time.monotonic() - beginning), workers, optimize
        )
        return result, effective
    if not result.get('has_solution'):
        return result, None
    effective = planned_data(data, result)
    if not teachers:
        if optimize:
            improve_preferences(result, effective, seconds - (time.monotonic() - beginning), workers)
        return result, effective
    _refresh_teachers(effective, data)
    assign_teachers(result, effective, (seconds - (time.monotonic() - beginning)) * 0.70, workers, optimize)
    retry_budget = seconds - (time.monotonic() - beginning)
    if result['has_solution'] or phase_time(retry_budget) < 1:
        return result, effective
    # Staffing failed: look for a different section plan and staff that one instead.
    retry = solve_slot_sections(
        compact,
        seconds=max(0.001, retry_budget),
        handoff_at=time.monotonic() + retry_budget * 0.5,
        route_limit=data.get('solver_route_limit', 3),
        exclude=result,
    )
    if retry.get('has_solution'):
        alternative = planned_data(data, retry)
        _refresh_teachers(alternative, data)
        assign_teachers(retry, alternative, seconds - (time.monotonic() - beginning), workers, optimize)
        result, effective = retry, alternative
    result['staffing_retried'] = True
    return result, effective
