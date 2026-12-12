"""Read and validate department rules, room, intake, course and teacher settings.

Every ``read_`` function opens files in ``settings/`` and checks them, naming the file and line of
any mistake. Every ``apply_`` function returns an updated copy of its input and never changes it.
"""

import copy
import csv
from pathlib import Path

from .errors import need
from .project_data import read_data
from .records import Data, Record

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


# Courses

COURSE_CATEGORIES = (
    'Faculty Requirements',
    'University Requirements',
    'University Elective Courses',
    'Faculty-College Elective Courses',
    'Major Elective Courses',
)
COURSE_COLUMNS = ['course_code', 'course_name', 'category', 'catalog_types', 'enabled', 'room']
# Where a course may meet: a classroom only, a computer lab only, either, or online (a set time,
# no room); no_room for a
# graduation project or field training, which meets without a room. Blank keeps the room type
# of the course's sections in the scheduling data (used for courses taught outside the college).
COURSE_ROOMS = ('classroom', 'lab', 'both', 'online', 'no_room')


def read_course_switches(directory: Path | str, catalog_codes: set[str]) -> dict[str, bool]:
    """Read ``courses.csv``, the one course list: each course's on/off switch."""
    switches = {}
    path = Path(directory) / 'courses.csv'
    for line, row in enumerate(_rows(path, COURSE_COLUMNS), 2):
        code = row['course_code'].strip()
        flag = row['enabled'].strip()
        category = row['category'].strip()
        need(code in catalog_codes, f'{path}:{line}: unknown catalog course {code}.')
        need(code not in switches, f'{path}:{line}: duplicate course {code}.')
        need(category in COURSE_CATEGORIES, f'{path}:{line}: invalid category for {code}.')
        need(flag in ('0', '1'), f'{path}:{line}: {code} enabled must be 1 or 0.')
        room = row['room'].strip()
        need(
            room in ('', *COURSE_ROOMS),
            f'{path}:{line}: {code} room must be classroom, lab, both, online, no_room or blank, not {room!r}.',
        )
        switches[code] = flag == '1'
    return switches


def read_course_rooms(directory: Path | str) -> dict[str, str]:
    """The ``room`` column of ``courses.csv``: course code -> classroom, lab or both (blank left out)."""
    path = Path(directory) / 'courses.csv'
    rooms = {}
    for line, row in enumerate(_rows(path, COURSE_COLUMNS), 2):
        room = row['room'].strip()
        need(
            room in ('', *COURSE_ROOMS),
            f'{path}:{line}: {row["course_code"]} room must be classroom, lab, both, online, no_room or blank, not {room!r}.',
        )
        if room:
            rooms[row['course_code'].strip()] = room
    return rooms


# Teachers

TEACHER_COLUMNS = [
    'teacher_id',
    'teacher_name',
    'active',
    'rank',
    'base_weekly_hours',
    'max_extra_hours',
    'wants_extra_hours',
    'historical_weekly_hours',
    'courses',
]
# Department rule: base teaching load (نصاب) by rank, plus at most six extra hours.
RANK_BASE_HOURS = {'مدرس': 15, 'دكتور': 12, 'أستاذ دكتور': 9}
DEFAULT_MAX_EXTRA_HOURS = 6
FACULTY_CATEGORIES = ('Faculty Requirements', 'Faculty-College Elective Courses', 'Major Elective Courses')
COURSE_SEPARATOR = ';'
# The first four digits of an IT course code name the major that owns it.
MAJOR_PREFIXES = {'0612': 'CS', '0613': 'CIS', '0614': 'SE', '0615': 'AI', '0616': 'CYBER'}
# Each major has its own course with this name and its own supervisor: write "<name> - <major>".
NAMES_TAGGED_BY_MAJOR = ('التدريب الميداني',)
# Several codes with this name are one course with one teacher: the name covers every code.
NAMES_OF_ONE_COURSE = ('الحوسبة عالية الأداء والبيانات الضخمة',)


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


def _read_teacher_list(
    path: Path,
) -> tuple[dict[str, Record], dict[str, str], dict[str, tuple[int, list[str]]]]:
    """Read ``teachers.csv``: the active teachers, every teacher's name, and each teacher's courses."""
    teachers, names, courses = {}, {}, {}
    for line, row in enumerate(_rows(path, TEACHER_COLUMNS), 2):
        tid, name = row['teacher_id'].strip(), row['teacher_name'].strip()
        active, rank = row['active'].strip(), row['rank'].strip()
        need(
            tid and tid not in names,
            f'{path}:{line}: duplicate or blank teacher ID {tid!r}.',
        )
        need(name, f'{path}:{line}: {tid} needs a name.')
        names[tid] = name
        courses[tid] = (line, [c.strip() for c in row['courses'].split(COURSE_SEPARATOR) if c.strip()])
        need(active in ('0', '1'), f'{path}:{line}: {tid} active must be 1 or 0.')
        need(rank in RANK_BASE_HOURS, f'{path}:{line}: {tid} rank must be one of {sorted(RANK_BASE_HOURS)}.')
        base = _hours(
            row['base_weekly_hours'], RANK_BASE_HOURS[rank], f'{path}:{line}: {tid} base_weekly_hours'
        )
        extra = _hours(
            row['max_extra_hours'], DEFAULT_MAX_EXTRA_HOURS, f'{path}:{line}: {tid} max_extra_hours'
        )
        # The teacher's own choice: 1 = may teach up to max_extra_hours above base, 0 = base only.
        wants_extra = row['wants_extra_hours'].strip() or '1'
        need(wants_extra in ('0', '1'), f'{path}:{line}: {tid} wants_extra_hours must be 1 or 0.')
        if wants_extra == '0':
            extra = 0
        if active == '0':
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
    return teachers, names, courses


def _faculty_course_names(settings: Path, catalog_codes: set[str]) -> dict[str, str]:
    """Faculty-taught courses (from ``courses.csv``, minus ``data/external.json``)."""
    outside = read_data('external.json')['courses']
    catalog = _rows(settings / 'courses.csv', COURSE_COLUMNS)
    faculty = {
        r['course_code'].strip(): ' '.join(r['course_name'].split())
        for r in catalog
        if r['category'].strip() in FACULTY_CATEGORIES and r['course_code'].strip() not in outside
    }
    unknown = sorted(set(faculty) - catalog_codes)
    need(not unknown, f'Faculty courses missing from the degree plans: {unknown}.')
    return faculty


def course_labels(faculty: dict[str, str]) -> dict[str, list[str]]:
    """How a course is written in the ``courses`` column, and the course codes each label stands for.

    A label is the course name, except for the names in ``NAMES_TAGGED_BY_MAJOR``, which add
    the major (``التدريب الميداني - CS``). A name in ``NAMES_OF_ONE_COURSE`` covers all its codes.
    """
    codes_by_name = {}
    for code, name in faculty.items():
        codes_by_name.setdefault(name, []).append(code)
    labels = {}
    for name, codes in codes_by_name.items():
        if name in NAMES_TAGGED_BY_MAJOR:
            for code in codes:
                need(code[:4] in MAJOR_PREFIXES, f'{code} {name}: the code does not name an IT major.')
                labels[f'{name} - {MAJOR_PREFIXES[code[:4]]}'] = [code]
            continue
        need(
            len(codes) == 1 or name in NAMES_OF_ONE_COURSE,
            f'Courses {sorted(codes)} share the name {name!r}. In massar/settings.py, add it to '
            'NAMES_OF_ONE_COURSE if they are one course, or NAMES_TAGGED_BY_MAJOR if each major has its own.',
        )
        labels[name] = sorted(codes)
    return labels


def _teacher_courses(
    path: Path,
    labels: dict[str, list[str]],
    names: dict[str, str],
    courses: dict[str, tuple[int, list[str]]],
    active: dict[str, Record],
) -> dict[str, list[str]]:
    """Turn each teacher's ``courses`` cell into course code to active teacher IDs, for every faculty course."""
    choices = {code: [] for codes in labels.values() for code in codes}
    for tid, (line, written) in courses.items():
        where = f'{path}:{line}: {tid} {names[tid]}'
        need(len(written) == len(set(written)), f'{where}: a course is listed twice.')
        for label in written:
            tagged = [known for known in labels if known.startswith(f'{label} - ')]
            hint = f' Write one of: {", ".join(tagged)}.' if tagged else ''
            need(label in labels, f'{where}: unknown or external faculty course {label!r}.{hint}')
            if tid in active:
                for code in labels[label]:
                    choices[code].append(tid)
    return choices


def read_teachers(directory: Path | str, catalog_codes: set[str]) -> Data | None:
    """Read active teachers, the courses each may teach, and the load rules.

    Reads ``teachers.csv``, the load switches in ``rules.csv`` and, to recognise the course
    names in the ``courses`` column, ``courses.csv`` and ``data/external.json``.
    Returns None when ``teachers.csv`` does not exist (teachers off).
    """
    settings = Path(directory)
    path = settings / 'teachers.csv'
    if not path.exists():
        return None
    teachers, names, courses = _read_teacher_list(path)
    labels = course_labels(_faculty_course_names(settings, catalog_codes))
    qualifications = _teacher_courses(path, labels, names, courses, teachers)
    unrestricted = {code for code, ids in qualifications.items() if set(ids) == teachers.keys()}
    rules = read_rules(settings)
    return dict(
        teachers=list(teachers.values()),
        qualifications=qualifications,
        extra_after_base=rules['extra_only_after_every_base_load_is_full'],
        shared_evenly=rules['extra_hours_shared_evenly'],
        unrestricted_courses=sorted(unrestricted),
        source='settings/teachers.csv',
    )
