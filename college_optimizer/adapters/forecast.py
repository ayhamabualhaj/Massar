"""Forecast mode: course demand projected from the number of students in each major.

Used when ``demand_source`` in ``massar_data/input/rules.json`` is ``forecast``. Everything
the forecast needs and nothing else uses is kept apart, so the mode can be removed by
deleting it and the two forecast branches, in :mod:`college_optimizer.adapters.scenario`
(``elif fresh:``) and :mod:`college_optimizer.adapters.runs` (``if scenario.demand_source == 'intake_forecast':``):

- this module (its files and the projection steps), ``forecast_reports.py`` and
  ``forecast_groups.py`` (its reports);
- ``core/forecast/`` (the study plans, cohorts and intake arithmetic);
- ``tests/forecast/``;
- ``data/forecast/``: ``forecast.json`` (the method), ``study_plans.json`` (saved study plans
  and paths, reused while the degree plans are unchanged) and ``intakes.csv`` (past
  admissions per major, the weights for spreading each major's total over its cohorts).

The forecast also reads ``massar_data/input/major_students.json`` (students per major).
"""

import csv
from pathlib import Path

from college_optimizer.adapters import inputs
from college_optimizer.adapters.project_data import DATA, ROOT, read_json
from college_optimizer.adapters.reference import add_course_requirements
from college_optimizer.core.forecast.enrollment import with_intake_enrollments
from college_optimizer.core.forecast.intakes import apply_major_totals, apply_student_counts, intake_counts
from college_optimizer.core.shared.errors import need

FORECAST = DATA / 'forecast'


def method() -> dict:
    """``data/forecast/forecast.json``: how demand is projected from the students per major."""
    return read_json(FORECAST / 'forecast.json')


def study_plans() -> dict:
    """``data/forecast/study_plans.json``: each major's saved study plan and its study paths.

    The forecast reuses them while the degree plans they were built from are unchanged
    (``plan_fingerprint``, ``study_path_fingerprint``). Building them again takes minutes
    and gives slightly different paths and demand.
    """
    return read_json(FORECAST / 'study_plans.json')


def read_intakes(path: Path) -> list[dict[str, str]]:
    """Read the admission counts for each major and semester from an intake CSV."""
    with open(path, encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def policy(shared: dict, rules: dict) -> dict:
    """The forecast settings saved with its input (``enrollment_generation``).

    The method from ``forecast.json``, the shared settings and the college rules the run used.
    ``enabled`` marks the input as forecast demand, so ``--input`` projects it again.
    """
    return dict(
        method(),
        **shared,
        enabled=True,
        current_year=rules['current_year'],
        current_semester=rules['current_semester'],
        # A section must hold at least this share of its room's seats, or it is not opened.
        minimum_section_fill=rules['minimum_section_fill_percent'] / 100,
        students_may_miss_courses=rules['students_may_miss_courses'],
        sections_may_have_no_teacher=rules['sections_may_have_no_teacher'],
        # A course is not opened when its students fill less than this share of its smallest room.
        minimum_course_fill=rules['minimum_course_fill_percent'] / 100,
    )


def forecast_demand(reference, curriculum, policy, cached_projection):
    """Spread each major's students over its cohorts and estimate their course enrollments.

    Returns the solver input and the reference, which gains estimated meeting times for
    courses the first projection could not place (``estimate_missing_profile_meetings``).
    """
    names = policy['program_names']
    totals = inputs.major_totals()
    need(
        set(totals) == set(names),
        f'massar_data/input/major_students.json covers {sorted(totals)}, but data/forecast/forecast.json '
        f'names the majors {sorted(names)}.',
    )
    source = read_intakes(ROOT / policy['intake_source'])
    counts = apply_major_totals(intake_counts(source, names), totals)
    intakes = apply_student_counts(source, counts, names)
    policy = dict(
        policy,
        major_student_totals=totals,
        major_student_totals_source='massar_data/input/major_students.json',
    )
    data = with_intake_enrollments(
        reference, curriculum, intakes, policy=policy, cached_projection=cached_projection
    )

    # A second projection can use meeting patterns inferred from the first pass.
    if policy.get('estimate_missing_profile_meetings'):
        projection = data['enrollment_projection']
        missing = {code for cohort in projection['cohorts'] for code in cohort['unavailable_courses']}
        if missing:
            policy = dict(data['enrollment_generation'])
            courses = sorted(set(policy.get('estimated_meeting_courses', [])) | missing)
            policy['estimated_meeting_courses'] = courses
            reference = add_course_requirements(
                reference, curriculum, courses, policy.get('room_free_course_codes', [])
            )
            data = with_intake_enrollments(
                reference, curriculum, intakes, policy=policy, cached_projection=projection
            )
    print(
        f'Estimated students: {data["enrollment_projection"]["estimated_students"]}; cohort groups: {len(data["groups"])}'
    )
    return data, reference
