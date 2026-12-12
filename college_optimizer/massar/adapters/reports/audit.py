"""Keep mathematical feasibility separate from input-data completeness."""

import csv
import json
import math
from collections import defaultdict
from pathlib import Path

from massar.core.sections import planned_data, section_pool
from massar.core.validation import prepare
from massar.models.records import Data, Result


def data_quality(data):
    """Identify assumptions in the input that affect how to interpret the timetable."""
    projection = data.get('enrollment_projection', {})
    issues = []

    def issue(code, count, message):
        """Record a data quality issue only when it affects at least one item."""
        if count:
            issues.append(dict(code=code, count=count, message=message))

    issue(
        'unverified_room_capacities',
        sum(r.get('capacity_status') != 'verified' for r in data['rooms']),
        'Room capacities are assumed or unverified; capacity conclusions are scenario estimates.',
    )
    issue(
        'unverified_external_room_inventory',
        sum(
            r.get('location') == 'outside_it' and r.get('inventory_status') != 'verified'
            for r in data['rooms']
        ),
        'External rooms are estimated placeholders; actual outside-room inventory and fixed meeting times have not been supplied.',
    )
    issue(
        'teachers_not_modeled',
        int(not data['teachers_enabled']),
        'Instructor assignments and availability are not protected in this scenario.',
    )
    issue(
        'inferred_room_requirements',
        sum(
            any('Room requirement inferred' in a for a in s.get('assumptions', []))
            for s in data['sections']
            if s['status'] == 'scheduled' and s.get('room_requirement_status') != 'user_confirmed'
        ),
        'Equipment requirements inferred from historical room placement need verification; a past lab placement does not prove a mandatory lab requirement.',
    )
    staffing = data.get('teacher_assignment') or {}
    issue(
        'teacher_settings_unverified',
        staffing.get('active_teachers', 0) if not data.get('verification', {}).get('staff') else 0,
        'Teacher qualifications come from one past semester and weekly limits are editable defaults; verify massar_input/data/teachers.json.',
    )
    issue(
        'courses_open_to_any_teacher',
        len(
            set(staffing.get('courses_any_teacher', [])) - set(data.get('approved_unrestricted_courses', []))
        ),
        "These courses are not in any teacher's courses in massar_input/data/teachers.json, so any active teacher may be assigned.",
    )
    issue(
        'estimated_meeting_patterns',
        len(data.get('estimated_meeting_patterns', [])),
        'Weekly contact patterns are approved estimates, not verified university teaching hours.',
    )
    issue(
        'estimated_course_demand',
        int(bool(projection)),
        'Admissions and an inferred study plan are not actual course registrations.',
    )
    issue(
        'unknown_course_demand',
        sum(r['students'] is None for r in projection.get('course_coverage', [])),
        'Reference course codes without an exact curriculum match have unknown demand.',
    )
    issue(
        'missing_planned_course_registrations',
        sum(c['students'] * len(c['unavailable_courses']) for c in projection.get('cohorts', [])),
        'These planned student-course registrations have no offered teaching template and are not scheduled.',
    )
    issue(
        'students_without_offered_courses',
        projection.get('estimated_students', 0) - projection.get('represented_students', 0),
        'These students remain in the population forecast but have no modeled offered courses this term.',
    )
    issue(
        'unknown_second_semester_intakes',
        len(projection.get('excluded_unknown_second_semester_intakes', [])),
        'Second-semester admissions are unknown and excluded from the estimate.',
    )
    return dict(
        operational_readiness='not_certified',
        issues=issues,
        user_confirmed_computer_courses=len(
            {
                s['course_code']
                for s in data['sections']
                if s.get('room_requirement') == 'computers'
                and s.get('room_requirement_status') == 'user_confirmed'
            }
        ),
        note='A valid solver result certifies modeled hard constraints only; this audit does not certify a university timetable.',
    )


def write_audit_reports(data, reference, result, directory):
    """Save input quality issues and compare planned sections with the teaching reference."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)

    def write(name, headers, rows):
        """Write one report with its column headings and data rows."""
        with (directory / name).open('w', encoding='utf-8-sig', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow(headers)
            writer.writerows(rows)

    audit = data_quality(data)
    write(
        'data_quality_issues.csv',
        ['issue', 'count', 'explanation'],
        [[i['code'], i['count'], i['message']] for i in audit['issues']],
    )
    write(
        'room_capacity_inventory.csv',
        ['room_id', 'room_name', 'type', 'capacity', 'capacity_status'],
        [
            [r['id'], r['name_ar'], r['type'], r['capacity'], r.get('capacity_status', 'unverified')]
            for r in data['rooms']
        ],
    )
    write(
        'course_room_requirements.csv',
        ['course_code', 'course_name', 'room_requirement', 'evidence_status', 'evidence'],
        [
            [
                s['course_code'],
                s['name_ar'],
                s['room_requirement'],
                s.get('room_requirement_status', 'unverified'),
                s.get('room_requirement_evidence', '; '.join(s.get('assumptions', []))),
            ]
            for s in data['sections']
            if s['status'] == 'scheduled'
        ],
    )
    real = defaultdict(list)
    demand = defaultdict(int)
    for s in reference['sections']:
        if s['status'] == 'scheduled' and s.get('meeting_pattern_status') != 'estimated_user_approved':
            real[section_pool(s, reference['patterns'])].append(s)
    for s in data['sections']:
        if s['status'] == 'scheduled':
            demand[section_pool(s, data['patterns'])] += s['students']
    known = {
        r['course_code']: r['students']
        for r in data.get('enrollment_projection', {}).get('course_coverage', [])
    }
    rows = []
    for key in sorted(real.keys() | demand.keys()):
        count = len(real[key])
        caps = [r['capacity'] for r in data['rooms'] if r['type'] in data['compatibility'][key[2]]]
        maximum = None if key[1] == 'online' else max(caps, default=0)
        students = demand.get(key, 0) if key in demand or known.get(key[0]) is not None else None
        lower = (
            (math.ceil(students / maximum) if maximum else 1 if maximum is None else None)
            if students
            else 0
            if students == 0
            else None
        )
        rows.append(
            [
                *key,
                count,
                students if students is not None else 'unknown',
                maximum if maximum is not None else 'unlimited',
                count * maximum if maximum is not None else 'unlimited',
                lower if lower is not None else 'unknown',
                max(0, lower - count) if lower is not None else 'unknown',
                'scenario estimate; reference section counts do not establish actual enrollment',
            ]
        )
    write(
        'real_section_comparison.csv',
        [
            'course_code',
            'delivery',
            'room_requirement',
            'weekly_minutes',
            'real_teaching_sections',
            'projected_students',
            'maximum_compatible_room_capacity',
            'reference_seat_upper_bound',
            'capacity_section_lower_bound',
            'additional_sections_lower_bound',
            'basis',
        ],
        rows,
    )
    missing = [
        [c['id'], c['program_id'], c['students'], code]
        for c in data.get('enrollment_projection', {}).get('cohorts', [])
        for code in c['unavailable_courses']
    ]
    write(
        'missing_planned_courses.csv',
        ['cohort_id', 'program_id', 'estimated_students', 'course_code'],
        missing,
    )
    audit.update(
        solver_status=result['status'],
        has_valid_modeled_timetable=result['has_solution'],
        required_sections_lower_bound=result.get('required_sections_lower_bound'),
    )
    (directory / 'audit_summary.json').write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + '\n', encoding='utf-8'
    )
    return audit


def official_issues(data: Data, result: Result) -> list[str]:
    """Check the evidence and operational coverage required for an official release."""
    ctx = prepare(planned_data(data, result))
    issues = [i['code'] for i in data_quality(data)['issues']]
    verified = data.get('verification', {})
    for item in ('registrations', 'staff', 'room_requirements', 'meeting_patterns', 'travel', 'class_sizes'):
        if verified.get(item) is not True:
            issues.append(f'missing verification: {item}')
    seats = defaultdict(int)
    for group in ctx['groups'].values():
        for eid in group['event_ids']:
            seats[eid] += group['students']
    for eid, event in ctx['events'].items():
        if seats[eid] != event['students']:
            issues.append(f'{eid}: incomplete registration coverage')
        if event.get('teaching_location') == 'outside_it' and not data.get('course_rules', {}).get(
            event['course_code'], {}
        ).get('external_fixed'):
            issues.append(f'{eid}: external placement is not fixed')
    supervised = {r['section_id'] for r in data.get('supervision', [])}
    for section in data['sections']:
        if section.get('room_free_activity') and section.get('students') and section['id'] not in supervised:
            issues.append(f'{section["id"]}: missing supervision')
    return issues
