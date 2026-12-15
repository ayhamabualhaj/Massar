"""Attach the editable teacher settings to every teaching section."""

import copy

from college_optimizer.core.shared.errors import need
from college_optimizer.core.shared.validation import prepare
from college_optimizer.core.shared.weekdays import sunday_input
from college_optimizer.models.records import Data


def with_teachers(data: Data, staff: dict) -> Data:
    """Enable teacher constraints using the active teachers and their qualified courses.

    A course that is not a faculty course may be taught by any active teacher; such courses
    are listed in the result.
    """
    output = copy.deepcopy(sunday_input(data))
    active = sorted(t['id'] for t in staff['teachers'])
    need(bool(active), 'No active teachers.')
    any_teacher = set()
    unrestricted = set(staff.get('unrestricted_courses', []))
    for section in output['sections']:
        code = section['course_code']
        qualified = sorted(staff['qualifications'].get(code, []))
        need(
            qualified or code not in staff['qualifications'],
            f'{code}: no active teacher selected. Check the courses list in massar_input/data/teachers.json.',
        )
        if not qualified:
            qualified = active
        if code not in staff['qualifications'] or code in unrestricted:
            any_teacher.add(code)
        section.update(teacher_ids=qualified)
    output.update(
        teachers_enabled=True,
        teachers=copy.deepcopy(staff['teachers']),
        teacher_extra_after_base=staff.get('extra_after_base', True),
        teacher_extra_shared_evenly=staff.get('shared_evenly', True),
        teacher_assignment=dict(
            source=staff['source'],
            active_teachers=len(active),
            courses_any_teacher=sorted(any_teacher),
            basis='Qualifications and limits are editable settings, not verified department assignments.',
        ),
    )
    prepare(output)
    return output
