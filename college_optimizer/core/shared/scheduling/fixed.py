"""Schedule a fixed list of sections: times, rooms and teachers, then check the result."""

import math
import time

from ortools.sat.python import cp_model

from college_optimizer.core.shared.errors import need
from college_optimizer.core.shared.scheduling.checker import inspect_solution
from college_optimizer.core.shared.scheduling.constraints import (
    add_group_constraints,
    add_objective,
    add_room_constraints,
)
from college_optimizer.core.shared.scheduling.memory import DEFAULT_MEMORY_MB, solve_with_memory_limit
from college_optimizer.core.shared.scheduling.staffing import NO_TEACHER_WEIGHT, add_teacher_constraints
from college_optimizer.core.shared.validation import prepare
from college_optimizer.models.records import Assignment, Context, Data, Result


def _find_input_problems(ctx):
    """Flag events with missing scheduling options before starting the search."""
    diagnostics = []
    for event_id, event in ctx['events'].items():
        pattern = ctx['patterns'][event['pattern_id']]
        if not pattern['starts']:
            diagnostics.append(f'{event_id}: no allowed start times.')
        if event['delivery'] != 'online' and not ctx['eligible'][event_id]:
            diagnostics.append(f'{event_id}: no room fits capacity and compatibility.')
    return diagnostics


def _read_assignments(ctx, solver, starts, room_choices, teacher_choices=None):
    """Translate the solver's room and time choices into meeting records."""
    assignments = []
    for event_id, event in ctx['events'].items():
        start = solver.value(starts[event_id])
        pattern = ctx['patterns'][event['pattern_id']]
        room_id = next(
            (
                room_id
                for room_id, selected in room_choices.get(event_id, {}).items()
                if solver.boolean_value(selected)
            ),
            None,
        )
        assignments.append(
            {
                'event_id': event_id,
                'source_ids': event['source_ids'],
                'start': start,
                'room_id': room_id,
                'meetings': [
                    {'day': day, 'start': start, 'end': start + pattern['duration']}
                    for day in pattern['days']
                ],
            }
        )
        if ctx['data']['teachers_enabled']:
            assignments[-1]['teacher_id'] = next(
                (tid for tid, var in teacher_choices[event_id].items() if solver.boolean_value(var)), None
            )
    return assignments


def group_coverage(ctx: Context) -> dict:
    """Summarize which teaching events are represented in student groups."""
    covered_events = {event_id for group in ctx['groups'].values() for event_id in group['event_ids']}
    return {
        'events': len(ctx['events']),
        'events_in_student_groups': len(covered_events),
        'unprotected_event_ids': sorted(set(ctx['events']) - covered_events),
    }


def _keep_clashes_apart(model, ctx, starts, hints):
    """Keep apart the sections of clash pairs that the hinted timetable kept apart.

    ``course_clash_weights`` lists course pairs that share students. The section search
    places them at different times where it can; the later stages re-time sections with
    other goals (teacher days, gaps, the real schedule's times) and could put them back
    together. Every two sections of such a pair that did not meet at the same time in the
    hints may not meet at the same time here either.
    """
    pairs = {tuple(p['course_codes']) for p in ctx['data'].get('course_clash_weights') or []}
    if not pairs or not hints:
        return 0
    hinted = {a['event_id']: a['start'] for a in hints}
    by_course = {}
    for section_id, event_id in ctx['section_event'].items():
        if event_id in hinted:
            by_course.setdefault(ctx['sections'][section_id]['course_code'], set()).add(event_id)
    added = 0
    # Sorted: a set's order changes from one process to the next (string hashing is
    # randomised), and the model must be built the same way every run.
    for first, second in sorted(pairs):
        for a in sorted(by_course.get(first, ())):
            for b in sorted(by_course.get(second, ())):
                pa = ctx['patterns'][ctx['events'][a]['pattern_id']]
                pb = ctx['patterns'][ctx['events'][b]['pattern_id']]
                if a == b or not set(pa['days']) & set(pb['days']):
                    continue
                sa, sb = hinted[a], hinted[b]
                if sa < sb + pb['duration'] and sb < sa + pa['duration']:
                    continue  # They already met in the hints: no promise to keep.
                before = model.new_bool_var(f'apart@{a}@{b}')
                model.add(starts[a] + pa['duration'] <= starts[b]).only_enforce_if(before)
                model.add(starts[b] + pb['duration'] <= starts[a]).only_enforce_if(before.Not())
                added += 1
    return added


def solve_fixed(
    data: Data,
    optimize: bool = True,
    seconds: float = 30,
    hints: list[Assignment] | None = None,
    workers: int = 1,
    keep_apart: bool = True,
) -> Result:
    """Build and solve a timetable without changing input data or writing files.

    With ``keep_apart``, clash pairs the hints kept apart stay apart (_keep_clashes_apart).
    """
    need(type(optimize) is bool, 'optimize must be Boolean.')
    need(
        type(seconds) in (int, float) and math.isfinite(seconds) and seconds > 0,
        'seconds must be finite and positive.',
    )
    need(type(workers) is int and workers >= 1, 'workers must be a whole number, at least 1.')
    deadline = time.monotonic() + seconds
    ctx = prepare(data)
    result = {
        'status': None,
        'has_solution': False,
        'assignments': [],
        'validation': None,
        'diagnostics': _find_input_problems(ctx),
        'mode': 'weighted_optimization' if optimize else 'feasibility',
        'objective_bound': None,
    }
    if result['diagnostics']:
        result['status'] = 'INFEASIBLE'
        return result

    model, starts, room_choices, teacher_choices = _build_model(ctx, optimize)

    if keep_apart:
        result['clash_pairs_kept_apart'] = _keep_clashes_apart(model, ctx, starts, hints)
    _add_hints(model, hints, starts, room_choices, teacher_choices)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(0.0, deadline - time.monotonic())
    solver.parameters.num_workers = workers
    solver.parameters.random_seed = 0

    memory_limit = data.get('solver_memory_limit_mb', DEFAULT_MEMORY_MB)
    need(
        type(memory_limit) is int and memory_limit >= 256,
        'Memory limit must be an integer of at least 256 MB.',
    )
    status, memory_stopped, peak_memory = solve_with_memory_limit(solver, model, memory_limit)
    result['status'] = solver.status_name(status)
    # The guard may stop before the search starts, in which case there is no wall time.
    result['solver_seconds'] = (
        solver.wall_time if not (memory_stopped and status == cp_model.UNKNOWN) else 0.0
    )
    result['search_statistics'] = dict(
        memory_limit_mb=memory_limit, observed_peak_rss_mb=peak_memory, stopped_for_memory=memory_stopped
    )
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        result['diagnostics'] = _failure_diagnostics(result['status'], memory_stopped, memory_limit, model)
        return result

    assignments = _read_assignments(ctx, solver, starts, room_choices, teacher_choices)
    validation = inspect_solution(ctx, assignments)
    result['validation'] = validation
    if not validation['valid']:
        result['status'] = 'VALIDATION_FAILED'
        result['diagnostics'] = validation['errors']
        return result

    if optimize:
        need(
            round(solver.objective_value) == validation['weighted_score'],
            'Internal objective/checker mismatch.',
        )
        result['objective_bound'] = solver.best_objective_bound

    result['has_solution'] = True
    result['assignments'] = assignments
    result['coverage'] = group_coverage(ctx)
    return result


def _build_model(ctx, optimize):
    """The timetable model: a start time per event, rooms, teachers, group clashes, the objective."""
    model = cp_model.CpModel()
    starts = {
        event_id: model.new_int_var_from_domain(
            cp_model.Domain.from_values(ctx['patterns'][event['pattern_id']]['starts']),
            f'start@{event_id}',
        )
        for event_id, event in ctx['events'].items()
    }
    room_choices = add_room_constraints(model, ctx, starts)
    teacher_choices = add_teacher_constraints(model, ctx, starts)
    idle_minutes = add_group_constraints(model, ctx, starts)
    staff_cost = getattr(model, 'load_cost', 0)  # Extra-hour preferences (massar_data/input/rules.json).
    staff_cost += NO_TEACHER_WEIGHT * sum(model.no_teacher)
    if optimize:
        add_objective(model, ctx, starts, idle_minutes, staff_cost)
    elif model.no_teacher:
        model.minimize(sum(model.no_teacher))  # Even without preferences, staff every section possible.
    return model, starts, room_choices, teacher_choices


def _add_hints(model, hints, starts, room_choices, teacher_choices):
    """Suggest each hinted assignment's start, room and teacher to the solver."""
    for assignment in hints or []:
        event_id = assignment['event_id']
        model.add_hint(starts[event_id], assignment['start'])
        for room_id, selected in room_choices.get(event_id, {}).items():
            model.add_hint(selected, int(room_id == assignment['room_id']))
        if assignment.get('teacher_id') is not None:
            for tid, selected in teacher_choices.get(event_id, {}).items():
                model.add_hint(selected, int(tid == assignment['teacher_id']))


def _failure_diagnostics(status, memory_stopped, memory_limit, model):
    """Why the search found no timetable."""
    if memory_stopped:
        return [
            f'Search stopped at the {memory_limit} MB process memory budget; feasibility remains unknown.'
        ]
    messages = {
        'INFEASIBLE': 'Hard constraints cannot all be satisfied.',
        'UNKNOWN': 'No solution or infeasibility proof before search stopped.',
        'MODEL_INVALID': model.validate(),
    }
    return [messages.get(status, 'No usable solution.')]
