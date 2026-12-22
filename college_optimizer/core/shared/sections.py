"""Section grouping and schedule reconstruction shared by demand, planning, and reports."""

import math
from collections import defaultdict

from college_optimizer.core.shared.errors import need
from college_optimizer.models.constants import FIELD_TRAINING, GRADUATION_PROJECT, SCHEDULED
from college_optimizer.models.records import Data, Pattern, Result, Section, Supervision

# The degree-plan categories the college schedules sections for.
SCHEDULED_CATEGORIES = ('كلية إجباري', 'تخصص إجباري', 'تخصص اختياري')


def activity_type(section: Section) -> str | None:
    if not section.get('room_free_activity'):
        return None
    if section.get('activity_type'):
        return section['activity_type']
    # Older standalone inputs had no activity_type.
    return GRADUATION_PROJECT if 'مشروع تخرج' in section['name_ar'] else FIELD_TRAINING


def is_graduation_project(section: Section) -> bool:
    """Identify project sections that need small student groups but no classroom."""
    return activity_type(section) == GRADUATION_PROJECT


# Department rule: a team has at most five students. Supervising one team counts as one
# teaching hour, and a teacher supervises at most three teams (fifteen students).
PROJECT_GROUP_SIZE = 5
PROJECT_SUPERVISION_MINUTES = 60
PROJECT_TEAMS_PER_TEACHER = 3


def section_pool(section: Section, patterns: dict[str, Pattern]) -> tuple:
    """Identify interchangeable sections with the same course, delivery, room type and weekly minutes."""
    pattern = patterns[section['pattern_id']]
    return (
        section['course_code'],
        section['delivery'],
        section['room_requirement'],
        len(pattern['days']) * pattern['duration'],
    )


def planned_data(data: Data, result: Result) -> Data:
    """Reconstruct the chosen input for reporting or independent checking."""
    if 'planned_sections' not in result:
        return data
    return dict(
        data,
        sections=result['planned_sections'],
        groups=result['planned_groups'],
        shared_classes=[],
        section_pattern_options={},
    )


def minimum_enrollment(capacity, pool_demand, fill, largest=None):
    """Fewest students an opened in-person section may hold in a room of ``capacity``.

    A section below ``fill`` (a fraction of the room's capacity) is closed and its
    students join another section. A course whose whole demand is smaller keeps one
    section, so no student loses the course. ``largest`` is the biggest room the course may
    use: a course too big for it needs several sections, and an even split of its students
    over the fewest sections is always allowed (80 students with at most 78 seats per room
    make two sections of 40, even where 40 is under ``fill`` of the room).
    """
    if not fill:
        return 1 if pool_demand else 0
    even = pool_demand
    if largest and pool_demand > largest:
        even = pool_demand // math.ceil(pool_demand / largest)
    return max(1, min(math.ceil(fill * capacity), even))


def largest_room(rooms, compatibility, requirement):
    """Seats of the biggest room of the types ``requirement`` may use (None if there is none)."""
    return max(
        (room['capacity'] for room in rooms if room['type'] in compatibility.get(requirement, ())),
        default=None,
    )


# The room choice in massar_data/input/courses.json as a room requirement: lab keeps the computer-lab requirement,
# both the lecture one (classroom or lab), classroom gets its own, and online needs no room.
COURSE_ROOM_REQUIREMENTS = {
    'classroom': 'classroom_only',
    'lab': 'computers',
    'both': 'lecture',
    'online': 'online',
}


def with_course_rooms(data: Data, rooms: dict) -> Data:
    """Apply the ``room`` of massar_data/input/courses.json to the college's own timed sections.

    ``rooms`` maps a course code to classroom, lab, both, online or no_room. online meets at a
    set time with no room; the other three move an online section back into a room. Projects,
    field training and courses taught outside the college keep their own requirement; no_room
    is only for projects and field training, which meet without a room or a time.
    """
    if not rooms:
        return data
    sections = []
    for section in data['sections']:
        choice = rooms.get(section['course_code'])
        if choice == 'no_room':
            need(
                section.get('room_free_activity') or section['status'] != SCHEDULED,
                f'massar_data/input/courses.json: {section["course_code"]} is marked no_room, but it has class meetings; '
                'no_room is for graduation projects and field training.',
            )
            sections.append(section)
            continue
        if choice and section['status'] == SCHEDULED and section.get('delivery') in ('in_person', 'online'):
            sections.append(
                dict(
                    section,
                    delivery='online' if choice == 'online' else 'in_person',
                    room_requirement=COURSE_ROOM_REQUIREMENTS[choice],
                    room_requirement_status='input_courses_json',
                )
            )
        else:
            sections.append(section)
    compatibility = dict(data['compatibility'], classroom_only=['classroom'])
    return dict(data, sections=sections, compatibility=compatibility)


def close_small_courses(data: Data, fill: float) -> Data:
    """Leave out courses too small for any room (``minimum_course_fill_percent`` in ``massar_data/input/rules.json``).

    A course (each room type and weekly length of it, as in :func:`section_pool`) whose whole
    demand fills less than ``fill`` of the smallest room it may use is not opened this term:
    its sections are removed, and its students take it later or outside the college. Online
    courses and activities without a room always stay. The closed courses are listed under
    ``closed_courses`` with their students.
    """
    if not fill:
        return data
    demand = {}
    for section in data['sections']:
        if section['status'] == SCHEDULED and section['delivery'] != 'online':
            key = section_pool(section, data['patterns'])
            demand[key] = demand.get(key, 0) + section['students']
    closed, smallest = {}, {}
    for key, students in demand.items():
        sizes = [r['capacity'] for r in data['rooms'] if r['type'] in data['compatibility'][key[2]]]
        if sizes and students < fill * min(sizes):
            closed[key], smallest[key] = students, min(sizes)
    if not closed:
        return data
    removed = {
        s['id']
        for s in data['sections']
        if s['status'] == SCHEDULED
        and s['delivery'] != 'online'
        and section_pool(s, data['patterns']) in closed
    }
    sections = [s for s in data['sections'] if s['id'] not in removed]
    codes_left = {s['id']: s['course_code'] for s in sections}
    groups = []
    for group in data['groups']:
        kept = [sid for sid in group['section_ids'] if sid not in removed]
        if not kept:
            continue
        smaller = dict(group, section_ids=kept)
        if 'course_codes' in group:
            smaller['course_codes'] = [c for c in group['course_codes'] if c in {codes_left[s] for s in kept}]
        groups.append(smaller)
    options = {sid: v for sid, v in data.get('section_pattern_options', {}).items() if sid not in removed}
    report = [
        dict(
            course_code=key[0],
            room_requirement=key[2],
            weekly_minutes=key[3],
            students=students,
            smallest_room=smallest[key],
        )
        for key, students in sorted(closed.items())
    ]
    for row in report:
        print(
            f'Closed course {row["course_code"]} ({row["room_requirement"]}): {row["students"]} students '
            f'fill under {fill:.0%} of the smallest room ({row["smallest_room"]} seats).'
        )
    return dict(
        data, sections=sections, groups=groups, section_pattern_options=options, closed_courses=report
    )


def all_supervision(data: Data, result: Result | None = None) -> list[Supervision]:
    """Hand-written rows from the input plus the rows chosen for this run."""
    return list(data.get('supervision', [])) + list((result or {}).get('supervision', []))


def with_result_supervision(data: Data, result: Result | None) -> Data:
    """The input as reports and checks see it once this run's supervisors are added."""
    if not (result or {}).get('supervision'):
        return data
    return dict(data, supervision=all_supervision(data, result))


def course_majors(data: Data) -> dict[str, str]:
    """Eligibility from degree plans, including major electives, not enrollment."""
    by_course = defaultdict(dict)
    names = data.get('enrollment_generation', {}).get('program_names', {})
    order = {program: index for index, program in enumerate(('SE', 'CS', 'AI', 'CYBER', 'CIS'))}
    for record in data.get('course_catalog_scope', {}).get('records', []):
        program = record['program_id']
        by_course[record['course_code']][program] = record.get('program_name', names.get(program, program))
    return {
        code: 'all'
        if set(programs) == set(order)
        else '، '.join(programs[p] for p in sorted(programs, key=lambda p: (order.get(p, 99), p)))
        for code, programs in by_course.items()
    }
