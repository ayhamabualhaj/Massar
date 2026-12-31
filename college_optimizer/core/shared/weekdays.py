"""The college's weekday numbers, 0 (Sunday) to 6 (Saturday), and reading older saved runs.

Saved runs are never rewritten. Each says how it numbers its days, and is converted in memory:

- ``sunday_zero``: 0 = Sunday ... 6 = Saturday, the numbering everywhere in Massar;
- ``sunday_first``: 1 = Sunday ... 7 = Saturday, runs saved before 2027;
- ``monday_first``: 1 = Monday ... 7 = Sunday, the oldest runs.
"""

from copy import deepcopy

from college_optimizer.models.records import Data, Result

SUNDAY_ZERO = 'sunday_zero'
SUNDAY_FIRST = 'sunday_first'
MONDAY_FIRST = 'monday_first'
ENGLISH = ('Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday')
WEEKDAYS = {str(i): name for i, name in enumerate(ENGLISH)}
SUNDAY_FIRST_WEEKDAYS = {str(i): name for i, name in enumerate(ENGLISH, 1)}
OLD_WEEKDAYS = {str(i): name for i, name in enumerate((*ENGLISH[1:], ENGLISH[0]), 1)}
DAY_NAMES = dict(enumerate(('أحد', 'إثنين', 'ثلاثاء', 'أربعاء', 'خميس', 'جمعة', 'سبت')))
DAY_NUMBERS = {name: number for number, name in DAY_NAMES.items()}
DAY_NUMBERS.update({'احد': 0, 'اثنين': 1, 'اربعاء': 3})


def numbering(record, default=SUNDAY_ZERO):
    """Historical snapshots declare their convention in units.weekdays."""
    weekdays = record.get('units', {}).get('weekdays')
    declared = record.get('day_numbering')
    if weekdays is not None:
        if weekdays == WEEKDAYS:
            default = SUNDAY_ZERO
        elif weekdays == SUNDAY_FIRST_WEEKDAYS:
            default = SUNDAY_FIRST
        elif weekdays == OLD_WEEKDAYS:
            default = MONDAY_FIRST
        else:
            raise ValueError('Unrecognized units.weekdays.')
        if declared is not None and declared != default:
            raise ValueError('day_numbering conflicts with units.weekdays.')
    value = record.get('day_numbering', default)
    if value not in (SUNDAY_ZERO, SUNDAY_FIRST, MONDAY_FIRST):
        raise ValueError('day_numbering must be sunday_zero, sunday_first or monday_first.')
    return value


def _day(value, source):
    """A day numbered 1 to 7 in an older run (``source``) as 0 (Sunday) to 6 (Saturday)."""
    if type(value) is not int or not 1 <= value <= 7:
        raise ValueError('Weekday in an older run must be an integer from 1 through 7.')
    return value - 1 if source == SUNDAY_FIRST else value % 7


def _pattern_ids(source):
    """Old ID -> new ID of the patterns named after their weekday. Other IDs stay as they are."""
    return {f'ESTIMATED_SINGLE60_D{i}': f'ESTIMATED_SINGLE60_D{_day(i, source)}' for i in range(1, 8)}


def _pattern_refs(rows, ids):
    for row in rows:
        if 'pattern_id' in row:
            row['pattern_id'] = ids.get(row['pattern_id'], row['pattern_id'])


def sunday_input(data: Data, default=SUNDAY_ZERO) -> Data:
    """Read new inputs as 0 = Sunday, and convert data declared with an older numbering once."""
    source = numbering(data, default)
    if source == SUNDAY_ZERO:
        return data if 'day_numbering' in data else dict(data, day_numbering=SUNDAY_ZERO)
    ids = _pattern_ids(source)
    data = deepcopy(data)
    data['day_numbering'] = SUNDAY_ZERO
    if 'weekdays' in data.get('units', {}):
        data['units']['weekdays'] = WEEKDAYS.copy()
    patterns = data.get('patterns', {})
    for pattern in patterns.values():
        pattern['days'] = [_day(day, source) for day in pattern['days']]
    data['patterns'] = {ids.get(pid, pid): p for pid, p in patterns.items()}
    for resource in [*data.get('rooms', []), *data.get('teachers', [])]:
        for blackout in resource.get('blackouts', []):
            blackout['day'] = _day(blackout['day'], source)
    if 'lab_days' in data:
        data['lab_days']['days'] = [_day(day, source) for day in data['lab_days']['days']]
    _pattern_refs(data.get('sections', []), ids)
    for options in data.get('section_pattern_options', {}).values():
        options[:] = [ids.get(pid, pid) for pid in options]
    for row in data.get('estimated_meeting_patterns', []):
        row['pattern_ids'] = [ids.get(pid, pid) for pid in row['pattern_ids']]
    return data


def sunday_result(result: Result, default=MONDAY_FIRST) -> Result:
    """Convert dated fields and generated pattern references without rewriting the saved run."""
    source = numbering(result, default)
    if source == SUNDAY_ZERO:
        return result if 'day_numbering' in result else dict(result, day_numbering=SUNDAY_ZERO)
    result = deepcopy(result)
    result['day_numbering'] = SUNDAY_ZERO
    for assignment in result.get('assignments', []):
        for meeting in assignment.get('meetings', []):
            meeting['day'] = _day(meeting['day'], source)
    _pattern_refs(result.get('planned_sections', []), _pattern_ids(source))
    for gap in (result.get('validation') or {}).get('group_day_gaps', []):
        gap['day'] = _day(gap['day'], source)
    return result


def saved_pair(data, result):
    """Read a matching input/result pair, including archived runs without a units table."""
    default = numbering(result, MONDAY_FIRST) if 'run_metadata' in result else SUNDAY_ZERO
    source = numbering(data, default)
    return sunday_input(data, source), sunday_result(result, source)
