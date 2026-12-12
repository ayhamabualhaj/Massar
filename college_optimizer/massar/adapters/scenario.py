"""Prepare the scheduling input and retain the source data needed for reporting."""

import json
from dataclasses import dataclass
from pathlib import Path

from massar.adapters import inputs
from massar.config.project_data import read_data
from massar.config.settings import (
    apply_major_totals,
    apply_room_inventory,
    apply_student_counts,
    intake_counts,
    read_intakes,
    read_major_totals,
    read_rules,
)
from massar.core.demand.enrollment import with_intake_enrollments
from massar.core.demand.estimated_meetings import with_estimated_meetings
from massar.core.demand.external_courses import with_external_courses
from massar.core.demand.requests import with_course_requests
from massar.core.demand.room_free import with_room_free_activities
from massar.core.demand.student_groups import with_plan_groups
from massar.core.demand.supervision import check_project_supervisors
from massar.core.demand.teachers import with_teachers
from massar.core.errors import need
from massar.core.operations import CONTROL_FIELDS, apply_controls
from massar.core.sections import close_small_courses, with_course_rooms
from massar.core.weekdays import sunday_input


@dataclass
class Scenario:
    """Keep solver input and the reference data used to explain the results together."""

    data: dict
    reference: dict
    historical_reference: dict
    curriculum: dict | None
    demand_source: str


class ScenarioOptionError(ValueError):
    """The selected scheduling mode is incompatible with the input."""


def _read_json(path):
    """Load a saved JSON document as Python data."""
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except ValueError as error:
        raise ScenarioOptionError(f'{path}: {error}') from error


def _apply_course_requirements(reference, curriculum, meeting_codes, room_free_codes, external):
    """Add the meeting and room rules for courses with special teaching arrangements."""
    if meeting_codes:
        reference = with_estimated_meetings(
            reference, curriculum, meeting_codes, inputs.course_kinds(), read_data('meeting_patterns.json')
        )
    if room_free_codes:
        reference = with_room_free_activities(reference, curriculum, room_free_codes, inputs.course_kinds())
    if external.get('enabled'):
        reference = with_external_courses(reference, external, inputs.external_settings())
    return reference


def _teaching_reference(historical, curriculum, forecast, rooms):
    """Build the list of enabled sections with the rooms and meeting patterns they can use."""
    reference = apply_room_inventory(historical, rooms)
    enabled = set(forecast['enabled_course_codes'])
    reference = _apply_course_requirements(
        reference,
        curriculum,
        [code for code in (forecast.get('estimated_meeting_courses') or []) if code in enabled],
        [code for code in (forecast.get('room_free_course_codes') or []) if code in enabled],
        forecast.get('external_courses', {}),
    )
    reference['sections'] = [s for s in reference['sections'] if s['course_code'] in enabled]
    reference['course_catalog_scope'] = {
        'records': [
            r
            for r in curriculum['records']
            if r['category'] in ('كلية إجباري', 'تخصص إجباري', 'تخصص اختياري')
        ]
    }
    return reference


def _project_intakes(root, data, reference, curriculum):
    """Distribute each major's students across cohorts and estimate their course enrollments."""
    forecast = data['enrollment_generation']
    names = forecast['program_names']
    totals = read_major_totals(root / 'settings', names)
    source = read_intakes(root / forecast['intake_source'])
    counts = apply_major_totals(intake_counts(source, names), totals)
    intakes = apply_student_counts(source, counts, names)
    forecast = dict(
        forecast,
        major_student_totals=totals,
        major_student_totals_source='settings/major_students.csv',
    )
    data = with_intake_enrollments(
        reference, curriculum, intakes, policy=forecast, cached_projection=data.get('enrollment_projection')
    )

    # A second projection can use meeting patterns inferred from the first pass.
    if forecast.get('estimate_missing_profile_meetings'):
        projection = data['enrollment_projection']
        missing = {code for cohort in projection['cohorts'] for code in cohort['unavailable_courses']}
        if missing:
            forecast = dict(data['enrollment_generation'])
            courses = sorted(set(forecast.get('estimated_meeting_courses', [])) | missing)
            forecast['estimated_meeting_courses'] = courses
            reference = _apply_course_requirements(
                reference,
                curriculum,
                courses,
                forecast.get('room_free_course_codes', []),
                forecast.get('external_courses', {}),
            )
            data = with_intake_enrollments(
                reference, curriculum, intakes, policy=forecast, cached_projection=projection
            )
    return data, reference


def _load_input(root, input_path):
    """Read the scheduling input and split off its department controls and forecast settings.

    The default input takes its controls from settings/operations.json if that file exists
    (pinned sections, course caps, travel times, teacher preferences), its forecast from
    data/forecast.json, the current term from settings/rules.csv and the course kinds from
    massar_input/data/courses.json; a standalone section list carries its own.
    """
    data = _read_json(input_path or root / 'data/massar_data_v2.json')
    if not isinstance(data, dict):
        raise ScenarioOptionError('Scheduling input must be a JSON object.')
    data = sunday_input(data)
    if input_path is not None:
        controls = {key: data.pop(key) for key in CONTROL_FIELDS if key in data}
        return data, controls, data.get('enrollment_generation', {})
    operations = root / 'settings/operations.json'
    controls = _read_json(operations) if operations.exists() else {}
    forecast = _read_json(root / 'data/forecast.json')
    rules = read_rules(root / 'settings')
    for key in ('current_year', 'current_semester'):
        need(key in rules, f'{root / "settings/rules.csv"}: {key} is missing.')
        forecast[key] = rules[key]
    # A section must hold at least this share of its room's seats, or it is not opened.
    forecast['minimum_section_fill'] = rules['minimum_section_fill_percent'] / 100
    forecast['students_may_miss_courses'] = rules['students_may_miss_courses']
    forecast['sections_may_have_no_teacher'] = rules['sections_may_have_no_teacher']
    # A course is not opened when its students fill less than this share of its smallest room.
    forecast['minimum_course_fill'] = rules['minimum_course_fill_percent'] / 100
    kinds = inputs.course_kinds()
    forecast['field_training_course_codes'] = sorted(
        c for c, kind in kinds.items() if kind == 'field_training'
    )
    forecast['room_free_course_codes'] = sorted(
        c for c, kind in kinds.items() if kind in ('field_training', 'graduation_project')
    )
    data['enrollment_generation'] = forecast
    return data, controls, forecast


def _with_plan_groups(root, data):
    """Infer student groups from the degree plans when a section list asks for it."""
    policy = data.get('group_generation', {})
    if not policy.get('enabled'):
        data.pop('group_inference', None)
        return data, None
    curriculum = inputs.curriculum()
    data = with_plan_groups(data, curriculum)
    report = data['group_inference']
    print(
        f'Plan-derived groups: {report["group_count"]}; '
        f'modeled course enrollments: {report["modeled_course_enrollments"]}/'
        f'{report["total_course_enrollments"]}'
    )
    return data, curriculum


def _with_department_staff(root, data, forecast, curriculum, use_department):
    """Apply the minimum section fill and the department's teachers to generated demand."""
    fill = forecast.get('minimum_section_fill', 0)
    if fill:
        data['minimum_section_fill'] = fill
    if forecast.get('students_may_miss_courses'):
        # A course that cannot fit a student's week is taken outside the college or later.
        data['students_may_miss_courses'] = True
    if forecast.get('sections_may_have_no_teacher'):
        # A section no teacher can take is published without one (غير مسند).
        data['sections_may_have_no_teacher'] = True
    if not use_department:
        return data
    staff = inputs.teachers(read_rules(root / 'settings'))
    data = with_teachers(data, staff)
    print(
        f'Teachers: {len(staff["teachers"])} active; '
        f'{len(data["teacher_assignment"]["courses_any_teacher"])} courses open to any teacher.'
    )
    return data


def prepare_scenario(
    root: Path,
    input_path: Path | None = None,
    requests_path: Path | None = None,
    *,
    fixed_sections: bool = False,
) -> Scenario:
    """Build the solver input from a section list, course requests, or an intake forecast.

    The demand source is one of three:
    - ``intake_forecast`` (the default): student numbers per major, projected through the degree plans;
    - ``supplied_course_requests`` (``requests_path``): explicit student course bundles;
    - ``section_counts`` (``input_path`` without a forecast): the input's own section list.
    """
    data, controls, forecast = _load_input(root, input_path)
    # An explicit section list supplies its own room inventory and capacities.
    if input_path is None or forecast.get('enabled'):
        rooms = inputs.room_inventory()
        data = apply_room_inventory(data, rooms)
    reference = historical = data
    curriculum = None

    if forecast.get('enabled'):
        if fixed_sections:
            raise ScenarioOptionError(
                '--fixed-sections requires a fixed section input, not an intake-demand snapshot.'
            )
        curriculum = inputs.curriculum()
        switches = inputs.course_switches()
        forecast = dict(forecast, enabled_course_codes=sorted(code for code in switches if switches[code]))
        data['enrollment_generation'] = forecast
        historical = sunday_input(_read_json(root / forecast['reference_source']))
        reference = _teaching_reference(historical, curriculum, forecast, rooms)

    if requests_path:
        source = 'supplied_course_requests'
        data = with_course_requests(reference, _read_json(requests_path))
        # The search settings in data/forecast.json apply to supplied requests too.
        for key in ('solver_workers', 'solver_route_limit'):
            if key in forecast:
                data.setdefault(key, forecast[key])
        print('Demand source: supplied course requests.')
    elif forecast.get('enabled'):
        source = 'intake_forecast'
        data, reference = _project_intakes(root, data, reference, curriculum)
        print(
            f'Estimated students: {data["enrollment_projection"]["estimated_students"]}; '
            f'cohort groups: {len(data["groups"])}'
        )
    else:
        source = 'section_counts'

    if source != 'intake_forecast':
        data, plan_curriculum = _with_plan_groups(root, data)
        curriculum = plan_curriculum or curriculum
    # Planning rules and teachers apply to generated demand (intake forecast or course requests).
    if source != 'section_counts':
        use_department = input_path is None or forecast.get('enabled') or not data['teachers_enabled']
        data = _with_department_staff(root, data, forecast, curriculum, use_department)
        if input_path is None or forecast.get('enabled'):
            # Like the room capacities: the settings apply unless a section list brings its own.
            data = with_course_rooms(data, inputs.course_rooms())
        data = close_small_courses(data, forecast.get('minimum_course_fill', 0))
    apply_controls(data, controls, fixed_sections)
    check_project_supervisors(data)
    return Scenario(data, reference, historical, curriculum, source)
