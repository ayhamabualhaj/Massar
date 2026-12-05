"""Read and validate department room, intake, course and teacher settings.

Every ``read_`` function opens files in ``settings/`` and checks them, naming the file and line of
any mistake. Every ``apply_`` function returns an updated copy of its input and never changes it.
"""

import copy
import csv
import json
from pathlib import Path

from .errors import InputError, need
from .records import Data, Record
from .weekdays import DAY_NUMBERS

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


# Rooms


def read_room_inventory(directory: Path | str) -> dict[str, Record]:
    """Read ``rooms.csv``: every IT room with its name, type, capacity and optional building."""
    rooms = {}
    path = Path(directory) / 'rooms.csv'
    required = ['room_id', 'room_name', 'room_type', 'capacity']
    with path.open(encoding='utf-8-sig', newline='') as stream:
        columns = next(csv.reader(stream), [])
    need(
        columns[:4] == required
        and set(columns[4:]) <= {'building', 'capacity_status'}
        and len(columns) == len(set(columns)),
        f'{path}: invalid room inventory columns.',
    )
    for line, row in enumerate(_rows(path, columns), 2):
        rid, name, kind, value = (row[k].strip() for k in required)
        need(rid and rid not in rooms and name and kind, f'{path}:{line}: invalid room identity.')
        need(
            value.isdecimal() and 0 < int(value) <= 100000,
            f'{path}:{line}: {rid} capacity must be a positive integer up to 100000.',
        )
        rooms[rid] = dict(id=rid, name_ar=name, type=kind, capacity=int(value))
        for field in columns[4:]:
            if row[field].strip():
                rooms[rid][field] = row[field].strip()
    return rooms


def _check_room_settings(data: Data, settings: dict) -> None:
    """Every IT room in the input must have a row in ``rooms.csv``."""
    internal = {room['id'] for room in data['rooms'] if room.get('location') != 'outside_it'}
    need(internal <= set(settings), f'Missing room settings: {sorted(internal - set(settings))}.')


def apply_room_inventory(data: Data, rooms: dict[str, Record]) -> Data:
    """Replace the input's IT rooms with the ``rooms.csv`` inventory; rooms outside IT stay."""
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


def apply_room_capacities(data: Data, capacities: dict[str, int]) -> Data:
    """Change only the capacities of rooms the input already has."""
    output = copy.deepcopy(data)
    unknown = sorted(set(capacities) - {room['id'] for room in output['rooms']})
    need(not unknown, f'Missing identity for new room {unknown[0] if unknown else ""}.')
    _check_room_settings(output, capacities)
    for room in output['rooms']:
        if room['id'] in capacities:
            room['capacity'] = capacities[room['id']]
    return output


# Students


def read_student_counts(directory: Path | str) -> dict[StudentKey, int | None]:
    """Read ``student/students.csv``; a blank second-semester count means unknown (None)."""
    students = {}
    path = Path(directory) / 'student' / 'students.csv'
    for line, row in enumerate(_rows(path, ['year', 'semester', 'major', 'students']), 2):
        year, semester, major = (row[key].strip() for key in ('year', 'semester', 'major'))
        value = row['students'].strip()
        need(
            year.isdecimal() and semester in ('1', '2') and major,
            f'{path}:{line}: expected numeric year, semester 1 or 2, and a major.',
        )
        key = (year, semester, major)
        need(key not in students, f'{path}:{line}: duplicate student row: {key}.')
        need(
            value == '' or value.isdecimal(),
            f'{path}:{line}: {key}: students must be a nonnegative integer or blank.',
        )
        need(
            semester == '2' or value != '', f'{path}:{line}: {key}: first-semester students cannot be blank.'
        )
        students[key] = None if value == '' else int(value)
    return students


def read_settings(directory: Path | str) -> tuple[dict[str, int], dict[StudentKey, int | None]]:
    """Return the room capacities and student counts, for use with :func:`apply_room_capacities`."""
    rooms = read_room_inventory(directory)
    return {rid: row['capacity'] for rid, row in rooms.items()}, read_student_counts(directory)


def read_major_totals(directory: Path | str, program_names: dict[str, str]) -> dict[str, int]:
    """Read editable active-student totals for every configured major."""
    path = Path(directory) / 'student' / 'major_students.csv'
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
    """Allocate each major's total across known cohorts using their CSV weights.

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
            f'{major}: positive major total needs a positive cohort weight in students.csv.',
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
    names = {name: code for code, name in program_names.items()}
    source_keys = set()
    totals = {}
    for row in output:
        if row['نوع الصف'] != 'تخصص مستقل':
            continue
        key = (
            row['السنة المرجعية'],
            '1' if row['الفصل'] == 'الأول' else '2',
            names.get(row['التخصص أو مجموعة التخصصات']),
        )
        need(key[2] is not None, f'Unknown major in intake source: {row["التخصص أو مجموعة التخصصات"]}.')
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


# Courses

COURSE_FOLDERS = (
    'Faculty Requirements',
    'University Requirements',
    'University Elective Courses',
    'Faculty-College Elective Courses',
    'Major Elective Courses',
)
COURSE_COLUMNS = ['course_code', 'course_name', 'category_folder', 'catalog_types', 'enabled']
CATEGORY_COLUMNS = ['course_code', 'course_name', 'catalog_types']


def read_course_switches(directory: Path | str, catalog_codes: set[str]) -> dict[str, bool]:
    """Read the single editable on/off switch for each listed course code."""
    directory = Path(directory)
    switches = {}
    categories = {}
    path = directory / 'All Courses' / 'courses.csv'
    for line, row in enumerate(_rows(path, COURSE_COLUMNS), 2):
        code = row['course_code'].strip()
        flag = row['enabled'].strip()
        folder = row['category_folder'].strip()
        need(code in catalog_codes, f'{path}:{line}: unknown catalog course {code}.')
        need(code not in switches, f'{path}:{line}: duplicate course {code}.')
        need(folder in COURSE_FOLDERS, f'{path}:{line}: invalid category folder for {code}.')
        need(flag in ('0', '1'), f'{path}:{line}: {code} enabled must be 1 or 0.')
        switches[code] = flag == '1'
        categories[code] = folder
    listed = set()
    for folder in COURSE_FOLDERS:
        path = directory / folder / 'courses.csv'
        for row in _rows(path, CATEGORY_COLUMNS, allow_empty=True):
            code = row['course_code'].strip()
            need(
                code not in listed and categories.get(code) == folder,
                f'{path}: course {code} is missing or in the wrong category.',
            )
            listed.add(code)
    need(listed == set(switches), f'{directory}: category lists do not match All Courses.')
    return switches


# Teachers

TEACHER_COLUMNS = [
    'teacher_id',
    'teacher_name',
    'active',
    'rank',
    'base_weekly_hours',
    'max_extra_hours',
    'historical_weekly_hours',
]
# Department rule: base teaching load (نصاب) by rank, plus at most six extra hours.
RANK_BASE_HOURS = {'مدرس': 15, 'دكتور': 12, 'أستاذ دكتور': 9}
DEFAULT_MAX_EXTRA_HOURS = 6
QUALIFICATION_COLUMNS = ['course_code', 'course_name', 'teacher_id', 'teacher_name', 'source']
UNAVAILABLE_COLUMNS = ['teacher_id', 'day', 'from', 'to']
LOAD_RULES = ('extra_only_after_every_base_load_is_full', 'extra_hours_shared_evenly')
FACULTY_CATEGORIES = ('Faculty Requirements', 'Faculty-College Elective Courses', 'Major Elective Courses')


def _minutes(text: str, path: Path) -> int:
    """Parse HH:MM into minutes after midnight."""
    hours, _, minutes = text.strip().partition(':')
    need(
        hours.isdecimal() and minutes.isdecimal() and int(minutes) < 60 and int(hours) < 24,
        f'{path}: invalid time {text!r}; use HH:MM.',
    )
    return int(hours) * 60 + int(minutes)


def _hours(text: str, default: float, label: str) -> float:
    """Read a number of weekly hours, using the default when the cell is blank."""
    text = text.strip()
    if not text:
        return default
    try:
        hours = float(text)
    except ValueError:
        hours = -1
    need(0 <= hours <= 60, f'{label} must be between 0 and 60 hours, or blank for the default.')
    return hours


def _read_teacher_list(path: Path) -> tuple[dict[str, Record], set[str], dict[str, str]]:
    """Read ``teachers.csv``: the active teachers, the inactive IDs, and every teacher's name."""
    teachers, inactive, names = {}, set(), {}
    for line, row in enumerate(_rows(path, TEACHER_COLUMNS), 2):
        tid, name = row['teacher_id'].strip(), row['teacher_name'].strip()
        active, rank = row['active'].strip(), row['rank'].strip()
        need(
            tid and tid not in teachers and tid not in inactive,
            f'{path}:{line}: duplicate or blank teacher ID {tid!r}.',
        )
        need(name, f'{path}:{line}: {tid} needs a name.')
        names[tid] = name
        need(active in ('0', '1'), f'{path}:{line}: {tid} active must be 1 or 0.')
        need(rank in RANK_BASE_HOURS, f'{path}:{line}: {tid} rank must be one of {sorted(RANK_BASE_HOURS)}.')
        base = _hours(
            row['base_weekly_hours'], RANK_BASE_HOURS[rank], f'{path}:{line}: {tid} base_weekly_hours'
        )
        extra = _hours(
            row['max_extra_hours'], DEFAULT_MAX_EXTRA_HOURS, f'{path}:{line}: {tid} max_extra_hours'
        )
        if active == '0':
            inactive.add(tid)
            continue
        teachers[tid] = dict(
            id=tid,
            name_ar=name,
            rank=rank,
            blackouts=[],
            base_weekly_minutes=round(base * 60),
            max_extra_minutes=round(extra * 60),
            max_weekly_minutes=round((base + extra) * 60),
        )
    need(bool(teachers), f'{path}: at least one active teacher is required.')
    return teachers, inactive, names


def _read_qualifications(
    path: Path,
    catalog_codes: set[str],
    teachers: dict[str, Record],
    inactive: set[str],
    names: dict[str, str],
) -> dict[str, list[str]]:
    """Read the optional legacy ``qualifications.csv``: course code to active teacher IDs."""
    qualifications = {}
    if not path.exists():
        return qualifications
    for line, row in enumerate(_rows(path, QUALIFICATION_COLUMNS, allow_empty=True), 2):
        code, tid = row['course_code'].strip(), row['teacher_id'].strip()
        need(code in catalog_codes, f'{path}:{line}: unknown catalog course {code}.')
        need(tid in teachers or tid in inactive, f'{path}:{line}: unknown teacher {tid}.')
        need(
            row['teacher_name'].strip() == names[tid],
            f'{path}:{line}: {code}, {tid} is named {row["teacher_name"].strip()!r}; teachers.csv says {names[tid]!r}.',
        )
        ids = qualifications.setdefault(code, [])
        if tid in teachers:
            need(tid not in ids, f'{path}:{line}: duplicate row {code}, {tid}.')
            ids.append(tid)
    return qualifications


def _faculty_course_names(settings: Path) -> dict[str, str]:
    """Faculty-taught courses (from ``courses/All Courses/courses.csv``, minus ``external.json``)."""
    with (settings / 'external.json').open(encoding='utf-8-sig') as stream:
        outside = json.load(stream)['courses']
    catalog = _rows(settings / 'courses/All Courses/courses.csv', COURSE_COLUMNS)
    return {
        r['course_code']: r['course_name']
        for r in catalog
        if r['category_folder'] in FACULTY_CATEGORIES and r['course_code'] not in outside
    }


def _faculty_teacher_choices(
    folder: Path,
    faculty: dict[str, str],
    names: dict[str, str],
    active: dict[str, Record],
    catalog_codes: set[str],
) -> dict[str, list[str]]:
    """Read one ``faculty_courses/<id> <name>.csv`` per teacher: course code to allowed active teachers."""
    files = {path.name: path for path in folder.glob('*.csv')}
    expected = {f'{tid} {name}.csv' for tid, name in names.items()}
    need(
        expected == files.keys(),
        f'{folder}: missing teacher files {sorted(expected - files.keys())}, unexpected files {sorted(files.keys() - expected)}.',
    )
    choices = {code: [] for code in faculty}
    for tid, name in names.items():
        path = files[f'{tid} {name}.csv']
        seen = set()
        for line, row in enumerate(_rows(path, ['course_code', 'course_name', 'can_teach']), 2):
            code = row['course_code'].strip()
            need(
                code in catalog_codes and code in faculty and code not in seen,
                f'{path}:{line}: unknown, external or duplicate faculty course {code}.',
            )
            seen.add(code)
            need(
                row['course_name'].strip() == faculty[code],
                f'{path}:{line}: incorrect course name for {code}.',
            )
            flag = row['can_teach'].strip()
            need(flag in ('0', '1'), f'{path}:{line}: {code}: enter 1 to allow or 0 to remove.')
            if flag == '1' and tid in active:
                choices[code].append(tid)
        need(seen == faculty.keys(), f'{path}: missing faculty courses {sorted(faculty.keys() - seen)}.')
    return choices


def _add_unavailable_times(path: Path, teachers: dict[str, Record], inactive: set[str]) -> None:
    """Add the optional ``unavailable.csv`` times to each active teacher's blackouts."""
    if not path.exists():
        return
    for line, row in enumerate(_rows(path, UNAVAILABLE_COLUMNS, allow_empty=True), 2):
        tid, day = row['teacher_id'].strip(), row['day'].strip()
        need(tid in teachers or tid in inactive, f'{path}:{line}: unknown teacher {tid}.')
        need(day in DAY_NUMBERS, f'{path}:{line}: unknown day {day!r}; use an Arabic day name such as أحد.')
        start, end = _minutes(row['from'], path), _minutes(row['to'], path)
        need(start < end, f'{path}:{line}: {tid} unavailable time must end after it starts.')
        if tid in teachers:
            teachers[tid]['blackouts'].append(dict(day=DAY_NUMBERS[day], start=start, end=end))


def _read_load_rules(path: Path) -> tuple[bool, bool]:
    """Read the optional ``load_rules.json``; both rules default to true."""
    if not path.exists():
        return True, True
    try:
        loaded = json.loads(path.read_text(encoding='utf-8-sig'))
    except ValueError as error:
        raise InputError(f'{path}: {error}') from error
    need(
        isinstance(loaded, dict)
        and set(loaded) <= set(LOAD_RULES)
        and all(type(loaded.get(key, True)) is bool for key in LOAD_RULES),
        f'{path}: {LOAD_RULES[0]} and {LOAD_RULES[1]} must be true or false.',
    )
    extra_after_base, shared_evenly = (loaded.get(key, True) for key in LOAD_RULES)
    return extra_after_base, shared_evenly


def read_teachers(directory: Path | str, catalog_codes: set[str]) -> Data | None:
    """Read active teachers, their qualified courses, unavailable times and load rules.

    Reads ``teachers/`` (teachers.csv, qualifications.csv, faculty_courses/, unavailable.csv,
    load_rules.json) and, for the faculty course lists, ``external.json`` and
    ``courses/All Courses/courses.csv``. Returns None when ``teachers/teachers.csv`` does not
    exist (teachers off). Faculty course selections take precedence over the legacy
    qualification list.
    """
    settings = Path(directory)
    folder = settings / 'teachers'
    path = folder / 'teachers.csv'
    if not path.exists():
        return None
    teachers, inactive, names = _read_teacher_list(path)
    qualifications = _read_qualifications(
        folder / 'qualifications.csv', catalog_codes, teachers, inactive, names
    )
    faculty = {}
    if (folder / 'faculty_courses').exists():
        faculty = _faculty_teacher_choices(
            folder / 'faculty_courses', _faculty_course_names(settings), names, teachers, catalog_codes
        )
    # Preserve the audit of previously unrestricted courses while all staff remain eligible.
    unrestricted = {
        code for code, ids in faculty.items() if code not in qualifications and set(ids) == teachers.keys()
    }
    qualifications.update(faculty)
    _add_unavailable_times(folder / 'unavailable.csv', teachers, inactive)
    extra_after_base, shared_evenly = _read_load_rules(folder / 'load_rules.json')
    return dict(
        teachers=list(teachers.values()),
        qualifications=qualifications,
        extra_after_base=extra_after_base,
        shared_evenly=shared_evenly,
        unrestricted_courses=sorted(unrestricted),
        source='settings/teachers/',
    )
