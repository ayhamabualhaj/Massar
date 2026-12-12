"""College weekday contract and in-memory migration of older snapshots and solver seeds."""

from copy import deepcopy

from massar.models.records import Data, Result

SUNDAY_FIRST = 'sunday_first'
MONDAY_FIRST = 'monday_first'
ENGLISH = ('Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday')
WEEKDAYS = {str(i): name for i, name in enumerate(ENGLISH, 1)}
OLD_WEEKDAYS = {str(i): name for i, name in enumerate((*ENGLISH[1:], ENGLISH[0]), 1)}
DAY_NAMES = dict(enumerate(('أحد', 'إثنين', 'ثلاثاء', 'أربعاء', 'خميس', 'جمعة', 'سبت'), 1))
DAY_NUMBERS = {name: number for number, name in DAY_NAMES.items()}
DAY_NUMBERS.update({'احد': 1, 'اثنين': 2, 'اربعاء': 4})


def numbering(record, default=SUNDAY_FIRST):
    """Historical snapshots declare their convention in units.weekdays."""
    weekdays = record.get('units', {}).get('weekdays')
    declared = record.get('day_numbering')
    if weekdays is not None:
        if weekdays == WEEKDAYS:
            default = SUNDAY_FIRST
        elif weekdays == OLD_WEEKDAYS:
            default = MONDAY_FIRST
        else:
            raise ValueError('Unrecognized units.weekdays.')
        if declared is not None and declared != default:
            raise ValueError('day_numbering conflicts with units.weekdays.')
    value = record.get('day_numbering', default)
    if value not in (SUNDAY_FIRST, MONDAY_FIRST):
        raise ValueError('day_numbering must be sunday_first or monday_first.')
    return value


def _day(value):
    if type(value) is not int or not 1 <= value <= 7:
        raise ValueError('Weekday must be an integer from 1 through 7.')
    return value % 7 + 1


# These IDs were generated from the weekday. Other IDs are opaque and must survive migration.
_PATTERN_IDS = {f'ESTIMATED_SINGLE60_D{i}': f'ESTIMATED_SINGLE60_D{_day(i)}' for i in range(1, 8)}


def _pattern_refs(rows):
    for row in rows:
        if 'pattern_id' in row:
            row['pattern_id'] = _PATTERN_IDS.get(row['pattern_id'], row['pattern_id'])


def sunday_input(data: Data, default=SUNDAY_FIRST) -> Data:
    """Interpret new inputs as Sunday-first and convert explicitly Monday-first data once."""
    if numbering(data, default) == SUNDAY_FIRST:
        return data if 'day_numbering' in data else dict(data, day_numbering=SUNDAY_FIRST)
    data = deepcopy(data)
    data['day_numbering'] = SUNDAY_FIRST
    if 'weekdays' in data.get('units', {}):
        data['units']['weekdays'] = WEEKDAYS.copy()
    patterns = data.get('patterns', {})
    for pattern in patterns.values():
        pattern['days'] = [_day(day) for day in pattern['days']]
    data['patterns'] = {_PATTERN_IDS.get(pid, pid): p for pid, p in patterns.items()}
    for resource in [*data.get('rooms', []), *data.get('teachers', [])]:
        for blackout in resource.get('blackouts', []):
            blackout['day'] = _day(blackout['day'])
    for lock in data.get('commitments', []):
        if 'days' in lock:
            lock['days'] = [_day(day) for day in lock['days']]
    _pattern_refs(data.get('sections', []))
    _pattern_refs(data.get('commitments', []))
    for options in data.get('section_pattern_options', {}).values():
        options[:] = [_PATTERN_IDS.get(pid, pid) for pid in options]
    for row in data.get('estimated_meeting_patterns', []):
        row['pattern_ids'] = [_PATTERN_IDS.get(pid, pid) for pid in row['pattern_ids']]
    return data


def sunday_result(result: Result, default=MONDAY_FIRST) -> Result:
    """Convert dated fields and generated pattern references without rewriting the saved run."""
    if numbering(result, default) == SUNDAY_FIRST:
        return result if 'day_numbering' in result else dict(result, day_numbering=SUNDAY_FIRST)
    result = deepcopy(result)
    result['day_numbering'] = SUNDAY_FIRST
    for assignment in result.get('assignments', []):
        for meeting in assignment.get('meetings', []):
            meeting['day'] = _day(meeting['day'])
    _pattern_refs(result.get('planned_sections', []))
    for gap in (result.get('validation') or {}).get('group_day_gaps', []):
        gap['day'] = _day(gap['day'])
    for pair in result.get('historical_schedule_audit', {}).get('overlapping_pairs', []):
        pair['days'] = [_day(day) for day in pair['days']]
    return result


def saved_pair(data, result):
    """Read a matching input/result pair, including archived runs without a units table."""
    default = numbering(result, MONDAY_FIRST) if 'run_metadata' in result else SUNDAY_FIRST
    source = numbering(data, default)
    return sunday_input(data, source), sunday_result(result, source)
