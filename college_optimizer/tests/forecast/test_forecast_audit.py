"""Forecast inputs: study plans, intake labels and the audit of forecast demand."""

import copy
import csv
import tempfile
import unittest
from pathlib import Path

from college_optimizer.adapters.reports.audit import data_quality, write_audit_reports
from college_optimizer.core.forecast.enrollment import with_intake_enrollments
from college_optimizer.core.shared.errors import InputError
from college_optimizer.core.shared.scheduling.solver import solve

from .test_enrollment import CURRICULUM, INTAKES, REFERENCE, SNAPSHOT


class ForecastAuditTests(unittest.TestCase):
    def test_offering_list_no_longer_changes_inferred_study_plan(self):
        reference = copy.deepcopy(REFERENCE)
        reference['sections'] = [s for s in reference['sections'] if s['course_code'] != '0612112']
        reference['groups'] = []
        result = with_intake_enrollments(
            reference,
            CURRICULUM,
            INTAKES,
            policy=SNAPSHOT['enrollment_generation'],
            cached_projection=SNAPSHOT['enrollment_projection'],
        )
        self.assertEqual(
            result['enrollment_projection']['study_plans'], SNAPSHOT['enrollment_projection']['study_plans']
        )
        self.assertEqual(
            result['enrollment_projection']['plan_fingerprint'],
            SNAPSHOT['enrollment_projection']['plan_fingerprint'],
        )
        self.assertEqual(result['enrollment_projection']['estimated_students'], 3032)
        self.assertTrue(
            any('0612112' in c['unavailable_courses'] for c in result['enrollment_projection']['cohorts'])
        )

    def test_bad_intake_semester_is_not_silently_second_semester(self):
        rows = copy.deepcopy(INTAKES)
        next(r for r in rows if r['نوع الصف'] == 'تخصص مستقل')['الفصل'] = 'typo'
        with self.assertRaisesRegex(InputError, 'semester label'):
            with_intake_enrollments(
                REFERENCE,
                CURRICULUM,
                rows,
                policy=SNAPSHOT['enrollment_generation'],
                cached_projection=SNAPSHOT['enrollment_projection'],
            )

    def test_audit_reports_missing_population_and_assumed_capacity(self):
        quality = data_quality(SNAPSHOT)
        counts = {i['code']: i['count'] for i in quality['issues']}
        self.assertEqual(counts['unverified_room_capacities'], 13)
        self.assertEqual(
            counts['students_without_offered_courses'],
            3032 - SNAPSHOT['enrollment_projection']['represented_students'],
        )
        result = solve(SNAPSHOT, seconds=1)
        with tempfile.TemporaryDirectory() as directory:
            write_audit_reports(SNAPSHOT, REFERENCE, result, directory)
            with (Path(directory) / 'real_section_comparison.csv').open(encoding='utf-8-sig') as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(sum(int(r['real_teaching_sections']) for r in rows), 109)
            self.assertEqual(
                sum(int(r['projected_students']) for r in rows if r['projected_students'] != 'unknown'),
                SNAPSHOT['group_inference']['modeled_course_enrollments'],
            )


if __name__ == '__main__':
    unittest.main()
