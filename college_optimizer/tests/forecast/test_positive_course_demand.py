import csv
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from college_optimizer.adapters import inputs
from college_optimizer.adapters.scenario import prepare_scenario
from college_optimizer.core.forecast.enrollment import _check_study_plan

ROOT = Path(__file__).resolve().parents[2]
DATA = prepare_scenario().data  # the forecast's demand, built from the current input
CURRICULUM = inputs.curriculum()
POLICY = DATA['enrollment_generation']
# Courses with too few students for their smallest room (minimum_course_fill_percent) get no section.
CLOSED = {c['course_code'] for c in DATA.get('closed_courses', [])}


class PositiveCourseDemandTests(unittest.TestCase):
    def test_every_catalog_course_has_positive_profile_derived_enrollment(self):
        catalog = {r['course_code'] for r in DATA['course_catalog_scope']['records']}
        actual = Counter()
        expected = Counter()
        for s in DATA['sections']:
            if s.get('students'):
                actual[s['course_code']] += s['students']
        for profile in DATA['enrollment_projection']['cohorts']:
            self.assertFalse(profile['unavailable_courses'])
            for code in profile['planned_courses']:
                expected[code] += profile['students']
        degree_courses = {
            r['course_code']
            for r in CURRICULUM['records']
            if r['category'] in ('كلية إجباري', 'تخصص إجباري', 'تخصص اختياري')
        }
        enabled_courses = degree_courses.intersection(POLICY['enabled_course_codes'])
        self.assertEqual(catalog, enabled_courses)
        self.assertEqual(set(actual), enabled_courses - CLOSED)
        self.assertTrue(all(n > 0 for n in actual.values()))
        # Study plans also hold courses other faculties teach; only college courses get sections.
        self.assertEqual(
            actual, Counter({c: n for c, n in expected.items() if c in enabled_courses - CLOSED})
        )

    def test_population_degree_and_elective_totals_are_preserved(self):
        projection = DATA['enrollment_projection']
        expected_by_major = POLICY['major_student_totals']
        projected_by_major = Counter()
        for cohort in projection['cohorts']:
            projected_by_major[cohort['program_id']] += cohort['students']
        self.assertEqual(projected_by_major, expected_by_major)
        # Students who take only field training or a graduation project have no timed course, so they
        # are in no group.
        untimed = set(POLICY.get('field_training_course_codes') or []) | set(DATA['room_free_course_codes'])
        untimed_only = sum(
            c['students']
            for c in projection['cohorts']
            if c['planned_courses'] and set(c['planned_courses']) <= untimed
        )
        # Students whose courses this term were all closed have nothing to take, so they are in no group.
        offered = {s['course_code'] for s in DATA['sections'] if s.get('students')}
        all_closed = sum(
            c['students']
            for c in projection['cohorts']
            if set(c['planned_courses']) & CLOSED
            and not set(c['planned_courses']) & offered
            and not set(c['planned_courses']) <= untimed
        )
        self.assertEqual(
            sum(g['students'] for g in DATA['groups']) + untimed_only + all_closed,
            sum(expected_by_major.values()),
        )
        for program, paths in projection['study_paths'].items():
            rows = [r for r in CURRICULUM['records'] if r['program_id'] == program]
            index = {r['course_code']: r for r in rows}
            for path in paths:
                _check_study_plan(rows, path['semesters'], POLICY)
                self.assertEqual(sum(index[c]['credit_hours'] for c in path['semesters']), 132)
                self.assertEqual(
                    sum(
                        index[c]['credit_hours']
                        for c in path['semesters']
                        if index[c]['category'] == 'تخصص اختياري'
                    ),
                    9,
                )

    def test_calendar_parity_does_not_exclude_valid_academic_stages(self):
        profiles = DATA['enrollment_projection']['cohorts']
        self.assertTrue(any(p['study_semester'] % 2 == 0 for p in profiles))
        self.assertTrue(any(p['study_semester'] % 2 == 1 for p in profiles))
        index = {(r['program_id'], r['course_code']): r for r in CURRICULUM['records']}
        for profile in profiles:
            self.assertEqual(
                profile['study_semester'], profile['calendar_study_semester'] + profile['progression_offset']
            )
            completed = set(profile['assumed_completed_course_codes'])
            current = set(profile['planned_courses'])
            self.assertFalse(current & completed)
            for code in current:
                for req in index[profile['program_id'], code]['requirements']:
                    prerequisite = index.get((profile['program_id'], req['course_code']))
                    if not prerequisite or prerequisite['credit_hours'] == 0:
                        continue
                    self.assertTrue(
                        req['course_code'] in completed
                        or (req['concurrent_allowed'] and req['course_code'] in current)
                    )

    def test_cached_positive_enrollments_are_stable(self):
        current = prepare_scenario().data
        with tempfile.TemporaryDirectory() as directory:
            snapshot = Path(directory) / 'input.json'
            snapshot.write_text(json.dumps(current), encoding='utf-8')
            with patch(
                'college_optimizer.core.forecast.enrollment._study_plan',
                side_effect=AssertionError('Unexpected path regeneration'),
            ):
                rebuilt = prepare_scenario(input_path=snapshot).data
        self.assertEqual(rebuilt['enrollment_projection'], current['enrollment_projection'])
        self.assertEqual(rebuilt['groups'], current['groups'])
        self.assertEqual(rebuilt['sections'], current['sections'])
        self.assertNotIn('0202100', {s['course_code'] for s in rebuilt['sections']})

    def test_export_major_labels_match_degree_plan_eligibility_including_electives(self):
        from collections import defaultdict

        expected = defaultdict(set)
        for record in CURRICULUM['records']:
            if record['category'] in ('كلية إجباري', 'تخصص إجباري', 'تخصص اختياري'):
                expected[record['course_code']].add(record['program_name'])
        from college_optimizer.adapters.reports.timetable import table_rows

        rows = table_rows(DATA, dict(has_solution=False, mode='minimum_sections', assignments=[]))
        all_majors = {record['program_name'] for record in CURRICULUM['records']}
        for row in rows:
            self.assertNotIn('الحالة', row)
            if expected[row['رقم المادة']] == all_majors:
                self.assertEqual(row['الفئة'], 'all')
            else:
                self.assertEqual(set(row['الفئة'].split('، ')), expected[row['رقم المادة']])
            self.assertNotIn('لجميع الطلبة', row['الفئة'])
        by_code = {row['رقم المادة']: row for row in rows}
        self.assertEqual(by_code['0615490']['الفئة'], 'علم البيانات والذكاء الاصطناعي')
        self.assertEqual(by_code['0612331']['الفئة'], 'all')
        self.assertEqual(by_code['0612112']['الفئة'], 'all')

    def test_csv_contains_all_courses_and_no_university_courses(self):
        from college_optimizer.adapters.reports.timetable import table_rows
        from college_optimizer.adapters.runs import _write_csv

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'timetable.csv'
            _write_csv(
                table_rows(DATA, dict(has_solution=False, mode='minimum_sections', assignments=[])), path
            )
            with path.open(encoding='utf-8-sig') as stream:
                rows = list(csv.DictReader(stream))
        catalog = {r['course_code'] for r in DATA['course_catalog_scope']['records']}
        self.assertEqual({r['رقم المادة'] for r in rows}, catalog - CLOSED)
        self.assertTrue(all(int(r['عدد الطلبة']) > 0 for r in rows))
        self.assertNotIn('0614100', catalog)
        self.assertNotIn('0612098', catalog)


if __name__ == '__main__':
    unittest.main()
