import copy
import json
import unittest
from pathlib import Path

from college_optimizer.adapters import inputs
from college_optimizer.adapters.project_data import meeting_patterns
from college_optimizer.adapters.reports.timetable import table_rows
from college_optimizer.core.shared.errors import InputError
from college_optimizer.core.shared.scheduling.solver import solve
from college_optimizer.core.shared.setup.estimated_meetings import with_estimated_meetings

ROOT = Path(__file__).resolve().parents[1]


class ApprovedMeetingTests(unittest.TestCase):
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
        # The archived approvals that are still in the degree plans, plus the four whose codes were
        # corrected to the 2026 plans.
        self.codes = sorted(
            {r['course_code'] for r in self.curriculum['records']}.intersection(
                self.policy['estimated_meeting_courses']
            )
            | {'0612319', '0613212', '0613341', '0613342'}
        )

    def test_approved_patterns_preserve_credits_and_do_not_change_reference_or_hours(self):
        original = copy.deepcopy(self.reference)
        result = with_estimated_meetings(
            self.reference, self.curriculum, self.codes, inputs.course_kinds(), meeting_patterns()
        )
        self.assertEqual(self.reference, original)
        self.assertEqual(len(self.codes), 34)
        # 0613212 and 0613341 have real sections in the teaching reference, so they need no estimate.
        self.assertEqual(len(result['estimated_meeting_patterns']), 32)
        for item in result['estimated_meeting_patterns']:
            for pid in item['pattern_ids']:
                pattern = result['patterns'][pid]
                self.assertEqual(len(pattern['days']) * pattern['duration'], item['credits'] * 60)
                self.assertLessEqual(max(pattern['starts']) + pattern['duration'], 960)
            if 'مختبر' in item['course_name']:
                self.assertEqual(item['room_requirement'], 'computers')
        active_codes = {s['course_code'] for s in result['sections'] if s['status'] == 'scheduled'}
        for s in result['sections']:
            if s['course_code'] in self.codes:
                self.assertEqual(s['status'], 'scheduled')
        self.assertTrue(set(self.codes) <= active_codes)

    def test_full_demand_shortage_is_reported_without_fabricating_times(self):
        # The shortage is a property of the archived demand and room inventory.
        data = self.snapshot
        result = solve(data, seconds=2)
        self.assertEqual(result['status'], 'INFEASIBLE')
        proof = next(
            p
            for p in result['resource_diagnostics']
            if p['reason'] == 'weekly_student_seat_capacity_exceeded'
        )
        self.assertEqual(proof['shortfall_student_minutes'], 3100 * 60)
        rows = table_rows(data, result)
        self.assertEqual(len({r['رقم المادة'] for r in rows}), 56)
        self.assertTrue(all(r['من'] == '—' and r['القاعة'] == '—' for r in rows))

    def test_university_course_cannot_receive_estimated_IT_meetings(self):
        with self.assertRaises(InputError):
            with_estimated_meetings(
                self.reference, self.curriculum, ['0614100'], inputs.course_kinds(), meeting_patterns()
            )


if __name__ == '__main__':
    unittest.main()
