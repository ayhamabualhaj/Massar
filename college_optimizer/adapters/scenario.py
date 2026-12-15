"""Prepare the scheduling input and retain the source data needed for reporting.

Course demand comes from one of two modes, chosen by ``demand_source`` in
``massar_input/data/rules.json`` (``cli/main.py`` turns ``students`` into a course-requests file):

- students mode (``requests_path``): each student's chosen courses;
- forecast mode (no ``requests_path``): projected from the students per major, see
  :mod:`college_optimizer.adapters.forecast`.

Both start from the same teaching reference (:mod:`college_optimizer.adapters.reference`) and
finish with the same rules, teachers and checks. A saved input (``input_path``) is scheduled
as it is, unless it was built by the forecast: then it is projected again.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from college_optimizer.adapters import forecast, inputs, reference
from college_optimizer.core.shared.demand.student_groups import with_plan_groups
from college_optimizer.core.shared.demand.supervision import check_project_supervisors
from college_optimizer.core.shared.demand.teachers import with_teachers
from college_optimizer.core.shared.sections import close_small_courses, with_course_rooms
from college_optimizer.core.shared.weekdays import sunday_input
from college_optimizer.core.students.requests import with_course_requests


@dataclass
class Scenario:
    """Keep solver input and the reference data used to explain the results together."""

    data: dict
    reference: dict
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


def _read_saved_input(path):
    """A saved scheduling input, such as a run's input_snapshot.json."""
    data = _read_json(path)
    if not isinstance(data, dict):
        raise ScenarioOptionError('Scheduling input must be a JSON object.')
    return sunday_input(data)


def _college_rules(rules):
    """The college rules from ``massar_input/data/rules.json`` that shape the demand, as fractions."""
    return dict(
        minimum_section_fill=rules['minimum_section_fill_percent'] / 100,
        students_may_miss_courses=rules['students_may_miss_courses'],
        sections_may_have_no_teacher=rules['sections_may_have_no_teacher'],
        minimum_course_fill=rules['minimum_course_fill_percent'] / 100,
    )


def _student_demand(teaching, requests_path, shared):
    """Students mode: one request per student course list, on the teaching reference."""
    data = with_course_requests(teaching, _read_json(requests_path))
    # The search settings in data/scheduling.json apply to the course requests.
    for key in ('solver_workers', 'solver_route_limit'):
        if key in shared:
            data.setdefault(key, shared[key])
    print('Demand source: supplied course requests.')
    return data


def _with_plan_groups(data):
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


def _with_college_rules(data, rules):
    """Apply the minimum section fill and the two allowances to generated demand."""
    fill = rules.get('minimum_section_fill', 0)
    if fill:
        data['minimum_section_fill'] = fill
    if rules.get('students_may_miss_courses'):
        # A course that cannot fit a student's week is taken outside the college or later.
        data['students_may_miss_courses'] = True
    if rules.get('sections_may_have_no_teacher'):
        # A section no teacher can take is published without one (غير مسند).
        data['sections_may_have_no_teacher'] = True
    return data


def _with_department_staff(data):
    """Attach the department's teachers to every teaching section."""
    staff = inputs.teachers(inputs.rules())
    data = with_teachers(data, staff)
    print(
        f'Teachers: {len(staff["teachers"])} active; '
        f'{len(data["teacher_assignment"]["courses_any_teacher"])} courses open to any teacher.'
    )
    return data


def prepare_scenario(
    input_path: Path | None = None,
    requests_path: Path | None = None,
    *,
    fixed_sections: bool = False,
) -> Scenario:
    """Build the solver input from course requests, a forecast, or a saved section list.

    The demand source recorded in the result is one of three:
    - ``supplied_course_requests`` (``requests_path``): each student's courses (students mode);
    - ``intake_forecast`` (no ``requests_path``): student numbers per major, projected through
      the degree plans (forecast mode);
    - ``section_counts`` (``input_path`` of a saved input not built by the forecast): its own sections.
    """
    saved = _read_saved_input(input_path) if input_path is not None else None
    recorded = saved.get('enrollment_generation', {}) if saved is not None else {}
    # A fresh run, or a saved forecast input (projected again with the settings saved in it),
    # builds the teaching reference from the current data.
    projected_again = bool(recorded.get('enabled'))
    fresh = saved is None or projected_again
    if fresh and fixed_sections:
        raise ScenarioOptionError('--fixed-sections requires a fixed section input, not an intake-demand snapshot.')
    if saved is None:
        rules = inputs.rules()
        shared, college_rules = reference.settings(), _college_rules(rules)
    else:
        shared = college_rules = recorded
    curriculum = None
    if fresh:
        rooms = inputs.room_inventory()
        curriculum = inputs.curriculum()
        shared = dict(shared, enabled_course_codes=reference.enabled_course_codes())
        teaching = reference.build_reference(shared, curriculum, rooms)
    else:
        teaching = saved

    if requests_path:
        source = 'supplied_course_requests'
        data = _student_demand(teaching, requests_path, shared)
    elif fresh:
        source = 'intake_forecast'
        if projected_again:
            policy, cached = shared, saved.get('enrollment_projection')
        else:
            policy, cached = forecast.policy(shared, rules), forecast.study_plans()
        data, teaching = forecast.forecast_demand(teaching, curriculum, policy, cached)
    else:
        source, data = 'section_counts', saved

    if source != 'intake_forecast':
        data, plan_curriculum = _with_plan_groups(data)
        curriculum = plan_curriculum or curriculum
    # Planning rules and teachers apply to generated demand (forecast or course requests).
    if source != 'section_counts':
        data = _with_college_rules(data, college_rules)
        if fresh or not data['teachers_enabled']:
            data = _with_department_staff(data)
        if fresh:
            # Like the room capacities: the settings apply unless a section list brings its own.
            data = with_course_rooms(data, inputs.course_rooms())
        data = close_small_courses(data, college_rules.get('minimum_course_fill', 0))
    check_project_supervisors(data)
    return Scenario(data, teaching, curriculum, source)
