"""Field training and graduation projects retain enrollment but reserve no room."""

import copy

from college_optimizer.core.shared.errors import need
from college_optimizer.core.shared.sections import PROJECT_GROUP_SIZE, is_graduation_project
from college_optimizer.core.shared.validation import prepare
from college_optimizer.models.constants import FIELD_TRAINING, GRADUATION_PROJECT, NO_MEETING_DAYS
from college_optimizer.models.records import Data, Section


def project_group_sizes(students: int) -> list[int]:
    """Split project students into the fewest teams of at most five, sizes within one."""
    count = max(1, -(-students // PROJECT_GROUP_SIZE))
    base, extra = divmod(students, count)
    return [base + 1] * extra + [base] * (count - extra)


def allocate_room_free_activity(section: Section, students: int) -> list[Section]:
    """Open graduation project teams of at most five students each."""
    need(type(students) is int and students > 0, 'Room-free activity needs positive enrollment.')
    if not is_graduation_project(section):
        return [dict(copy.deepcopy(section), students=students)]
    sizes = project_group_sizes(students)
    result = []
    for number, size in enumerate(sizes, 1):
        group = copy.deepcopy(section)
        group.update(id=f'{section["course_code"]}_room_free_{number}', section_number=number, students=size)
        group.setdefault('assumptions', []).append(
            'Graduation project team of at most five students; team sizes differ by at most one.'
        )
        result.append(group)
    return result


def with_room_free_activities(
    reference: Data, curriculum: Data, codes: list[str], kinds: dict[str, str]
) -> Data:
    """Include projects and field training in enrollment without reserving classroom time.

    ``kinds`` maps a course code to lab, field_training or graduation_project.
    """
    output = copy.deepcopy(reference)
    catalog = {r['course_code']: r for r in curriculum['records']}
    need(isinstance(codes, list) and len(codes) == len(set(codes)), 'Invalid room-free course list.')
    for code in codes:
        need(
            code in catalog and kinds.get(code) in (GRADUATION_PROJECT, FIELD_TRAINING),
            f'{code}: room-free activity must be a project or field-training course.',
        )
    output['sections'] = [s for s in output['sections'] if s['course_code'] not in codes]
    for code in sorted(codes):
        row = catalog[code]
        output['sections'].append(
            dict(
                id=f'{code}_room_free',
                course_code=code,
                name_ar=row['course_name'],
                section_number=1,
                status=NO_MEETING_DAYS,
                students=None,
                room_free_activity=True,
                activity_type=kinds[code],
                room_requirement='none',
                assumptions=[
                    'User-requested room-free project/field training: enrollment and degree credits are retained; no fixed weekly room/time reservations are inferred.'
                ],
            )
        )
    if output.get('estimated_meeting_patterns'):
        output['estimated_meeting_patterns'] = [
            row for row in output['estimated_meeting_patterns'] if row['course_code'] not in codes
        ]
    output['room_free_course_codes'] = list(codes)
    prepare(output)
    return output
