"""Run section planning or schedule a fixed list of sections."""

import copy

from massar.core.errors import need
from massar.core.operations import apply_controls
from massar.core.scheduling import fixed
from massar.core.scheduling.planning import solve_sections
from massar.core.weekdays import SUNDAY_FIRST, sunday_input
from massar.models.records import Data, Record, Result


def solve(
    data: Data,
    optimize: bool = True,
    seconds: float = 30,
    plan_sections: bool = True,
    hints: Result | list[Record] | None = None,
) -> Result:
    """Minimize required sections, then improve their timetable preferences.

    Set plan_sections=False to schedule an explicitly fixed section list.
    """
    need(type(plan_sections) is bool, 'plan_sections must be Boolean.')
    need(isinstance(data, dict), 'Scheduling input must be an object.')
    data = sunday_input(data)
    commitments = data.get('commitments', [])
    need(
        isinstance(commitments, list) and all(isinstance(lock, dict) for lock in commitments),
        'commitments must be a list of objects.',
    )
    if any('days' in lock or 'duration' in lock for lock in commitments):
        data = copy.deepcopy(data)
        apply_controls(data, {'commitments': data['commitments']}, fixed=not plan_sections)
    if isinstance(data, dict) and data.get('supervision'):
        activities = {s['id']: s for s in data['sections'] if s.get('room_free_activity')}
        for row in data['supervision']:
            section = activities.get(row['section_id'])
            need(section is not None, f'{row["section_id"]}: unknown supervision activity.')
            if section.get('teacher_ids'):
                need(row['teacher_id'] in section['teacher_ids'], f'{section["id"]}: unqualified supervisor.')
    if not plan_sections:
        result = fixed.solve_fixed(
            data,
            optimize=optimize,
            seconds=seconds,
            workers=data.get('solver_workers', 1),
            hints=hints.get('assignments') if isinstance(hints, dict) else hints,
        )
        return dict(result, day_numbering=SUNDAY_FIRST)
    result = solve_sections(data, optimize=optimize, seconds=seconds, hints=hints)
    for key in ('group_inference', 'enrollment_projection'):
        if data.get(key):
            result[key] = copy.deepcopy(data[key])
    return result
