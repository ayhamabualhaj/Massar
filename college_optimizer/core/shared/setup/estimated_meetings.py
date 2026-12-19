"""Explicitly approved contact-time estimates for missing degree-plan courses."""

import copy

from college_optimizer.core.shared.errors import need
from college_optimizer.core.shared.sections import SCHEDULED_CATEGORIES
from college_optimizer.core.shared.validation import prepare
from college_optimizer.core.shared.weekdays import sunday_input
from college_optimizer.models.constants import NO_MEETING_DAYS, SCHEDULED
from college_optimizer.models.records import Data


def with_estimated_meetings(
    reference: Data, curriculum: Data, course_codes: list[str], kinds: dict[str, str], policy: Data
) -> Data:
    """Add approved meeting patterns for courses missing from the teaching reference.

    ``kinds`` maps a course code to lab, field_training or graduation_project (the ``kind`` in
    ``massar_data/input/courses.json``); ``policy`` is ``data/meeting_patterns.json``.
    """
    output = copy.deepcopy(sunday_input(reference))
    records = curriculum['records']
    index = {}
    for row in records:
        if row['category'] in SCHEDULED_CATEGORIES:
            index[row['course_code']] = row
    need(
        isinstance(course_codes, list) and len(course_codes) == len(set(course_codes)),
        'Estimated meeting codes must be a unique list.',
    )
    approved = set(course_codes)
    need(approved <= index.keys(), 'Estimated meetings require exact IT degree-plan codes.')
    existing = {s['course_code'] for s in reference['sections'] if s['status'] == SCHEDULED}
    estimates = [
        copy.deepcopy(r)
        for r in reference.get('estimated_meeting_patterns', [])
        if r['course_code'] in approved
    ]
    # A course previously listed without meeting days now receives approved
    # estimated meetings. Its old nonmeeting placeholders must not duplicate it.
    output['sections'] = [
        s
        for s in output['sections']
        if not (s['course_code'] in approved - existing and s['status'] == NO_MEETING_DAYS)
    ]
    for code in sorted(approved - existing):
        row = index[code]
        credits = row['credit_hours']
        lab = kinds.get(code) == 'lab'
        need(credits in (1, 2, 3), f'{code}: no approved estimate for {credits} credits.')
        need(not lab or credits == 1, f'{code}: only the one-credit lab estimate was approved.')
        if str(credits) in policy['credit_patterns']:
            patterns = policy['credit_patterns'][str(credits)]
            need(
                patterns
                and all(pid in output['patterns'] and output['patterns'][pid]['starts'] for pid in patterns),
                f'{code}: unknown or empty estimate pattern in data/meeting_patterns.json.',
            )
        else:
            patterns = []
            base = policy['single_day_start_pattern']
            need(base in output['patterns'], f'{code}: missing single-day start pattern {base}.')
            for day in policy['single_days']:
                pid = f'ESTIMATED_SINGLE60_D{day}'
                output['patterns'][pid] = dict(
                    days=[day], duration=60, starts=list(output['patterns'][base]['starts'])
                )
                patterns.append(pid)
        requirement = 'computers' if lab else 'lecture'
        for number, pid in enumerate(patterns, 1):
            output['sections'].append(
                dict(
                    id=f'{code}_estimated_template_{number}',
                    course_code=code,
                    name_ar=row['course_name'],
                    section_number=number,
                    status=SCHEDULED,
                    pattern_id=pid,
                    delivery='in_person',
                    room_requirement=requirement,
                    students=1,
                    source_start=output['patterns'][pid]['starts'][0],
                    unmodeled_student_count=1,
                    meeting_pattern_status='estimated_user_approved',
                    assumptions=[
                        f'Estimated contact pattern for a {credits}-credit {"lab" if lab else "lecture"} course from '
                        f'data/meeting_patterns.json ({", ".join(patterns)}). Not an official meeting assignment.',
                        'Template enrollment is a placeholder; the demand (course requests or forecast) replaces it, never adds to it.',
                    ],
                    sources=[
                        dict(
                            file='massar_data/input/programs.json',
                            course_code=code,
                            source_image=row.get('source_image', ''),
                        )
                    ],
                )
            )
        estimates.append(
            dict(
                course_code=code,
                course_name=row['course_name'],
                credits=credits,
                room_requirement=requirement,
                pattern_ids=patterns,
                status='estimated_user_approved',
            )
        )
    output['estimated_meeting_patterns'] = sorted(estimates, key=lambda row: row['course_code'])
    output['groups'] = []
    prepare(output)
    return output
