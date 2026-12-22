"""The forecast represents every student once estimated meeting times fill the gaps."""

import json
import unittest
from collections import Counter
from pathlib import Path

from college_optimizer.adapters import inputs
from college_optimizer.adapters.forecast import read_intakes
from college_optimizer.adapters.project_data import meeting_patterns
from college_optimizer.core.forecast.enrollment import with_intake_enrollments
from college_optimizer.core.shared.setup.estimated_meetings import with_estimated_meetings

ROOT = Path(__file__).resolve().parents[2]


class EstimatedMeetingDemandTests(unittest.TestCase):
    def setUp(self):
        self.reference = json.loads((ROOT / 'data/massar_section_templates.json').read_text())
        self.curriculum = inputs.curriculum()
        self.snapshot = json.loads(
            (
                ROOT
                / 'extra information/college_output/archive/before_diverse_student_paths/data/massar_data_v2.json'
            ).read_text()
        )
        self.policy = self.snapshot['enrollment_generation']
        self.codes = self.policy['estimated_meeting_courses']

    def rebuild(self):
        reference = with_estimated_meetings(
            self.reference, self.curriculum, self.codes, inputs.course_kinds(), meeting_patterns()
        )
        return with_intake_enrollments(
            reference,
            self.curriculum,
            read_intakes(
                (ROOT / 'extra information/college_output/archive/before_student_capacity_fit')
                / self.policy['intake_source']
            ),
            policy=self.policy,
            cached_projection=self.snapshot['enrollment_projection'],
        )

    def test_all_56_needed_courses_and_all_students_are_represented(self):
        result = self.rebuild()
        projection = result['enrollment_projection']
        self.assertEqual(projection['estimated_students'], 2300)
        self.assertEqual(projection['represented_students'], 2300)
        self.assertTrue(all(not c['unavailable_courses'] for c in projection['cohorts']))
        expected = Counter()
        for c in projection['cohorts']:
            for code in c['planned_courses']:
                expected[code] += c['students']
        actual = Counter()
        for s in result['sections']:
            if s['status'] == 'scheduled':
                actual[s['course_code']] += s['students']
        self.assertEqual(len(actual), 56)
        self.assertEqual(actual, expected)
        self.assertNotIn('0614100', actual)
        self.assertNotIn('0612098', actual)
        self.assertEqual(sum(g['students'] for g in result['groups']), 2300)


if __name__ == '__main__':
    unittest.main()
