"""Read and validate department room, intake, course and teacher settings."""

import copy
import csv
import json
from pathlib import Path

from .errors import need
from .weekdays import DAY_NUMBERS


def _rows(path, columns):
    """Read a settings CSV and check its column names before using its values."""
    path = Path(path)
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        need(reader.fieldnames == columns, f'{path}: expected columns {columns}.')
        rows = list(reader)
    need(bool(rows), f'{path}: no data rows.')
    need(
        all(None not in row and all(value is not None for value in row.values()) for row in rows),
        f'{path}: every row must have exactly {len(columns)} columns.',
    )
    return rows


def read_room_inventory(directory):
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


def read_settings(directory, *, full_rooms=False):
    """Return validated settings; an empty second-semester count means unknown."""
    directory = Path(directory)
    rooms = read_room_inventory(directory)
    if not full_rooms:
        rooms = {rid: row['capacity'] for rid, row in rooms.items()}
    students = {}
    path = directory / 'student' / 'students.csv'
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
    return rooms, students


def read_major_totals(directory, program_names):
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


def apply_major_totals(counts, totals):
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


COURSE_FOLDERS = (
    'Faculty Requirements',
    'University Requirements',
    'University Elective Courses',
    'Faculty-College Elective Courses',
    'Major Elective Courses',
)
COURSE_COLUMNS = ['course_code', 'course_name', 'category_folder', 'catalog_types', 'enabled']


def read_course_switches(directory, catalog_codes):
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
        with path.open(encoding='utf-8-sig', newline='') as stream:
            reader = csv.DictReader(stream)
            need(
                reader.fieldnames == ['course_code', 'course_name', 'catalog_types'],
                f'{path}: invalid columns.',
            )
            for row in reader:
                need(
                    None not in row and all(value is not None for value in row.values()),
                    f'{path}: invalid row.',
                )
                code = row['course_code'].strip()
                need(
                    code not in listed and categories.get(code) == folder,
                    f'{path}: course {code} is missing or in the wrong category.',
                )
                listed.add(code)
    need(listed == set(switches), f'{directory}: category lists do not match All Courses.')
    return switches


def apply_room_capacities(data, capacities):
    """Overlay capacities on an input without changing its source object."""
    output = copy.deepcopy(data)
    if capacities and all(isinstance(v, dict) for v in capacities.values()):
        output['rooms'] = [
            room
            for room in output['rooms']
            if room['id'] in capacities or room.get('location') == 'outside_it'
        ]
    available = {room['id'] for room in output['rooms']}
    for rid in sorted(set(capacities) - available):
        need(isinstance(capacities[rid], dict), f'Missing identity for new room {rid}.')
        output['rooms'].append(dict(capacities[rid], blackouts=[], capacity_status='unverified'))
    internal = {room['id'] for room in output['rooms'] if room.get('location') != 'outside_it'}
    need(internal <= set(capacities), f'Missing room settings: {sorted(internal - set(capacities))}.')
    for room in output['rooms']:
        if room['id'] in capacities:
            value = capacities[room['id']]
            room.update(value if isinstance(value, dict) else {'capacity': value})
    return output


def apply_student_counts(intakes, counts, program_names):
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


def _optional_rows(path, columns):
    """Read a settings CSV that may legitimately have no data rows."""
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        need(reader.fieldnames == columns, f'{path}: expected columns {columns}.')
        rows = list(reader)
    need(
        all(None not in row and all(v is not None for v in row.values()) for row in rows),
        f'{path}: every row must have exactly {len(columns)} columns.',
    )
    return rows


def _minutes(text, path):
    """Parse HH:MM into minutes after midnight."""
    hours, _, minutes = text.strip().partition(':')
    need(
        hours.isdecimal() and minutes.isdecimal() and int(minutes) < 60 and int(hours) < 24,
        f'{path}: invalid time {text!r}; use HH:MM.',
    )
    return int(hours) * 60 + int(minutes)


def _hours(text, default, label):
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


def _faculty_teacher_choices(directory, names, active, catalog_codes):
    """Read each teacher's faculty course selections into the scheduler's course lists."""
    folder = directory / 'faculty_courses'
    if not folder.exists():
        return {}
    settings = directory.parent
    with (settings / 'external.json').open(encoding='utf-8-sig') as stream:
        outside = json.load(stream)['courses']
    catalog = _rows(settings / 'courses/All Courses/courses.csv', COURSE_COLUMNS)
    faculty = {
        r['course_code']: r['course_name']
        for r in catalog
        if r['category_folder']
        in ('Faculty Requirements', 'Faculty-College Elective Courses', 'Major Elective Courses')
        and r['course_code'] not in outside
    }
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


def read_teachers(directory, catalog_codes):
    """Read active teachers, their qualified courses, and unavailable times.

    Returns None when ``settings/teachers/teachers.csv`` does not exist (teachers off).
    Faculty course selections take precedence over the legacy qualification list.
    """
    directory = Path(directory) / 'teachers'
    path = directory / 'teachers.csv'
    if not path.exists():
        return None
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
    qualifications = {}
    qpath = directory / 'qualifications.csv'
    for line, row in enumerate(_optional_rows(qpath, QUALIFICATION_COLUMNS) if qpath.exists() else [], 2):
        code, tid = row['course_code'].strip(), row['teacher_id'].strip()
        need(code in catalog_codes, f'{qpath}:{line}: unknown catalog course {code}.')
        need(tid in teachers or tid in inactive, f'{qpath}:{line}: unknown teacher {tid}.')
        need(
            row['teacher_name'].strip() == names[tid],
            f'{qpath}:{line}: {code}, {tid} is named {row["teacher_name"].strip()!r}; teachers.csv says {names[tid]!r}.',
        )
        ids = qualifications.setdefault(code, [])
        if tid in teachers:
            need(tid not in ids, f'{qpath}:{line}: duplicate row {code}, {tid}.')
            ids.append(tid)
    faculty = _faculty_teacher_choices(directory, names, teachers, catalog_codes)
    # Preserve the audit of previously unrestricted courses while all staff remain eligible.
    unrestricted = {
        code for code, ids in faculty.items() if code not in qualifications and set(ids) == teachers.keys()
    }
    qualifications.update(faculty)
    upath = directory / 'unavailable.csv'
    for line, row in enumerate(_optional_rows(upath, UNAVAILABLE_COLUMNS) if upath.exists() else [], 2):
        tid, day = row['teacher_id'].strip(), row['day'].strip()
        need(tid in teachers or tid in inactive, f'{upath}:{line}: unknown teacher {tid}.')
        need(day in DAY_NUMBERS, f'{upath}:{line}: unknown day {day!r}; use an Arabic day name such as أحد.')
        start, end = _minutes(row['from'], upath), _minutes(row['to'], upath)
        need(start < end, f'{upath}:{line}: {tid} unavailable time must end after it starts.')
        if tid in teachers:
            teachers[tid]['blackouts'].append(dict(day=DAY_NUMBERS[day], start=start, end=end))
    extra_after_base = shared_evenly = True
    rules = directory / 'load_rules.json'
    if rules.exists():
        try:
            loaded = json.loads(rules.read_text(encoding='utf-8-sig'))
        except ValueError as error:
            need(False, f'{rules}: {error}')
        keys = ('extra_only_after_every_base_load_is_full', 'extra_hours_shared_evenly')
        need(
            isinstance(loaded, dict)
            and set(loaded) <= set(keys)
            and all(type(loaded.get(key, True)) is bool for key in keys),
            f'{rules}: {keys[0]} and {keys[1]} must be true or false.',
        )
        extra_after_base, shared_evenly = (loaded.get(key, True) for key in keys)
    return dict(
        teachers=list(teachers.values()),
        qualifications=qualifications,
        extra_after_base=extra_after_base,
        shared_evenly=shared_evenly,
        unrestricted_courses=sorted(unrestricted),
        source='settings/teachers/',
    )
