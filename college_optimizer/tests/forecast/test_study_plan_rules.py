"""Forecast study plans: field training is taken alone."""

import unittest

from college_optimizer.adapters import inputs
from college_optimizer.core.forecast.enrollment import DEFAULT_POLICY, _check_study_plan, _study_plan
from college_optimizer.core.shared.errors import InputError

CURRICULUM = inputs.curriculum()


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
        other = next(
            c for c, t in sorted(plan.items()) if c != '0612390' and c not in required and t < training
        )
        broken = dict(plan, **{other: training})
        with self.assertRaisesRegex(InputError, 'field training'):
            _check_study_plan(self.rows, broken, self.config)


if __name__ == '__main__':
    unittest.main()
