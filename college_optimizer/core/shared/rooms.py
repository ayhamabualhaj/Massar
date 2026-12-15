"""The college's rooms in the scheduling input."""

import copy

from college_optimizer.core.shared.errors import need
from college_optimizer.models.records import Data, Record


def _check_room_settings(data: Data, settings: dict) -> None:
    """Every IT room in the input must be in ``massar_input/data/rooms.json``."""
    present = {room['id'] for room in data['rooms']}
    need(present <= set(settings), f'Missing room settings: {sorted(present - set(settings))}.')


def apply_room_inventory(data: Data, rooms: dict[str, Record]) -> Data:
    """Replace the input's rooms with the ``massar_input/data/rooms.json`` inventory."""
    output = copy.deepcopy(data)
    output['rooms'] = [room for room in output['rooms'] if room['id'] in rooms]
    present = {room['id'] for room in output['rooms']}
    for rid in sorted(set(rooms) - present):
        output['rooms'].append(dict(rooms[rid], blackouts=[], capacity_status='unverified'))
    _check_room_settings(output, rooms)
    for room in output['rooms']:
        if room['id'] in rooms:
            room.update(rooms[room['id']])
    return output
