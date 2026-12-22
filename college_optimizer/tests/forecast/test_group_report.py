"""The forecast's group report accounts for closed and missed courses instead of stopping the run."""

import copy
import csv
import tempfile
import unittest
from pathlib import Path

from college_optimizer.adapters.forecast_groups import write_group_reports
from college_optimizer.core.shared.sections import close_small_courses

from .test_enrollment import SNAPSHOT


def _coverage(data, result):
    with tempfile.TemporaryDirectory() as directory:
        write_group_reports(data, result, Path(directory), allow_unscheduled=True)
        with (Path(directory) / 'student_group_coverage.csv').open(encoding='utf-8-sig', newline='') as f:
            return {row['رقم المادة']: row for row in csv.DictReader(f)}


def _solved(data, missed_group, missed_section):
    """A solved result whose planned groups are the input's, less one missed course."""
    groups = copy.deepcopy(data['groups'])
    group = next(g for g in groups if g['id'] == missed_group['id'])
    group['section_ids'] = [sid for sid in group['section_ids'] if sid != missed_section['id']]
    missed = [
        dict(group_id=group['id'], course_code=missed_section['course_code'], students=group['students'])
    ]
    return dict(
        has_solution=True,
        status='FEASIBLE',
        planned_sections=data['sections'],
        planned_groups=groups,
        missed_courses=missed,
    )


class GroupReportTests(unittest.TestCase):
    def test_closed_course_students_are_reported_not_rejected(self):
        data = copy.deepcopy(SNAPSHOT)
        sections = {s['id']: s for s in data['sections']}
        code = sections[next(g for g in data['groups'] if len(g['section_ids']) > 1)['section_ids'][0]][
            'course_code'
        ]
        for section in data['sections']:
            if section['course_code'] == code:
                section['students'] = 1  # too small for any room, so the course is closed
        data = close_small_courses(data, 0.3)
        self.assertEqual([c['course_code'] for c in data['closed_courses']], [code])
        rows = _coverage(data, dict(has_solution=False, status='UNKNOWN'))
        for closed in data['closed_courses']:
            row = rows[closed['course_code']]
            self.assertEqual(row['طلبة في مادة مغلقة'], row['طلبة ضمن مجموعات مستنتجة'])
            self.assertEqual(row['طلبة المجموعات في الجدول'], '0')

    def test_missed_course_students_are_reported_not_rejected(self):
        data = copy.deepcopy(SNAPSHOT)
        sections = {s['id']: s for s in data['sections']}
        group = next(g for g in data['groups'] if len(g['section_ids']) > 1)
        section = sections[group['section_ids'][0]]
        before = _coverage(data, dict(has_solution=False, status='UNKNOWN'))[section['course_code']]
        row = _coverage(data, _solved(data, group, section))[section['course_code']]
        self.assertEqual(int(row['طلبة لم تتسع لهم الجداول']), group['students'])
        self.assertEqual(
            int(row['طلبة المجموعات في الجدول']), int(before['طلبة المجموعات في الجدول']) - group['students']
        )

    def test_groups_that_lose_students_without_a_reason_still_stop_the_run(self):
        data = copy.deepcopy(SNAPSHOT)
        sections = {s['id']: s for s in data['sections']}
        group = next(g for g in data['groups'] if len(g['section_ids']) > 1)
        result = _solved(data, group, sections[group['section_ids'][0]])
        result['missed_courses'] = []
        with self.assertRaises(ValueError):
            _coverage(data, result)


if __name__ == '__main__':
    unittest.main()
