"""Minimum section fill and field training taken alone."""
import unittest
from pathlib import Path

from test_planning import fixture

from college_optimizer.adapters import inputs
from college_optimizer.core.demand.enrollment import DEFAULT_POLICY, _check_study_plan, _study_plan
from college_optimizer.core.errors import InputError
from college_optimizer.core.scheduling.checker import inspect_solution
from college_optimizer.core.scheduling.solver import solve
from college_optimizer.core.sections import minimum_enrollment, planned_data
from college_optimizer.core.validation import prepare

ROOT = Path(__file__).resolve().parents[1]
CURRICULUM = inputs.curriculum()


class MinimumFillTests(unittest.TestCase):
    def test_minimum_is_a_share_of_the_room_but_never_more_than_the_course_demand(self):
        self.assertEqual(minimum_enrollment(73, 300, 0.2), 15)
        self.assertEqual(minimum_enrollment(73, 9, 0.2), 9)
        self.assertEqual(minimum_enrollment(73, 300, 0), 1)

    def test_planner_never_opens_an_under_filled_section(self):
        # 105 students and 100-seat rooms: without the rule a 5-student section is allowed.
        data = fixture((105,), capacity=100)
        data['groups'] = [dict(id=f'G{i}', students=n, section_ids=['C_1'], splittable=True)
                          for i, n in enumerate((100, 5))]
        data['minimum_section_fill'] = 0.2
        result = solve(data, seconds=5)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        self.assertTrue(all(s['students'] >= 20 for s in result['planned_sections']))

    def test_checker_rejects_an_under_filled_section(self):
        data = fixture((105,), capacity=100)
        data['groups'] = [dict(id='G', students=105, section_ids=['C_1'], splittable=True)]
        result = solve(data, seconds=5)
        planned = planned_data(data, result)
        sizes = sorted(s['students'] for s in planned['sections'])
        self.assertEqual(len(sizes), 2)
        strict = dict(planned, minimum_section_fill=0.2)
        smallest = min(sizes)
        report = inspect_solution(prepare(strict), result['assignments'])
        self.assertEqual(report['valid'], smallest >= 20)

    def test_rooms_too_large_for_a_section_are_not_eligible(self):
        data = fixture((10, 95), capacity=100)
        data['rooms'].append(dict(id='SMALL', name_ar='قاعة', type='classroom', capacity=40, blackouts=[]))
        data['minimum_section_fill'] = 0.2
        eligible = prepare(data)['eligible']
        self.assertEqual(eligible['C_1'], ['SMALL'])  # 10 students: below 20% of 100 seats
        self.assertEqual(eligible['C_2'], ['R'])

    def test_invalid_fill_is_rejected(self):
        for fill in (1, 1.5, -0.1, '20%'):
            with self.subTest(fill=fill), self.assertRaises(InputError):
                prepare(dict(fixture(), minimum_section_fill=fill))


class FieldTrainingTests(unittest.TestCase):
    def setUp(self):
        self.rows = [r for r in CURRICULUM['records'] if r['program_id'] == 'CS']
        self.config = dict(DEFAULT_POLICY, plan_semesters=9, field_training_course_codes=['0612390'])

    def test_plan_places_field_training_alone_and_still_completes_the_degree(self):
        plan, _ = _study_plan(self.rows, set(), self.config)
        term = plan['0612390']
        self.assertEqual([c for c, t in plan.items() if t == term], ['0612390'])
        index = {r['course_code']: r for r in self.rows}
        self.assertEqual(sum(index[c]['credit_hours'] for c in plan), 132)
        _check_study_plan(self.rows, plan, self.config)

    def test_a_plan_with_other_courses_beside_field_training_is_rejected(self):
        plan, _ = _study_plan(self.rows, set(), self.config)
        training = plan['0612390']
        required = {q['course_code'] for r in self.rows for q in r['requirements']}
        # Move a course that nothing depends on into the training semester; only the
        # field-training rule is then broken.
        other = next(c for c, t in sorted(plan.items()) if c != '0612390' and c not in required and t < training)
        broken = dict(plan, **{other: training})
        with self.assertRaisesRegex(InputError, 'field training'):
            _check_study_plan(self.rows, broken, self.config)


if __name__ == '__main__':
    unittest.main()
