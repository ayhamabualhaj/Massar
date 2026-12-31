"""Build the rows displayed in the exported timetable."""

from collections import defaultdict

from college_optimizer.core.shared.sections import (
    PROJECT_GROUP_SIZE,
    activity_type,
    course_majors,
    planned_data,
    section_pool,
)
from college_optimizer.core.shared.validation import prepare
from college_optimizer.core.shared.weekdays import DAY_NAMES, saved_pair
from college_optimizer.models.constants import FIELD_TRAINING, GRADUATION_PROJECT
from college_optimizer.models.records import Data, Record, Result

TABLE_COLUMNS = [
    'رقم المادة',
    'اسم المادة',
    'المدرس',
    'الشعبة',
    'عدد الطلبة',
    'الحد الأقصى للطلبة',
    'من',
    'إلى',
    'الأيام',
    'القاعة',
    'مكان التدريس',
    'ملاحظات',
    'الفئة',
]


def _format_time(minutes):
    """Convert minutes since midnight to a clock time for the timetable."""
    return f'{minutes // 60:02d}:{minutes % 60:02d}'


MAJOR_ORDER = ('SE', 'CS', 'AI', 'CYBER', 'CIS')


def _course_programs(data):
    """Map each course code to the programs whose degree plans include it."""
    programs = defaultdict(set)
    for record in data.get('course_catalog_scope', {}).get('records', []):
        programs[record['course_code']].add(record['program_id'])
    return programs


def major_views(data, rows):
    """Split exported rows into one view per major; shared courses appear in each eligible major."""
    programs = _course_programs(data)
    names = set(MAJOR_ORDER) | {p for codes in programs.values() for p in codes}
    return {
        program: [row for row in rows if program in programs.get(row['رقم المادة'], ())]
        for program in sorted(names, key=lambda p: (MAJOR_ORDER.index(p) if p in MAJOR_ORDER else 99, p))
    }


def teacher_views(data, rows, result=None):
    """One timetable per active teacher, named ``<teacher_id> <name>``; empty if unassigned."""
    views = {}
    for teacher in data.get('teachers', []):
        name = teacher.get('name_ar', teacher['id'])
        safe = ''.join('_' if ch in '/\\' else ch for ch in name)
        views[f'{teacher["id"]} {safe}'] = [
            row
            for row in rows
            if (row.get('_teacher_id') == teacher['id'] if result is not None else row['المدرس'] == name)
        ]
    return views


def _training_supervisor(section):
    """The supervisor of a field training: each major's training has one, named in massar_data/input/teachers.json."""
    teachers = section.get('teacher_ids') or []
    if activity_type(section) == FIELD_TRAINING and len(teachers) == 1:
        return teachers[0]
    return None


def _room_free_rows(data, majors=None):
    """Build timetable rows for projects and training that have no classroom meeting."""
    majors = course_majors(data) if majors is None else majors
    supervisors = {r['section_id']: r['teacher_id'] for r in data.get('supervision', [])}
    names = {t['id']: t.get('name_ar', t['id']) for t in data.get('teachers', [])}
    return [
        {
            'رقم المادة': s['course_code'],
            'اسم المادة': s['name_ar'],
            'الشعبة': s.get('section_number', 1),
            'عدد الطلبة': s['students'],
            # A project team can grow to the team limit, not only to its current size.
            'الحد الأقصى للطلبة': PROJECT_GROUP_SIZE
            if activity_type(s) == GRADUATION_PROJECT
            else 'لا يتطلب قاعة',
            'من': '—',
            'إلى': '—',
            'الأيام': '—',
            'القاعة': 'لا يتطلب قاعة',
            'مكان التدريس': 'نشاط دون حجز قاعة',
            'المدرس': names.get(supervisors.get(s['id'], _training_supervisor(s)), 'غير مسند'),
            'ملاحظات': 'نشاط بإشراف دون موعد صفي',
            'الفئة': majors.get(s['course_code'], 'غير محدد في الخطط الدراسية'),
        }
        for s in data['sections']
        if s.get('room_free_activity')
    ]


def _proposed_section_rows(data):
    """Export a capacity-only demand breakdown, never a fabricated timetable.

    Student groups have not been assigned to these rows; a feasible timetable
    may need different sections. Only the aggregate course/pool demand and
    compatible capacity are represented.
    """
    ctx = prepare(data)
    majors = course_majors(data)
    pools = defaultdict(list)
    for section_id in ctx['section_event']:
        section = ctx['sections'][section_id]
        pools[section_pool(section, ctx['patterns'])].append(section)
    rows = []
    numbering = defaultdict(int)
    for key, sections in sorted(pools.items()):
        section = sections[0]
        remaining = sum(s['students'] for s in sections)
        online = section['delivery'] == 'online'
        capacities = [
            room['capacity']
            for room in ctx['rooms'].values()
            if room['type'] in data['compatibility'][section['room_requirement']]
        ]
        capacity = remaining if online else max(capacities, default=remaining)
        maximum = 'غير محدود' if online else max(capacities) if capacities else 'غير محدد'
        requirement = {
            'computers': 'مختبر حاسوب',
            'classroom_only': 'قاعة محاضرات فقط',
            'lecture': 'قاعة مناسبة للمحاضرات',
            'online': 'عن بعد',
        }.get(section['room_requirement'], section['room_requirement'])
        while remaining:
            students = min(remaining, capacity)
            numbering[key[0]] += 1
            rows.append(
                {
                    'رقم المادة': key[0],
                    'اسم المادة': section['name_ar'],
                    'الشعبة': numbering[key[0]],
                    'عدد الطلبة': students,
                    'الحد الأقصى للطلبة': maximum,
                    'من': '—',
                    'إلى': '—',
                    'الأيام': '—',
                    'القاعة': '—',
                    'مكان التدريس': 'كلية تكنولوجيا المعلومات',
                    'المدرس': 'غير مسند',
                    'ملاحظات': f'متطلب القاعة: {requirement}؛ تقسيم الطلب حسب السعة فقط. '
                    'السعة حد مرجعي وليست قاعة مسندة. لم توزع مجموعات الطلبة أو الأوقات؛ '
                    'لا يمثل هذا جدولًا صالحًا، وقد يلزم تعديل عدد الشعب عند الجدولة.',
                    'الفئة': majors.get(section['course_code'], 'غير محدد في الخطط الدراسية'),
                }
            )
            remaining -= students
    return rows + _room_free_rows(data, majors)


def table_rows(data: Data, result: Result, *, include_ids=False) -> list[Record]:
    """Export scheduled rows, or explicit demand proposals for failed intake runs.

    ``include_ids`` adds the values the CSV shows as names (``_teacher_id``, ``_room_id``, ``_days``),
    for the views and :func:`timetable_json`.
    """
    data, result = saved_pair(data, result)
    if not result.get('has_solution') and result.get('mode', '').startswith('minimum_sections'):
        if data.get('enrollment_projection') or data.get('request_provenance'):
            return _proposed_section_rows(data)
        return []
    majors = course_majors(data)
    ctx = prepare(planned_data(data, result))
    assignments = {assignment['event_id']: assignment for assignment in result['assignments']}
    rows = []

    for section_id, section in ctx['sections'].items():
        if section.get('room_free_activity'):
            continue
        event_id = ctx['section_event'].get(section_id)
        assignment = assignments.get(event_id)
        row = {
            'رقم المادة': section['course_code'],
            'اسم المادة': section['name_ar'],
            'الشعبة': section['section_number'],
            'عدد الطلبة': section.get('students') if section.get('students') is not None else 'غير محدد',
            'الحد الأقصى للطلبة': 'غير محدد',
            'من': '—',
            'إلى': '—',
            'الأيام': '—',
            'القاعة': '—',
            'مكان التدريس': 'كلية تكنولوجيا المعلومات',
            'المدرس': 'غير مسند',
            'ملاحظات': section.get('notes_ar', ''),
            'الفئة': majors.get(section['course_code'], 'غير محدد في الخطط الدراسية'),
        }

        if assignment:
            pattern = ctx['patterns'][section['pattern_id']]
            room_id = assignment['room_id']
            row.update(
                {
                    'من': _format_time(assignment['start']),
                    'إلى': _format_time(assignment['start'] + pattern['duration']),
                    'الأيام': '،'.join(DAY_NAMES[day] for day in pattern['days']),
                    'القاعة': ctx['rooms'][room_id]['name_ar'] if room_id else 'Online',
                    'الحد الأقصى للطلبة': ctx['rooms'][room_id]['capacity'] if room_id else 'غير محدود',
                }
            )
            if assignment.get('teacher_id'):
                teacher = ctx['teachers'][assignment['teacher_id']]
                row['المدرس'] = teacher.get('name_ar', teacher['id'])

        if include_ids:
            row['_teacher_id'] = assignment.get('teacher_id') if assignment else None
            row['_room_id'] = assignment['room_id'] if assignment else None
            row['_days'] = pattern['days'] if assignment else []
        rows.append(row)
    activities = _room_free_rows(data, majors)
    if include_ids:
        supervisors = {r['section_id']: r['teacher_id'] for r in data.get('supervision', [])}
        rooms_free = (s for s in data['sections'] if s.get('room_free_activity'))
        for row, section in zip(activities, rooms_free, strict=True):
            row['_teacher_id'] = supervisors.get(section['id'])
            row['_training_supervisor_id'] = _training_supervisor(section)

    return sorted(rows + activities, key=lambda row: (row['رقم المادة'], row['الشعبة']))


def timetable_json(rows: list[Record], not_offered: list[Record]) -> Record:
    """The timetable and the courses not offered, for the backend (``timetable.json``).

    ``rows`` come from :func:`table_rows` with ``include_ids``. Teachers and rooms are the IDs in
    ``massar_data/input/``, and days are numbers from 0 (Sunday) to 6 (Saturday). ``null`` means
    there is none: no room (online, project, training), no time (project, training) or no seat limit.
    """

    def number(value):
        return value if isinstance(value, int) else None

    def time(value):
        return None if value == '—' else value

    return {
        'schema_version': 1,
        'sections': [
            {
                'course_code': row['رقم المادة'],
                'section_number': row['الشعبة'],
                'teacher_id': row.get('_teacher_id') or row.get('_training_supervisor_id'),
                'students': number(row['عدد الطلبة']),
                'max_students': number(row['الحد الأقصى للطلبة']),
                'start': time(row['من']),
                'end': time(row['إلى']),
                'days': sorted(row.get('_days', [])),
                'room_id': row.get('_room_id'),
            }
            for row in rows
        ],
        'courses_not_offered': [
            {
                'course_code': row['رقم المادة'],
                'students': number(row['عدد الطلبة']),
                'reason': row['السبب'],
                'type': row['الفئة'],
            }
            for row in not_offered
        ],
    }
