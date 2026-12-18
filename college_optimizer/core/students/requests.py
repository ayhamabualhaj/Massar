"""Build scheduling demand directly from registration/request bundles.

A row represents one student (students=1), or an estimated batch with the
same requested courses. Course codes remain strings, including leading zeros.

A few courses were taught in more than one teaching pool. When the pools differ only in room
type (a lecture hall or a computer lab), requests that do not name a pool are shared out by the
reference's student numbers. Pools that differ in delivery (online
or in person) must be named with ``pool_source_ids``: that is the student's choice.
"""

import copy
from collections import Counter, defaultdict

from college_optimizer.core.shared.errors import need, whole
from college_optimizer.core.shared.sections import activity_type, section_pool
from college_optimizer.core.shared.setup.room_free import allocate_room_free_activity
from college_optimizer.core.shared.validation import index_records, prepare
from college_optimizer.models.constants import FIELD_TRAINING, SCHEDULED, SUPPLIED_COURSE_REQUESTS
from college_optimizer.models.records import CourseRequest, Data, Section


def _room_shares(
    indexed: dict[str, CourseRequest], pools: dict[tuple, list[Section]]
) -> dict[str, dict[str, tuple]]:
    """Place whole requests in a course's room pools so each pool keeps its reference share.

    Applies to courses whose pools all have the same delivery, for requests that do not name a
    pool. Requests are placed in id order, each in the pool furthest below its share.
    """
    by_course = defaultdict(list)
    for key in pools:
        by_course[key[0]].append(key)
    shared = {
        c: sorted(keys) for c, keys in by_course.items() if len(keys) > 1 and len({k[1] for k in keys}) == 1
    }
    placed = [
        (rid, code, request['students'])
        for rid, request in sorted(indexed.items())
        if whole(request.get('students'), 1, 100000) and isinstance(request.get('course_codes'), list)
        for code in request['course_codes']
        if code in shared and code not in (request.get('pool_source_ids') or {})
    ]
    totals = Counter()
    for _, code, students in placed:
        totals[code] += students
    weight = {
        key: sum(s.get('students', 0) for s in pools[key]) or 1 for keys in shared.values() for key in keys
    }
    assigned = Counter()
    choices = defaultdict(dict)
    for rid, code, students in placed:
        keys = shared[code]
        total = sum(weight[k] for k in keys)
        key = min(keys, key=lambda k: (assigned[k] - totals[code] * weight[k] / total, k))
        assigned[key] += students
        choices[rid][code] = key
    return choices


def with_course_requests(reference: Data, requests: list[CourseRequest]) -> Data:
    """Turn registration bundles into course totals and groups that need to attend together."""
    output = copy.deepcopy(reference)
    for key in ('group_inference', 'enrollment_projection'):
        output.pop(key, None)
    output['groups'] = []
    prepare(output)
    indexed = index_records(requests, 'course requests')
    need(bool(indexed), 'No course requests supplied.')
    sources = {s['id']: s for s in reference['sections'] if s['status'] == SCHEDULED}
    activities = {s['course_code']: s for s in reference['sections'] if s.get('room_free_activity')}
    activity_demand = defaultdict(int)
    pools = defaultdict(list)
    for section in sources.values():
        pools[section_pool(section, reference['patterns'])].append(section)
    demand = defaultdict(int)
    bundles = {}
    clash_weights = Counter()  # (course, course) -> students who want both
    rooms = _room_shares(indexed, pools)
    for rid, request in indexed.items():
        need(whole(request.get('students'), 1, 100000), f'{rid}: invalid student count.')
        codes = request.get('course_codes')
        need(
            isinstance(codes, list)
            and codes
            and all(isinstance(c, str) for c in codes)
            and len(set(codes)) == len(codes),
            f'{rid}: course_codes must be unique strings.',
        )
        need(
            len(codes) == 1
            or not any(activity_type(activities[c]) == FIELD_TRAINING for c in codes if c in activities),
            f'{rid}: field training must be taken alone.',
        )
        mapping = request.get('pool_source_ids', {})
        need(isinstance(mapping, dict) and set(mapping) <= set(codes), f'{rid}: invalid pool mapping.')
        selected = []
        for code in codes:
            if code in activities:
                need(code not in mapping, f'{rid}: room-free activity {code} has no teaching pool.')
                activity_demand[code] += request['students']
                continue
            options = [key for key in pools if key[0] == code]
            if code in mapping:
                sid = mapping[code]
                need(
                    isinstance(sid, str) and sid in sources and sources[sid]['course_code'] == code,
                    f'{rid}: invalid source pool for {code}.',
                )
                options = [section_pool(sources[sid], reference['patterns'])]
            elif code in rooms.get(rid, {}):
                options = [rooms[rid][code]]
            need(
                len(options) == 1,
                f'{rid}: {code} has no unique teaching pool; supply pool_source_ids or correct the course code.',
            )
            selected.append(options[0])
            demand[options[0]] += request['students']
        bundles[rid] = selected
        # Optional: course pairs, each in another request, that share students.
        for pair in request.get('avoid_clash_with', []):
            need(
                isinstance(pair, dict)
                and isinstance(pair.get('course_codes'), list)
                and len(set(pair['course_codes'])) == 2
                and all(isinstance(c, str) for c in pair['course_codes'])
                and whole(pair.get('students'), 1, 100000),
                f'{rid}: each avoid_clash_with entry needs two course_codes and a student count.',
            )
            clash_weights[tuple(sorted(pair['course_codes']))] += pair['students']
    seeds = {}
    options = {}
    for i, (key, count) in enumerate(sorted(demand.items()), 1):
        templates = pools[key]
        seed = copy.deepcopy(templates[0])
        seed.update(
            id=f'{key[0]}_request_{i}',
            students=count,
            unmodeled_student_count=0,
            enrollment_status=SUPPLIED_COURSE_REQUESTS,
            assumptions=[
                'Enrollment from supplied course-request bundles; room and time assumptions remain those of the reference.'
            ],
        )
        if reference['teachers_enabled']:
            seed['teacher_ids'] = sorted({tid for s in templates for tid in s['teacher_ids']})
        seeds[key] = seed
        options[seed['id']] = sorted(
            {
                pid
                for s in templates
                for pid in [s['pattern_id'], *reference.get('section_pattern_options', {}).get(s['id'], [])]
            }
        )
    need(
        bool(seeds),
        'Course requests must include at least one course with meeting times; room-free-only scheduling is not supported.',
    )
    room_free = []
    for code, count in sorted(activity_demand.items()):
        for section in allocate_room_free_activity(activities[code], count):
            section['enrollment_status'] = SUPPLIED_COURSE_REQUESTS
            room_free.append(section)
    output.update(
        sections=list(seeds.values()) + room_free,
        section_pattern_options=options,
        groups=[
            dict(
                id=rid,
                students=indexed[rid]['students'],
                course_codes=indexed[rid]['course_codes'],
                section_ids=[seeds[key]['id'] for key in keys],
                splittable=True,
                status=SUPPLIED_COURSE_REQUESTS,
            )
            for rid, keys in bundles.items()
            if keys
        ],
        # Pairs of courses in different requests that share students: the compact search
        # keeps them at different times where it can (see slot_planning).
        course_clash_weights=[
            dict(course_codes=list(pair), students=count) for pair, count in sorted(clash_weights.items())
        ],
        request_provenance={
            'source': SUPPLIED_COURSE_REQUESTS,
            'request_bundles': len(indexed),
            # Not a headcount: a student whose courses are split over several requests (the
            # student planner requests non-core courses one by one) is counted in each of them.
            'students_summed_over_requests': sum(r['students'] for r in indexed.values()),
            'course_registrations': sum(demand.values()) + sum(activity_demand.values()),
            'timed_course_registrations': sum(demand.values()),
            'room_free_course_registrations': sum(activity_demand.values()),
            'room_free_only_students': sum(
                indexed[rid]['students'] for rid, keys in bundles.items() if not keys
            ),
        },
    )
    output['activity_registrations'] = {
        rid: [c for c in request['course_codes'] if c in activities]
        for rid, request in indexed.items()
        if any(c in activities for c in request['course_codes'])
    }
    expected = defaultdict(int)
    actual = defaultdict(int)
    for request in requests:
        for code in request['course_codes']:
            expected[code] += request['students']
    for section in output['sections']:
        actual[section['course_code']] += section['students']
    need(actual == expected, 'Section and activity enrollment differs from imported requests.')
    requested_codes = {code for request in indexed.values() for code in request['course_codes']}
    if 'estimated_meeting_patterns' in output:
        output['estimated_meeting_patterns'] = [
            row for row in output['estimated_meeting_patterns'] if row['course_code'] in requested_codes
        ]
    if 'room_free_course_codes' in output:
        output['room_free_course_codes'] = sorted(activity_demand)
    prepare(output)
    return output
