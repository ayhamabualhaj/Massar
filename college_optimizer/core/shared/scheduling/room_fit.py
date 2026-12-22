"""Move sections into smaller rooms once times and teachers are final.

The searches before this choose rooms only so that everything fits; none of them cares how
many seats stay empty, so a course of 10 students can end up in a 70-seat classroom while
a 20-seat lab is free at that time. This last step keeps every time, teacher and student
group as it is and only chooses the rooms again, using as few seats as possible. The new
rooms must pass the same independent check, so a room change can never break a rule.
"""

from collections import defaultdict

from ortools.sat.python import cp_model

from college_optimizer.core.shared.budget import repeatable_search
from college_optimizer.core.shared.scheduling.checker import inspect_solution
from college_optimizer.core.shared.validation import prepare

ROOM_FIT_SECONDS = 30


def fit_rooms(result, effective, workers=1, seconds=ROOM_FIT_SECONDS):
    """Give each in-person section the smallest free room that fits it (times stay fixed).

    Updates ``result`` in place when the check passes and the score is no worse, and
    records the seats before and after under ``room_fit``. Otherwise ``result`` is unchanged.
    """
    if not result.get('has_solution'):
        return
    ctx = prepare(effective)
    assignments = result['assignments']
    model = cp_model.CpModel()
    choices, daily = {}, defaultdict(list)
    for assignment in assignments:
        eid, current = assignment['event_id'], assignment.get('room_id')
        if current is None or eid not in ctx['eligible']:
            continue
        rooms = ctx['eligible'][eid]
        if current not in rooms:
            rooms = [current]  # A committed room, or one the check would refuse anyway, stays.
        choices[eid] = {rid: model.new_bool_var(f'{eid}@{rid}') for rid in rooms}
        model.add_exactly_one(choices[eid].values())
        for rid, chosen in choices[eid].items():
            model.add_hint(chosen, rid == current)
            for meeting in assignment['meetings']:
                daily[rid, meeting['day']].append(
                    model.new_optional_fixed_size_interval_var(
                        meeting['start'],
                        meeting['end'] - meeting['start'],
                        chosen,
                        f'{eid}@{rid}@{meeting["day"]}',
                    )
                )
    if not choices:
        return
    for rid, room in ctx['rooms'].items():
        for index, blackout in enumerate(room.get('blackouts', [])):
            daily[rid, blackout['day']].append(
                model.new_fixed_size_interval_var(
                    blackout['start'], blackout['end'] - blackout['start'], f'closed@{rid}@{index}'
                )
            )
    for intervals in daily.values():
        model.add_no_overlap(intervals)
    capacity = {rid: room['capacity'] for rid, room in ctx['rooms'].items()}
    model.minimize(
        sum(capacity[rid] * chosen for options in choices.values() for rid, chosen in options.items())
    )

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = seconds
    solver.parameters.num_workers = workers
    solver.parameters.random_seed = 0
    # Runs after the time budget, so only the repeatable settings apply, not the deadline.
    repeatable_search(solver)
    status = solver.solve(model)
    before = sum(capacity[a['room_id']] for a in assignments if a['event_id'] in choices)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return
    moved = [
        dict(
            a,
            room_id=next(
                rid for rid, chosen in choices[a['event_id']].items() if solver.boolean_value(chosen)
            ),
        )
        if a['event_id'] in choices
        else a
        for a in assignments
    ]
    after = sum(capacity[a['room_id']] for a in moved if a['event_id'] in choices)
    validation = inspect_solution(ctx, moved)
    old_score = (result.get('validation') or {}).get('weighted_score')
    if (
        not validation['valid']
        or after > before
        or (old_score is not None and validation['weighted_score'] > old_score)
    ):
        return
    changed = sum(a['room_id'] != b['room_id'] for a, b in zip(assignments, moved, strict=True))
    result.update(assignments=moved, validation=validation)
    result['room_fit'] = dict(
        seats_before=before, seats_after=after, sections_moved=changed, status=solver.status_name(status)
    )
    if changed:
        result['diagnostics'].append(
            f'Room fit: {changed} sections moved to smaller free rooms ({before} -> {after} seats).'
        )
