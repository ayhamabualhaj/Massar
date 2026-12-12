"""Read and validate the department's own settings: the rules and the intake forecast.

The data the university database supplies (courses, plans, students, teachers, rooms) is read
from ``massar_input/data/`` by :mod:`massar.adapters.inputs`. Every ``read_`` function here opens a file in
``settings/`` and checks it, naming the file and line of any mistake. Every ``apply_`` function
returns an updated copy of its input and never changes it.
"""

import copy
import csv
from pathlib import Path

from massar.core.errors import need
from massar.models.records import Data, Record

Row = dict[str, str]
StudentKey = tuple[str, str, str]
"""(year, semester, major), for example ('2026', '1', 'SE')."""


def _rows(path: Path | str, columns: list[str], *, allow_empty: bool = False) -> list[Row]:
    """Read a settings CSV and check its column names and row lengths before using its values."""
    path = Path(path)
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        need(reader.fieldnames == columns, f'{path}: expected columns {columns}.')
        rows = list(reader)
    if not allow_empty:
        need(bool(rows), f'{path}: no data rows.')
    need(
        all(None not in row and all(value is not None for value in row.values()) for row in rows),
        f'{path}: every row must have exactly {len(columns)} columns.',
    )
    return rows


# Rules

MAX_TIME_LIMIT_MINUTES = 24 * 60


def _minutes(text: str) -> int | float | None:
    try:
        minutes = float(text)
    except ValueError:
        return None
    if not 0 < minutes <= MAX_TIME_LIMIT_MINUTES:  # Also rejects nan and inf.
        return None
    return int(minutes) if minutes.is_integer() else minutes


def _year(text: str) -> int | None:
    return int(text) if text.isdecimal() and 2000 <= int(text) <= 2100 else None


def _semester(text: str) -> int | None:
    return int(text) if text in ('1', '2') else None


def _switch(text: str) -> bool | None:
    return text == '1' if text in ('0', '1') else None


DEMAND_SOURCES = ('forecast', 'students')


def _demand_source(text: str) -> str | None:
    return text if text in DEMAND_SOURCES else None


def _percent(text: str) -> int | None:
    return int(text) if text.isdecimal() and int(text) < 100 else None


def _registration_percent(text: str) -> int | None:
    return int(text) if text.isdecimal() and 1 <= int(text) <= 100 else None


RULES = {
    'time_limit_minutes': (_minutes, f'a positive number of minutes up to {MAX_TIME_LIMIT_MINUTES}'),
    'current_year': (_year, 'a year such as 2026'),
    'current_semester': (_semester, '1 or 2'),
    'extra_only_after_every_base_load_is_full': (_switch, '0 or 1'),
    'extra_hours_shared_evenly': (_switch, '0 or 1'),
    'demand_source': (_demand_source, 'forecast or students'),
    'minimum_section_fill_percent': (_percent, 'a whole number from 0 to 99'),
    'minimum_course_fill_percent': (_percent, 'a whole number from 0 to 99'),
    'students_may_miss_courses': (_switch, '0 or 1'),
    'sections_may_have_no_teacher': (_switch, '0 or 1'),
    'registration_percent': (_registration_percent, 'a whole number from 1 to 100'),
}
"""Each setting in ``rules.csv``, how its value is read, and what the value must be."""
RULE_DEFAULTS = {
    'time_limit_minutes': 15,
    'extra_only_after_every_base_load_is_full': True,
    'extra_hours_shared_evenly': True,
    'demand_source': 'forecast',
    'minimum_section_fill_percent': 20,
    'minimum_course_fill_percent': 0,
    'students_may_miss_courses': False,
    'sections_may_have_no_teacher': False,
    'registration_percent': 100,
}
"""Values for settings left out of ``rules.csv``. The current year and semester have none."""


def read_rules(directory: Path | str) -> dict[str, int | float | bool | str]:
    """Read ``rules.csv``: the time limit, the current term, the teacher load switches and the demand source.

    A setting left out of the file, or a missing file, takes its value from ``RULE_DEFAULTS``.
    """
    path = Path(directory) / 'rules.csv'
    rules = dict(RULE_DEFAULTS)
    if not path.exists():
        return rules
    seen = set()
    for line, row in enumerate(_rows(path, ['setting', 'value']), 2):
        name, text = row['setting'].strip(), row['value'].strip()
        need(name in RULES, f'{path}:{line}: unknown setting {name!r}; the settings are {", ".join(RULES)}.')
        need(name not in seen, f'{path}:{line}: {name} is listed twice.')
        seen.add(name)
        parse, expected = RULES[name]
        value = parse(text)
        need(value is not None, f'{path}:{line}: {name} must be {expected}, not {text!r}.')
        rules[name] = value
    return rules


# Rooms


def _check_room_settings(data: Data, settings: dict) -> None:
    """Every IT room in the input must be in ``massar_input/data/rooms.json``."""
    internal = {room['id'] for room in data['rooms'] if room.get('location') != 'outside_it'}
    need(internal <= set(settings), f'Missing room settings: {sorted(internal - set(settings))}.')


def apply_room_inventory(data: Data, rooms: dict[str, Record]) -> Data:
    """Replace the input's IT rooms with the ``massar_input/data/rooms.json`` inventory; rooms outside IT stay."""
    output = copy.deepcopy(data)
    output['rooms'] = [
        room for room in output['rooms'] if room['id'] in rooms or room.get('location') == 'outside_it'
    ]
    present = {room['id'] for room in output['rooms']}
    for rid in sorted(set(rooms) - present):
        output['rooms'].append(dict(rooms[rid], blackouts=[], capacity_status='unverified'))
    _check_room_settings(output, rooms)
    for room in output['rooms']:
        if room['id'] in rooms:
            room.update(rooms[room['id']])
    return output


# Students


def _intake_key(row: Row, majors: dict[str, str]) -> StudentKey:
    """(year, semester, major) of one major's row in the intake source."""
    major = majors.get(row['التخصص أو مجموعة التخصصات'])
    need(major is not None, f'Unknown major in intake source: {row["التخصص أو مجموعة التخصصات"]}.')
    return row['السنة المرجعية'], '1' if row['الفصل'] == 'الأول' else '2', major


def intake_counts(intakes: list[Row], program_names: dict[str, str]) -> dict[StudentKey, int | None]:
    """Each cohort's intake from the intake source; an unknown count (غير محدد) is None.

    These counts are weights: :func:`apply_major_totals` scales them to each major's total.
    """
    majors = {name: code for code, name in program_names.items()}
    counts = {}
    for row in intakes:
        if row['نوع الصف'] != 'تخصص مستقل':
            continue
        key = _intake_key(row, majors)
        need(key not in counts, f'Duplicate major in intake source: {key}.')
        value = row['عدد الطلبة الجدد'].strip()
        need(value == 'غير محدد' or value.isdecimal(), f'{key}: invalid intake count {value!r}.')
        counts[key] = None if value == 'غير محدد' else int(value)
    return counts


def read_major_totals(directory: Path | str, program_names: dict[str, str]) -> dict[str, int]:
    """Read ``major_students.csv``: the number of students in each major."""
    path = Path(directory) / 'major_students.csv'
    totals = {}
    for line, row in enumerate(_rows(path, ['major', 'students']), 2):
        major, value = row['major'].strip(), row['students'].strip()
        need(major in program_names, f'{path}:{line}: unknown major {major}.')
        need(major not in totals, f'{path}:{line}: duplicate major {major}.')
        need(value.isdecimal(), f'{path}:{line}: {major} students must be a nonnegative integer.')
        totals[major] = int(value)
    need(
        set(totals) == set(program_names),
        f'{path}: every major must have exactly one total; missing {sorted(set(program_names) - set(totals))}.',
    )
    need(sum(totals.values()) > 0, f'{path}: at least one student is required.')
    return totals


def apply_major_totals(
    counts: dict[StudentKey, int | None], totals: dict[str, int]
) -> dict[StudentKey, int | None]:
    """Allocate each major's total across known cohorts using their intake counts as weights.

    Unknown second-semester cohorts stay unknown. Largest remainders preserve the
    exact requested total while making edits deterministic.
    """
    output = copy.deepcopy(counts)
    need(set(totals) == {key[2] for key in output}, 'Major totals do not match student settings.')
    for major, target in totals.items():
        need(type(target) is int and target >= 0, f'{major}: invalid major total.')
        keys = sorted(key for key, value in output.items() if key[2] == major and value is not None)
        need(bool(keys), f'{major}: no known cohorts to receive the major total.')
        weight = sum(output[key] for key in keys)
        need(
            weight > 0 or target == 0,
            f'{major}: positive major total needs a positive cohort weight in the intake source.',
        )
        if target == 0:
            for key in keys:
                output[key] = 0
            continue
        allocations = {key: target * output[key] // weight for key in keys}
        remainder = target - sum(allocations.values())
        order = sorted(keys, key=lambda key: (-(target * output[key] % weight), key))
        for key in order[:remainder]:
            allocations[key] += 1
        output.update(allocations)
    return output


def apply_student_counts(
    intakes: list[Row], counts: dict[StudentKey, int | None], program_names: dict[str, str]
) -> list[Row]:
    """Replace individual-major counts and recalculate displayed totals."""
    output = copy.deepcopy(intakes)
    majors = {name: code for code, name in program_names.items()}
    source_keys = set()
    totals = {}
    for row in output:
        if row['نوع الصف'] != 'تخصص مستقل':
            continue
        key = _intake_key(row, majors)
        need(key not in source_keys, f'Duplicate major in intake source: {key}.')
        source_keys.add(key)
        need(key in counts, f'Missing student setting for {key}.')
        value = counts[key]
        row['عدد الطلبة الجدد'] = 'غير محدد' if value is None else str(value)
        totals.setdefault(key[:2], []).append(value)
    need(set(counts) == source_keys, f'Unknown student settings: {sorted(set(counts) - source_keys)}.')
    for row in output:
        if row['نوع الصف'] == 'إجمالي الفصل':
            key = (row['السنة المرجعية'], '1' if row['الفصل'] == 'الأول' else '2')
            values = totals[key]
            row['عدد الطلبة الجدد'] = str(sum(values)) if all(v is not None for v in values) else 'غير محدد'
    return output


def read_intakes(path: Path) -> list[dict[str, str]]:
    """Read the admission counts for each major and semester from the intake CSV."""
    with open(path, encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))
