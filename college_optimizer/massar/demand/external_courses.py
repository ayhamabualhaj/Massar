"""Keep externally taught courses in student schedules, outside IT resources."""

import copy

from massar.errors import need
from massar.project_data import read_data
from massar.records import Data
from massar.validation import prepare


def external_settings():
    """Outside courses with their department, and the estimated outside rooms (``data/external.json``)."""
    return read_data('external.json')


def with_external_courses(reference: Data, policy: dict) -> Data:
    """Use finite, explicitly estimated outside rooms; never model them as online.

    External timetable information is unknown. These dedicated resource pools
    allow estimated meetings to participate in student-conflict constraints
    without consuming the known IT rooms. Replace them with verified inventory
    when available.
    """
    if not policy.get('enabled'):
        return copy.deepcopy(reference)
    output = copy.deepcopy(reference)
    existing = {r['id'] for r in output['rooms']}
    settings = dict(external_settings(), **policy)
    rooms = copy.deepcopy(settings['rooms'])
    for room in rooms:
        room.setdefault('blackouts', [])
        room['location'] = 'outside_it'
        room.setdefault('capacity_status', 'estimated_external_inventory')
        room.setdefault('inventory_status', 'scenario_placeholder_not_verified')
        if room['id'] not in existing:
            output['rooms'].append(room)
        else:
            need(
                any(r['id'] == room['id'] and r == room for r in output['rooms']),
                'External room ID collides with another room.',
            )
    for room in output['rooms']:
        room.setdefault('location', 'it_college')
    mappings = {}
    for code, (department, lab) in settings['courses'].items():
        kind = f'external_{department}_' + ('lab' if lab else 'classroom')
        output['compatibility'][kind] = [kind]
        mappings[code] = dict(department=department, room_requirement=kind)
    for section in output['sections']:
        if section['course_code'] not in mappings:
            section['teaching_location'] = 'it_college'
            continue
        item = mappings[section['course_code']]
        section.update(
            room_requirement=item['room_requirement'],
            teaching_location='outside_it',
            external_department=item['department'],
            source_room=None,
        )
        note = 'Outside-department instruction uses its own room inventory and participates in student conflict checks.'
        if note not in section.setdefault('assumptions', []):
            section['assumptions'].append(note)
    output['external_course_allocation'] = dict(
        courses=mappings,
        rooms=rooms,
        inventory_status='verified'
        if all(r['inventory_status'] == 'verified' for r in rooms)
        else 'estimated_not_verified',
        basis='Department ownership and room inventory supplied in external course settings.',
    )
    prepare(output)
    return output
