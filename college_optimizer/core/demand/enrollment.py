"""Turn semester intake scenarios into cohort course demand, without multiplying
one course's enrollment by the entire four-year population.
"""

import copy
import hashlib
import json
import random
from collections import Counter, defaultdict

from ortools.sat.python import cp_model

from college_optimizer.core.budget import configure_search
from college_optimizer.core.demand.room_free import allocate_room_free_activity
from college_optimizer.core.errors import need
from college_optimizer.core.sections import section_pool
from college_optimizer.core.validation import prepare
from college_optimizer.models.records import Data, Record

FRESHMAN_METHOD = 'balanced_prerequisites_v3'
UNIVERSITY_REQUIREMENTS = {'جامعة إجباري', 'جامعة اختياري'}


DEFAULT_POLICY = dict(
    enabled=True,
    reference_source='data/massar_section_templates.json',
    intake_source='extra information/student_numbers/student_expected_number_for_each_semester.csv',
    curriculum_source='massar_input/data/programs.json',
    current_year=2026,
    current_semester=1,
    years=4,
    semesters_per_year=2,
    scheduling_categories=None,
    study_paths_per_program=1,
    first_term_credits=12,
    first_term_university_min=6,
    first_term_university_max=9,
    university_elective_credits=9,
    major_elective_credits=9,
    basket_credit_limit=3,
    plan_semesters=8,
    max_semester_credits=18,
    retain_all_cohorts=True,
    study_plan_method=FRESHMAN_METHOD,
    program_names={
        'SE': 'هندسة البرمجيات',
        'CS': 'علم الحاسوب',
        'AI': 'علم البيانات والذكاء الاصطناعي',
        'CYBER': 'الأمن السيبراني',
        'CIS': 'نظم المعلومات الحاسوبية',
    },
)


def _study_plan(
    records, offered, config, avoid=None, variant=0, required_current_code=None, hint=None, target_terms=None
):
    """Infer one complete semester plan, not an official semester schedule.

    Prerequisites are hard constraints. Balance credit loads first, then prefer
    earlier foundational teaching. Current offerings must not determine parity:
    doing that biases the very enrollment demand we are trying to estimate.
    """
    index = {r['course_code']: r for r in records if r['credit_hours'] > 0}
    need(len(index) == sum(r['credit_hours'] > 0 for r in records), 'Duplicate plan courses.')
    model = cp_model.CpModel()
    slots = {}
    selected = {}
    terms = config['plan_semesters']
    for code, row in index.items():
        selected[code] = model.new_bool_var('selected@' + code)
        slots[code] = [model.new_bool_var(f'{code}@term{s + 1}') for s in range(terms)]
        model.add(sum(slots[code]) == selected[code])
        if 'اختياري' not in row['category']:
            model.add(selected[code] == 1)
    for semester in range(terms):
        model.add(
            sum(index[c]['credit_hours'] * slots[c][semester] for c in index)
            <= config['max_semester_credits']
        )
    if config['study_plan_method'] == FRESHMAN_METHOD:
        # Term one is relative to admission, for both fall and spring entrants.
        model.add(
            sum(r['credit_hours'] * slots[c][0] for c, r in index.items()) == config['first_term_credits']
        )
        university = sum(
            r['credit_hours'] * slots[c][0]
            for c, r in index.items()
            if r['category'] in UNIVERSITY_REQUIREMENTS
        )
        model.add_linear_constraint(
            university, config['first_term_university_min'], config['first_term_university_max']
        )
    for code, row in index.items():
        for requirement in row['requirements']:
            prerequisite = requirement['course_code']
            if prerequisite not in index:
                # Zero-credit placement/remedial requirements are assumed met;
                # no remedial intake rate was supplied.
                continue
            model.add(selected[code] <= selected[prerequisite])
            for semester in range(terms):
                end = semester + int(requirement['concurrent_allowed'])
                model.add(slots[code][semester] <= sum(slots[prerequisite][:end]))
        threshold = row.get('minimum_completed_hours') or 0
        if threshold:
            for semester in range(terms):
                completed = sum(index[c]['credit_hours'] * sum(slots[c][:semester]) for c in index)
                model.add(completed >= threshold).only_enforce_if(slots[code][semester])
    for code in config.get('field_training_course_codes') or []:
        if code in index:
            # Field training occupies a whole semester: no other course that term.
            others = [c for c in index if c != code]
            for semester in range(terms):
                model.add(sum(slots[c][semester] for c in others) == 0).only_enforce_if(slots[code][semester])
    uni = [c for c, r in index.items() if r['category'] == 'جامعة اختياري']
    electives = [c for c, r in index.items() if r['category'] == 'تخصص اختياري']
    if uni:
        model.add(
            sum(index[c]['credit_hours'] * selected[c] for c in uni) == config['university_elective_credits']
        )
        for basket in sorted({index[c]['elective_basket'] for c in uni}):
            model.add(
                sum(
                    index[c]['credit_hours'] * selected[c]
                    for c in uni
                    if index[c]['elective_basket'] == basket
                )
                <= config['basket_credit_limit']
            )
    if electives:
        model.add(
            sum(index[c]['credit_hours'] * selected[c] for c in electives) == config['major_elective_credits']
        )
    # A varied path must differ in every currently represented study semester,
    # not merely shuffle an unrelated future course or rename a group.
    categories = set(config.get('scheduling_categories') or [r['category'] for r in records])
    for previous in avoid or []:
        for term in range(config['current_semester'], terms + 1, 2):
            old = [
                c
                for c, semester in previous.items()
                if semester == term and index[c]['category'] in categories
            ]
            if old:
                model.add(sum(slots[c][term - 1] for c in old) <= len(old) - 1)
    objective = []
    maximum_load = model.new_int_var(0, config['max_semester_credits'], 'maximum_credit_load')
    for semester in range(terms):
        model.add(sum(index[c]['credit_hours'] * slots[c][semester] for c in index) <= maximum_load)
    # This coefficient dominates every possible secondary objective difference.
    objective.append(
        maximum_load * (1 + terms * sum(r['credit_hours'] for r in index.values())) * (1000 if variant else 1)
    )
    rng = random.Random(variant)
    for code, row in index.items():
        for semester, flag in enumerate(slots[code]):
            if variant:
                objective.append(flag * ((semester + 1) * row['credit_hours'] * 100 + rng.randrange(100)))
            else:
                objective.append(flag * (semester + 1) * row['credit_hours'])
    model.minimize(sum(objective))
    if required_current_code:
        need(required_current_code in index, 'Coverage target is not in this program.')
        model.add(selected[required_current_code] == 1)
        if target_terms is not None:
            model.add(sum(slots[required_current_code][term - 1] for term in target_terms) == 1)
        for term in range(config['current_semester'], terms + 1, 2):
            model.add(sum(slots[c][term - 1] for c in index if index[c]['category'] in categories) >= 1)
        if hint:
            for code, flags in slots.items():
                model.add_hint(selected[code], int(code in hint))
                for term, flag in enumerate(flags, 1):
                    model.add_hint(flag, int(hint.get(code) == term))
        # Find a complete valid path; coverage is independent of room capacity.
        model.clear_objective()
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 20 if variant or required_current_code else 5
    solver.parameters.num_workers = 4 if variant or required_current_code else 1
    solver.parameters.random_seed = 0
    configure_search(solver)
    status = solver.solve(model)
    need(
        status in (cp_model.OPTIMAL, cp_model.FEASIBLE),
        f'Cannot construct study path variant {variant}, target {required_current_code} ({solver.status_name(status)}).',
    )
    assignment = {
        code: next(s + 1 for s, flag in enumerate(flags) if solver.boolean_value(flag))
        for code, flags in slots.items()
        if solver.boolean_value(selected[code])
    }
    return assignment, dict(
        status=solver.status_name(status),
        inferred=True,
        method=config['study_plan_method'],
        credits=sum(index[c]['credit_hours'] for c in assignment),
    )


def _allocate(total, weights):
    """Divide a student total by weight while keeping the rounded counts equal to the original total."""
    denominator = sum(weights.values())
    need(denominator > 0, 'Template pool weights must be positive.')
    allocation = {key: total * value // denominator for key, value in weights.items()}
    remainder = total - sum(allocation.values())
    order = sorted(weights, key=lambda key: (-(total * weights[key] % denominator), key))
    for key in order[:remainder]:
        allocation[key] += 1
    return allocation


def _check_study_plan(records, assignment, config):
    """Check that a semester plan follows the degree requirements before using it."""
    config = dict(DEFAULT_POLICY, **config)
    index = {r['course_code']: r for r in records if r['credit_hours'] > 0}
    need(set(assignment) <= index.keys(), 'Cached study plan contains unknown courses.')
    need(
        all(type(s) is int and 1 <= s <= config['plan_semesters'] for s in assignment.values()),
        'Invalid study semester.',
    )
    need(
        all(c in assignment for c, r in index.items() if 'اختياري' not in r['category']),
        'Study plan dropped a compulsory course.',
    )
    credits = Counter()
    for code, semester in assignment.items():
        row = index[code]
        credits[semester] += row['credit_hours']
        for req in row['requirements']:
            if req['course_code'] not in index:
                continue
            need(req['course_code'] in assignment, 'Study plan dropped a prerequisite.')
            before = assignment[req['course_code']]
            need(
                before < semester or (req['concurrent_allowed'] and before == semester),
                'Study plan violates a prerequisite.',
            )
        completed = sum(index[c]['credit_hours'] for c, s in assignment.items() if s < semester)
        need(
            completed >= (row.get('minimum_completed_hours') or 0),
            'Study plan violates completed-credit threshold.',
        )
    need(
        all(n <= config['max_semester_credits'] for n in credits.values()), 'Semester credit limit exceeded.'
    )
    for code in config.get('field_training_course_codes') or []:
        if code in assignment:
            need(
                sum(1 for s in assignment.values() if s == assignment[code]) == 1,
                f'{code}: field training must be the only course in its semester.',
            )
    if config['study_plan_method'] == FRESHMAN_METHOD:
        university = sum(
            index[c]['credit_hours']
            for c, term in assignment.items()
            if term == 1 and index[c]['category'] in UNIVERSITY_REQUIREMENTS
        )
        need(
            credits[1] == config['first_term_credits']
            and config['first_term_university_min'] <= university <= config['first_term_university_max'],
            'Invalid first-semester credit load.',
        )
    for category in ('جامعة اختياري', 'تخصص اختياري'):
        options = [c for c, r in index.items() if r['category'] == category]
        if options:
            need(
                sum(index[c]['credit_hours'] for c in options if c in assignment)
                == config[
                    'university_elective_credits' if category == 'جامعة اختياري' else 'major_elective_credits'
                ],
                'Study plan elective selection must match the configured credit requirement.',
            )
    baskets = Counter()
    for c in assignment:
        if index[c]['category'] == 'جامعة اختياري':
            baskets[index[c]['elective_basket']] += index[c]['credit_hours']
    need(
        all(n <= config['basket_credit_limit'] for n in baskets.values()),
        'University elective basket limit exceeded.',
    )


# The plan record fields that shape a study plan. Names and provenance (source photos, notes)
# do not, so editing them keeps the cached study plans.
PLAN_FIELDS = (
    'program_id',
    'course_code',
    'credit_hours',
    'category',
    'elective_basket',
    'minimum_completed_hours',
)


def _plan_content(records):
    """The part of each plan record that the study plans depend on."""
    return [
        dict(
            {field: row.get(field) for field in PLAN_FIELDS},
            requirements=[[req['course_code'], req['concurrent_allowed']] for req in row['requirements']],
        )
        for row in records
    ]


def _study_paths(
    records, config, programs, matched, categories, eligible_category, indexes, cached_projection
):
    plan_inputs = dict(
        records=_plan_content(records),
        method=config['study_plan_method'],
        semesters=config['plan_semesters'],
        credits=config['max_semester_credits'],
        training=sorted(config.get('field_training_course_codes') or []),
        **{
            k: config[k]
            for k in (
                'first_term_credits',
                'first_term_university_min',
                'first_term_university_max',
                'university_elective_credits',
                'major_elective_credits',
                'basket_credit_limit',
            )
            if config[k] != DEFAULT_POLICY[k]
        },
    )

    def digest(inputs):
        return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()

    fingerprint = digest(plan_inputs)
    if not plan_inputs['training'] and cached_projection:
        legacy = digest({k: v for k, v in plan_inputs.items() if k != 'training'})
        if cached_projection.get('plan_fingerprint') == legacy:
            fingerprint = legacy
    plans = {}
    plan_info = {}
    cached = cached_projection or {}
    for program, rows in sorted(programs.items()):
        if cached.get('plan_fingerprint') == fingerprint and program in cached.get('study_plans', {}):
            plans[program] = copy.deepcopy(cached['study_plans'][program]['semesters'])
            plan_info[program] = copy.deepcopy(cached['study_plans'][program]['info'])
        else:
            plans[program], plan_info[program] = _study_plan(rows, matched, config)
        _check_study_plan(rows, plans[program], config)
    path_count = config.get('study_paths_per_program', 1)
    need(type(path_count) is int and 1 <= path_count <= 5, 'Expected 1 to 5 study paths per program.')
    path_fingerprint = hashlib.sha256(
        (
            fingerprint
            + str(path_count)
            + str(config['current_semester'])
            + str(categories)
            + 'diverse_paths_v1'
        ).encode()
    ).hexdigest()
    study_paths = {}
    for program, rows in sorted(programs.items()):
        if cached.get('study_path_fingerprint') == path_fingerprint and program in cached.get(
            'study_paths', {}
        ):
            study_paths[program] = copy.deepcopy(cached['study_paths'][program])
        else:
            study_paths[program] = [
                dict(id='P1', semesters=copy.deepcopy(plans[program]), info=copy.deepcopy(plan_info[program]))
            ]
            for variant in range(1, path_count):
                assignment, info = _study_plan(
                    rows,
                    matched,
                    config,
                    avoid=[path['semesters'] for path in study_paths[program]],
                    variant=variant,
                )
                study_paths[program].append(dict(id=f'P{variant + 1}', semesters=assignment, info=info))
        need(
            len(study_paths[program]) >= path_count
            if config.get('require_positive_course_demand')
            else len(study_paths[program]) == path_count,
            'Cached path count changed.',
        )
        for path in study_paths[program]:
            _check_study_plan(rows, path['semesters'], config)
        need(
            len({path['id'] for path in study_paths[program]}) == len(study_paths[program]),
            'Duplicate study path IDs.',
        )
        if path_count > 1:
            for term in range(config['current_semester'], config['plan_semesters'] + 1, 2):
                bundles = {
                    tuple(
                        sorted(
                            c
                            for c, s in path['semesters'].items()
                            if s == term and eligible_category(indexes[program][c])
                        )
                    )
                    for path in study_paths[program][:path_count]
                }
                need(len(bundles) == path_count, f'{program}: cached paths do not diversify term {term}.')
    return plans, plan_info, study_paths, path_count, fingerprint, path_fingerprint


def _intake_population(intakes, config, programs):
    intake_index = {}
    skipped_second = []
    for row in intakes:
        if row['نوع الصف'] != 'تخصص مستقل':
            continue
        year = int(row['السنة المرجعية'])
        if not config['current_year'] - (config['plan_semesters'] - 1) // 2 <= year <= config['current_year']:
            continue
        need(row['الفصل'] in ('الأول', 'الثاني'), 'Invalid intake semester label.')
        semester = 1 if row['الفصل'] == 'الأول' else 2
        program = next(
            (p for p, name in config['program_names'].items() if name == row['التخصص أو مجموعة التخصصات']),
            None,
        )
        need(program in programs, f'Unknown intake program: {row["التخصص أو مجموعة التخصصات"]}')
        token = row['عدد الطلبة الجدد']
        if token == 'غير محدد':
            if semester == 2:
                skipped_second.append(dict(program_id=program, intake_year=year))
            need(semester == 2, 'Missing first-semester individual-program intake estimate.')
            continue
        count = int(token)
        need(count >= 0, 'Intake must be nonnegative.')
        key = (program, year, semester)
        need(key not in intake_index, 'Duplicate individual-program intake row.')
        intake_index[key] = count

    return intake_index, skipped_second


def _cohort_demand(config, intake_index, study_paths, academic_term, indexes, offered, eligible):
    """Allocate actual cohort counts across paths and count their current courses."""
    cohorts = []
    demand = Counter()
    all_demand = Counter()
    program_allocation = defaultdict(Counter)
    for (program, year, intake_semester), students in sorted(intake_index.items()):
        calendar_term = (config['current_year'] - year) * 2 + config['current_semester'] - intake_semester + 1
        if not 1 <= calendar_term <= config['plan_semesters']:
            continue
        shares = _allocate(students, {path['id']: 1 for path in study_paths[program]})
        for path in study_paths[program]:
            study_semester = academic_term(calendar_term, path.get('progression_offset', 0))
            need(
                1 <= study_semester <= config['plan_semesters'],
                'Profile academic progress is outside its degree plan.',
            )
            path_students = shares[path['id']]
            if path_students == 0:
                continue
            planned = sorted(
                c
                for c, s in path['semesters'].items()
                if s == study_semester and eligible(indexes[program][c])
            )
            available = [c for c in planned if c in offered]
            activities = [c for c in planned if c in config.get('room_free_course_codes', [])]
            missing = [c for c in planned if c not in offered and c not in activities]
            cohort = dict(
                id=f'INTAKE_{program}_{year}_S{intake_semester}'
                + (f'_{path["id"]}' if len(study_paths[program]) > 1 else ''),
                program_id=program,
                program_name=config['program_names'][program],
                intake_year=year,
                intake_semester=intake_semester,
                study_year=(study_semester + 1) // 2,
                study_semester=study_semester,
                calendar_study_semester=calendar_term,
                progression_offset=study_semester - calendar_term,
                students=path_students,
                study_path_id=path['id'],
                parent_cohort_id=f'INTAKE_{program}_{year}_S{intake_semester}',
                assumed_completed_course_codes=sorted(
                    c for c, s in path['semesters'].items() if s < study_semester
                ),
                planned_courses=planned,
                offered_courses=available,
                room_free_courses=activities,
                unavailable_courses=missing,
                planned_credit_hours=sum(indexes[program][c]['credit_hours'] for c in planned),
                offered_credit_hours=sum(indexes[program][c]['credit_hours'] for c in available),
            )
            if config['study_plan_method'] == FRESHMAN_METHOD:
                term_rows = [indexes[program][c] for c, t in path['semesters'].items() if t == study_semester]
                cohort['total_credit_hours'] = sum(r['credit_hours'] for r in term_rows)
                cohort['university_credit_hours'] = sum(
                    r['credit_hours'] for r in term_rows if r['category'] in UNIVERSITY_REQUIREMENTS
                )
            cohorts.append(cohort)
            for code in planned:
                all_demand[code] += path_students
                program_allocation[code][program] += path_students
            for code in available:
                demand[code] += path_students
    need(bool(demand), 'Intake scenario has no offered course demand.')
    return cohorts, demand, all_demand, program_allocation


def _group_demand(reference, offered, demand, cohorts, indexes, config):
    """Create demand templates and assign complete cohort bundles to teaching pools."""
    pool_sections = defaultdict(list)
    for code in demand:
        for section in offered[code]:
            pool_sections[section_pool(section, reference['patterns'])].append(section)
    by_course = defaultdict(list)
    for pool in pool_sections:
        by_course[pool[0]].append(pool)
    budgets = {}
    refs = {}
    caps = {}
    for code in sorted(demand):
        weights = {pool: sum(s['students'] for s in pool_sections[pool]) for pool in by_course[code]}
        amounts = _allocate(demand[code], weights)
        for pool, amount in amounts.items():
            if amount == 0:
                continue
            template = copy.deepcopy(sorted(pool_sections[pool], key=lambda s: s['id'])[0])
            template['students'] = amount
            template['id'] = f'{code}_demand_{len(refs) + 1}'
            template['unmodeled_student_count'] = 0
            template['assumptions'] = [a for a in template.get('assumptions', []) if 'Enrollment' not in a]
            template['assumptions'].append(
                'Enrollment projected from four intake cohorts, inferred semester plan, and reference pool proportions.'
            )
            template['enrollment_status'] = 'estimated_from_intakes'
            refs[pool] = template
            if reference['teachers_enabled']:
                template['teacher_ids'] = sorted(
                    {tid for s in pool_sections[pool] for tid in s['teacher_ids']}
                )
            budgets[pool] = amount
            allowed = [
                r['capacity'] for r in reference['rooms'] if r['type'] in reference['compatibility'][pool[2]]
            ]
            caps[pool] = amount if pool[1] == 'online' else max(allowed, default=0)
            need(caps[pool] > 0, f'{code}: no room type supports its reference requirements.')
    groups = []
    for cohort in cohorts:
        courses = cohort['offered_courses']
        remaining = cohort['students']
        if not courses:
            continue
        sequence = 0
        while remaining:
            chosen = {
                code: min(
                    (pool for pool in by_course[code] if budgets.get(pool, 0) > 0),
                    key=lambda pool: (-budgets[pool], pool),
                )
                for code in courses
            }
            size = min([remaining] + [min(budgets[pool], caps[pool]) for pool in chosen.values()])
            need(size > 0, 'Cannot allocate cohort enrollment to source pools.')
            sequence += 1
            program = cohort['program_id']
            evidence = [
                dict(
                    course_code=c,
                    course_name=indexes[program][c]['course_name'],
                    credit_hours=indexes[program][c]['credit_hours'],
                    category=indexes[program][c]['category'],
                    prerequisites=copy.deepcopy(indexes[program][c]['requirements']),
                    source_image=indexes[program][c].get('source_image', ''),
                    notes='',
                )
                for c in courses
            ]
            groups.append(
                dict(
                    id=f'{cohort["id"]}_G{sequence:02d}',
                    students=size,
                    splittable=True,
                    section_ids=[refs[chosen[c]]['id'] for c in courses],
                    status='estimated_from_four_year_intakes',
                    program_id=program,
                    program_name=cohort['program_name'],
                    intake_year=cohort['intake_year'],
                    intake_semester=cohort['intake_semester'],
                    study_year=cohort['study_year'],
                    study_semester=cohort['study_semester'],
                    prerequisite_level=cohort['study_semester'],
                    cohort_id=cohort['id'],
                    study_path_id=cohort['study_path_id'],
                    parent_cohort_id=cohort['parent_cohort_id'],
                    progression_offset=cohort.get('progression_offset', 0),
                    course_codes=courses,
                    credit_hours=cohort['offered_credit_hours'],
                    course_evidence=evidence,
                    assumed_completed_course_codes=cohort['assumed_completed_course_codes'],
                    requirements_source=config['curriculum_source'],
                    basis='Four-year intake forecast; normal progression and full retention assumed; splittable demand batches, not mandatory intact classes.',
                )
            )
            for pool in chosen.values():
                budgets[pool] -= size
            remaining -= size
    need(not any(budgets.values()), 'Cohort assignments did not conserve pool enrollment.')
    return groups, refs, pool_sections


SUPPORTED_CATEGORIES = {'كلية إجباري', 'تخصص إجباري', 'تخصص اختياري'}
CREDIT_SETTINGS = (
    'first_term_credits',
    'first_term_university_min',
    'first_term_university_max',
    'university_elective_credits',
    'major_elective_credits',
    'basket_credit_limit',
)


def _forecast_policy(policy):
    """Merge the forecast settings with the defaults and reject unsupported scenarios."""
    config = dict(DEFAULT_POLICY, **(policy or {}))
    for setting in CREDIT_SETTINGS:
        need(
            type(config[setting]) is int and config[setting] >= 0,
            f'{setting}: expected nonnegative whole credits.',
        )
    need(
        config['first_term_university_min']
        <= config['first_term_university_max']
        <= config['first_term_credits'],
        'First-term university credits must fit within the first-term total.',
    )
    need(
        config['study_plan_method'] in (FRESHMAN_METHOD, 'balanced_prerequisites_v2'),
        'Unsupported study plan method.',
    )
    need(config['current_semester'] in (1, 2), 'Current semester must be 1 or 2.')
    need(
        config['retain_all_cohorts'] is True,
        'Only the explicitly documented full-retention scenario is supported.',
    )
    training_term = 1 if config.get('field_training_course_codes') else 0
    need(
        config['years'] == 4
        and config['semesters_per_year'] == 2
        and config['plan_semesters'] == 8 + training_term,
        'Expected four years of eight study semesters, plus one semester when field training is taken alone.',
    )
    need(
        type(config['max_semester_credits']) is int and config['max_semester_credits'] > 0,
        'Invalid semester credit limit.',
    )
    categories = config.get('scheduling_categories')
    need(
        categories is None
        or (isinstance(categories, list) and categories and set(categories) <= SUPPORTED_CATEGORIES),
        'Only faculty compulsory, major compulsory and major elective scheduling categories are supported.',
    )
    return config


def _empty_projection(reference):
    """Copy the teaching reference without any earlier demand, groups or reports."""
    output = copy.deepcopy(reference)
    output['groups'] = []
    output.pop('group_inference', None)
    output.pop('enrollment_projection', None)
    output.pop('resource_diagnostics', None)
    prepare(output)
    need(not output.get('shared_classes'), 'Intake projection requires separate courses.')
    return output


def _eligibility(config, records):
    """Return the category test and the full test (category and offered this term) for plan rows."""
    categories = config.get('scheduling_categories')
    enabled_codes = set(config.get('enabled_course_codes', [r['course_code'] for r in records]))

    def eligible_category(row):
        return categories is None or row['category'] in categories

    def eligible(row):
        return eligible_category(row) and row['course_code'] in enabled_codes

    return eligible_category, eligible


def _academic_term_rule(config):
    """Return the rule that turns a cohort's calendar term and path offset into its study semester."""

    def academic_term(calendar_term, offset):
        """Keep first-time entrants at term one even on accelerated study paths."""
        if config['study_plan_method'] == FRESHMAN_METHOD:
            if calendar_term == 1:
                return 1
            return max(2, min(config['plan_semesters'], calendar_term + offset))
        return calendar_term + offset

    return academic_term


def _calendar_terms(intake_index, config):
    """List the calendar terms that have enrolled students, per major."""
    terms = defaultdict(set)
    for (program, year, semester), count in intake_index.items():
        term = (config['current_year'] - year) * 2 + config['current_semester'] - semester + 1
        if count and 1 <= term <= config['plan_semesters']:
            terms[program].add(term)
    return terms


def _add_coverage_paths(
    config,
    programs,
    indexes,
    study_paths,
    plans,
    matched,
    allowed_codes,
    calendar_terms,
    academic_term,
    eligible,
):
    """Add study paths until every offered course has students this term (``study_paths`` is updated)."""

    def coverage(program, path):
        terms = {academic_term(t, path.get('progression_offset', 0)) for t in calendar_terms[program]}
        return {
            code
            for code, term in path['semesters'].items()
            if term in terms and eligible(indexes[program][code])
        }

    covered = {
        code for program, paths in study_paths.items() for path in paths for code in coverage(program, path)
    }
    for code in sorted(allowed_codes - covered):
        if code in covered:
            continue
        options = sorted(
            (p for p in programs if calendar_terms[p] and code in indexes[p] and eligible(indexes[p][code])),
            key=lambda p: (len(study_paths[p]), p),
        )
        need(bool(options), f'{code}: no eligible major for positive demand.')
        # Existing plans can cover other academic stages in the SAME calendar
        # semester; course availability is never tied to odd/even plan terms.
        program = options[0]
        reachable = {academic_term(t, offset) for t in calendar_terms[program] for offset in (0, 1, -1)}
        existing = next(
            (path for path in study_paths[program] if path['semesters'].get(code) in reachable), None
        )
        if existing:
            assignment = copy.deepcopy(existing['semesters'])
            info = copy.deepcopy(existing['info'])
        else:
            assignment, info = _study_plan(
                programs[program],
                matched,
                config,
                required_current_code=code,
                hint=plans[program],
                target_terms=reachable,
            )
        if config['study_plan_method'] == FRESHMAN_METHOD:
            offsets = [
                n
                for n in (0, 1, -1)
                if assignment[code] in {academic_term(t, n) for t in calendar_terms[program]}
            ]
            need(bool(offsets), f'{code}: no enrolled cohort can attend this study stage.')
            offset = offsets[0]
        else:
            offset = (
                0
                if assignment[code] % 2 == config['current_semester'] % 2
                else (1 if config['current_semester'] == 1 else -1)
            )
        _check_study_plan(programs[program], assignment, config)
        study_paths[program].append(
            dict(
                id=f'P{len(study_paths[program]) + 1}',
                semesters=assignment,
                info=info,
                coverage_target=code,
                progression_offset=offset,
            )
        )
        covered.update(coverage(program, study_paths[program][-1]))
    need(allowed_codes <= covered, 'Some catalog courses have no valid current-semester path.')


def _room_free_and_unscheduled(reference, allowed_codes, all_demand):
    """Projects and training get estimated teams; other unscheduled sections are kept as they are."""
    activities = []
    for section in reference['sections']:
        if section['status'] != 'no_meeting_days' or section['course_code'] not in allowed_codes:
            continue
        if section.get('room_free_activity'):
            if not all_demand[section['course_code']]:
                continue
            for group in allocate_room_free_activity(section, all_demand[section['course_code']]):
                group['enrollment_status'] = 'estimated_from_intakes'
                activities.append(group)
        else:
            activities.append(copy.deepcopy(section))
    return activities


def _course_coverage(
    reference, records, categories, allowed_codes, offered, matched, demand, all_demand, allocation
):
    """Explain, per course, how many students were modeled and why any were not."""
    course_coverage = []
    all_reference = defaultdict(list)
    plan_codes = {r['course_code'] for r in records}
    for section in reference['sections']:
        if categories is None or section['course_code'] in allowed_codes:
            all_reference[section['course_code']].append(section)
    for code in sorted(all_reference):
        non_meeting = code not in offered
        known = code in plan_codes
        if non_meeting:
            reason = 'non_meeting_course'
        elif demand[code]:
            reason = 'fully_modeled'
        else:
            reason = 'not_selected_this_semester' if code in matched else 'no_exact_plan_code_match'
        course_coverage.append(
            dict(
                course_code=code,
                course_name=all_reference[code][0]['name_ar'],
                students=(all_demand[code] if non_meeting else demand[code]) if known else None,
                modeled_students=demand[code],
                unmodeled_students=all_demand[code] if non_meeting and known else 0 if known else None,
                program_allocation=dict(allocation[code]),
                reason=reason,
            )
        )
    return course_coverage


def _projection_report(config, groups, cohorts, demand, matched, course_coverage):
    """Summarize the projection and list every assumption behind it."""
    represented = sum(g['students'] for g in groups)
    total_students = sum(c['students'] for c in cohorts)
    report = dict(
        method='four_year_intake_cohorts',
        inferred=True,
        actual_registrations=False,
        policy=config,
        group_count=len(groups),
        cohort_count=len(cohorts),
        inferred_group_students=represented,
        estimated_students=total_students,
        students_without_offered_courses=total_students - represented,
        scheduled_courses=len(demand),
        exact_plan_matched_courses=len(matched),
        grouped_courses=len(demand),
        modeled_course_enrollments=sum(demand.values()),
        total_course_enrollments=sum(demand.values()),
        unmodeled_course_enrollments=None,
        course_coverage=course_coverage,
        assumptions=[
            'All four first-semester intake cohorts are retained; no graduation, withdrawal or repeat rates were supplied.',
            'Intake values come from the current individual-major scenario rows; CS/AI/CYBER retain equal estimated shares derived from their original combined intake.',
            'Unknown second-semester intakes are excluded, not treated as confirmed zero.',
            f'Academic stage is derived from admission term and the selected term ({config["current_year"]}, semester {config["current_semester"]}).',
            f'The inferred {config["plan_semesters"]}-semester plan checks prerequisites, concurrency, electives and completed-credit thresholds.',
            'Credit loads are balanced without using current offerings to choose semester parity; the inferred plan is not an official recommended study plan.',
            'Estimated groups are demand batches; their members can attend different sections, each retaining the complete requested course combination.',
            'Only currently offered exact course codes are assigned; unavailable planned courses are explicitly reported.',
            'Enrollment among different reference delivery/equipment pools is proportional to their reference counts; these proportions remain estimates.',
            'Legacy course codes without an exact plan match have unknown demand and are not assigned the old synthetic counts.',
        ],
    )
    if config['study_plan_method'] == FRESHMAN_METHOD:
        report['assumptions'].append(
            f'The admission term has {config["first_term_credits"]} credits, including {config["first_term_university_min"]} to {config["first_term_university_max"]} university credits.'
        )
    if config.get('scheduling_categories') is not None:
        report['assumptions'].append(
            'Only faculty compulsory, major compulsory and selected major electives are scheduled. University courses remain context for degree progression and completed-credit thresholds, and are excluded from timetable demand.'
        )
        report['assumptions'].append(
            f'Each path selects {config["major_elective_credits"]} major-elective credits over the degree.'
        )
    return report


def with_intake_enrollments(
    reference: Data,
    curriculum: Data | list[Record],
    intakes: list[dict[str, str]],
    policy: dict | None = None,
    cached_projection: dict | None = None,
) -> Data:
    """Estimate each cohort's courses and use those estimates to fill the section enrollments.

    Steps: check the forecast settings, build study paths per major, count each intake
    cohort, find its courses this term, then turn that into course demand and student groups.
    """
    config = _forecast_policy(policy)
    categories = config.get('scheduling_categories')
    output = _empty_projection(reference)

    # Degree plans by major, and the courses that have a teaching template this term.
    records = curriculum['records'] if isinstance(curriculum, dict) else curriculum
    programs = defaultdict(list)
    for row in records:
        programs[row['program_id']].append(row)
    indexes = {p: {r['course_code']: r for r in rows} for p, rows in programs.items()}
    offered = defaultdict(list)
    for section in reference['sections']:
        if section['status'] == 'scheduled':
            offered[section['course_code']].append(section)
    matched = {row['course_code'] for row in records} & offered.keys()
    eligible_category, eligible = _eligibility(config, records)
    allowed_codes = {r['course_code'] for r in records if eligible(r)}
    offered = {code: sections for code, sections in offered.items() if code in allowed_codes}

    # Study paths per major and the students of each intake cohort.
    plans, plan_info, study_paths, path_count, fingerprint, path_fingerprint = _study_paths(
        records, config, programs, matched, categories, eligible_category, indexes, cached_projection
    )
    intake_index, skipped_second = _intake_population(intakes, config, programs)
    academic_term = _academic_term_rule(config)
    if config.get('require_positive_course_demand'):
        _add_coverage_paths(
            config,
            programs,
            indexes,
            study_paths,
            plans,
            matched,
            allowed_codes,
            _calendar_terms(intake_index, config),
            academic_term,
            eligible,
        )

    # Each cohort's courses this term, then course demand and student groups.
    cohorts, demand, all_demand, program_allocation = _cohort_demand(
        config, intake_index, study_paths, academic_term, indexes, offered, eligible
    )
    groups, refs, pool_sections = _group_demand(reference, offered, demand, cohorts, indexes, config)
    # Preserve every allowed pattern for each pool without adding its enrollment
    # again. The planner reads these as alternatives, not extra demanded sections.
    output['sections'] = list(refs.values()) + _room_free_and_unscheduled(
        reference, allowed_codes, all_demand
    )
    output['section_pattern_options'] = {
        refs[pool]['id']: sorted({s['pattern_id'] for s in templates})
        for pool, templates in pool_sections.items()
        if pool in refs
    }
    output['groups'] = groups
    output['group_generation'] = dict(enabled=False, method='four_year_intake_cohorts')
    output['enrollment_generation'] = config

    # Reports: per-course coverage, the curriculum in scope and the stated assumptions.
    course_coverage = _course_coverage(
        reference,
        records,
        categories,
        allowed_codes,
        offered,
        matched,
        demand,
        all_demand,
        program_allocation,
    )
    scoped_curriculum = [copy.deepcopy(r) for r in records if eligible(r)]
    output['course_catalog_scope'] = dict(
        categories=categories,
        records=scoped_curriculum,
        major_elective_credits_per_degree=config['major_elective_credits'],
        excluded_records=len(records) - len(scoped_curriculum),
        basis='Degree-plan codes and per-program categories; source schedule provides meeting information only.',
    )
    report = _projection_report(config, groups, cohorts, demand, matched, course_coverage)
    if config.get('require_positive_course_demand'):
        need(
            allowed_codes <= set(all_demand),
            'Every IT catalog course must have genuine positive profile demand.',
        )
        report['assumptions'].append(
            'Every IT course is offered each calendar semester. Coverage profiles may differ by one academic step, representing estimated varied progression. Their own completed-course histories satisfy prerequisites; no course is assigned solely by calendar parity. Shares are illustrative, not measured acceleration or repeat rates.'
        )
    output['group_inference'] = report
    # The projection shares the report's assumption list, so later additions appear in both.
    output['enrollment_projection'] = dict(
        estimated_students=report['estimated_students'],
        represented_students=report['inferred_group_students'],
        plan_fingerprint=fingerprint,
        study_path_fingerprint=path_fingerprint,
        study_paths=study_paths,
        cohorts=cohorts,
        study_plans={p: dict(info=plan_info[p], semesters=plans[p]) for p in plans},
        excluded_unknown_second_semester_intakes=skipped_second,
        course_coverage=course_coverage,
        assumptions=report['assumptions'],
    )
    if path_count > 1:
        report['admission_cohort_count'] = len(intake_index)
        report['assumptions'].append(
            'Prerequisite-valid paths per major: '
            + str({p: len(v) for p, v in study_paths.items()})
            + '. Each intake is divided equally using integer remainders. Extra coverage paths ensure every IT course has positive current-semester demand. These are scenario estimates, not observed shares.'
        )
        report['assumptions'].append(
            'Students of the same major/year can have different completed courses, current course bundles and major electives. The curriculum and elective-credit policy determine each path.'
        )
    output.setdefault('provenance', {})['group_basis'] = (
        'Four-year intake cohort projection; see enrollment_projection and group_inference.'
    )
    prepare(output)
    return output
