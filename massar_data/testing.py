"""Small input folders for tests.

with tempfile.TemporaryDirectory() as folder, using_input(write_input(folder, courses=[...])):
    ...  # every reader now sees this folder instead of massar_data/input/
"""

import json
import os
import shutil
from contextlib import contextmanager
from pathlib import Path

from massar_data.adapters.loader import DEFAULT_FOLDER, _load
from massar_data.models.contract import FILES, SCHEMA_VERSION

ITEMS = {
    'courses.json': 'courses',
    'programs.json': 'programs',
    'students.json': 'students',
    'teachers.json': 'teachers',
    'rooms.json': 'rooms',
    'rules.json': 'rules',  # an object, not a list: edit() gets and returns the rules
    'major_students.json': 'major_students',
    'outside_sections.json': 'outside_sections',
}
assert set(ITEMS) == set(FILES)

ROOM = dict(room_id='R1', name='قاعة', type='classroom', capacity=40)
TEACHER = dict(teacher_id='T1', name='معلم', active=True, rank='مدرس')
SETTINGS = dict(
    difficulty='medium',
    requested_courses=[],
    demanding=[],
    preferred_days=[],
    time_window=None,
    lunch_break=None,
    target_credits=None,
    credit_limits=None,
)
"""The settings of a student with nothing special chosen: every key is required."""
RULES = dict(current_year=2026, current_semester=1)


def student(student_id='S1', program_id='CS', attempts=(), **settings) -> dict:
    """A record of ``students.json`` with full settings; ``settings`` changes some of them."""
    return dict(
        student_id=student_id,
        program_id=program_id,
        previously_enrolled=list(attempts),
        settings={**SETTINGS, **settings},
    )


def write_input(
    folder, *, courses, programs=None, students=(), teachers=None, rooms=None, rules=None, outside_sections=()
) -> Path:
    """Write the eight files into ``folder`` and return it.

    Left out: one program ``CS`` holding every course as a college requirement (9 + 9 elective hours), no students,
    one active teacher with no courses, one 40-seat classroom, the default rules for term
    2026/1, 10 students in every program, and no outside sections.
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if programs is None:
        programs = [
            dict(
                program_id='CS',
                name='علم الحاسوب',
                plan_year=2026,
                major_elective_credits=9,
                university_elective_credits=9,
                courses=[dict(code=c['code'], category='كلية إجباري') for c in courses],
            )
        ]
    content = {
        'courses.json': courses,
        'programs.json': programs,
        'students.json': list(students),
        'teachers.json': [TEACHER] if teachers is None else teachers,
        'rooms.json': [ROOM] if rooms is None else rooms,
        'rules.json': dict(RULES, **(rules or {})),
        'major_students.json': [dict(program_id=p['program_id'], students=10) for p in programs],
        'outside_sections.json': list(outside_sections),
    }
    for name, items in content.items():
        document = {'schema_version': SCHEMA_VERSION, ITEMS[name]: items}
        (folder / name).write_text(json.dumps(document, ensure_ascii=False), encoding='utf-8')
    _load.cache_clear()  # A rewritten folder is read again.
    return folder


def copy_input(folder, edit=None) -> Path:
    """Copy the real ``massar_data/input/`` into ``folder``; ``edit(name, items)`` may change each file's items."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for name, key in ITEMS.items():
        if edit is None:
            shutil.copyfile(DEFAULT_FOLDER / name, folder / name)
            continue
        document = json.loads((DEFAULT_FOLDER / name).read_text(encoding='utf-8'))
        document[key] = edit(name, document[key]) or document[key]
        (folder / name).write_text(json.dumps(document, ensure_ascii=False), encoding='utf-8')
    _load.cache_clear()  # A rewritten folder is read again.
    return folder


def write_limits(folder, **limits) -> None:
    """Write ``limits.json`` into an input folder: ``write_limits(folder, exam=dict(cores=2))``."""
    document = {'schema_version': SCHEMA_VERSION, 'limits': limits}
    (Path(folder) / 'limits.json').write_text(json.dumps(document), encoding='utf-8')


@contextmanager
def using_input(folder):
    """Point every reader at ``folder`` (through ``$MASSAR_INPUT``) for the duration of the block.

    The read cache is cleared on the way in and out, so a test may rewrite a file and read it again.
    """
    before = os.environ.get('MASSAR_INPUT')
    os.environ['MASSAR_INPUT'] = str(folder)
    _load.cache_clear()
    try:
        yield Path(folder)
    finally:
        _load.cache_clear()
        if before is None:
            os.environ.pop('MASSAR_INPUT', None)
        else:
            os.environ['MASSAR_INPUT'] = before
