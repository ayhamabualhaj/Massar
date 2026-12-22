import copy
import csv
import json
import unittest
from collections import Counter
from pathlib import Path

from college_optimizer.adapters import inputs
from college_optimizer.adapters.runs import DEFAULT_OUTPUT, run_store
from college_optimizer.core.shared.errors import InputError
from college_optimizer.core.shared.scheduling.supervision import _solve, check_project_supervisors
from college_optimizer.core.shared.setup.room_free import (
    allocate_room_free_activity,
    with_room_free_activities,
)
from college_optimizer.core.shared.validation import prepare

ROOT = Path(__file__).resolve().parents[1]


class RoomFreeActivityTests(unittest.TestCase):
    def setUp(self):
        # The input and result of the published run (the reference copy in extra information).
        self.data = json.loads((ROOT / 'extra information/college_output/input_snapshot.json').read_text())
        self.result = json.loads((ROOT / 'extra information/college_output/result.json').read_text())
        self.codes = set(self.data['room_free_course_codes'])

    def test_projects_and_training_have_no_events_or_room_workload(self):
        # Every graduation project and field training course someone takes, and only those.
        self.assertTrue(self.codes)
        self.assertEqual(
            self.codes, {s['course_code'] for s in self.data['sections'] if s.get('room_free_activity')}
        )
        ctx = prepare(self.data)
        activities = [s for s in self.data['sections'] if s['course_code'] in self.codes]
        self.assertGreater(len(activities), len(self.codes))
        for activity in activities:
            self.assertEqual(activity['status'], 'no_meeting_days')
            self.assertTrue(activity['room_free_activity'])
            self.assertGreater(activity['students'], 0)
            if 'مشروع تخرج' in activity['name_ar']:
                self.assertIn(activity['students'], range(1, 8))
            self.assertNotIn(activity['id'], ctx['section_event'])
        self.assertFalse(any(r['course_code'] in self.codes for r in self.result['section_requirements']))
        self.assertFalse(
            any(sid in {s['id'] for s in activities} for g in self.data['groups'] for sid in g['section_ids'])
        )

    def test_all_student_course_enrollments_are_preserved(self):
        before = json.loads(
            (
                ROOT
                / 'extra information/college_output/archive/before_room_free_activities/data/massar_data_v2.json'
            ).read_text()
        )

        def totals(data):
            result = Counter()
            for section in data['sections']:
                if section.get('students'):
                    result[section['course_code']] += section['students']
            return result

        # Keep the original 2,300-student transform regression independent of the current capacity-fit population.
        after = json.loads(
            (
                ROOT
                / 'extra information/college_output/archive/before_student_capacity_fit/data/massar_data_v2.json'
            ).read_text()
        )
        self.assertEqual(totals(before), totals(after))
        self.assertEqual(len(totals(after)), 111)
        self.assertEqual(after['enrollment_projection']['estimated_students'], 2300)
        self.assertEqual(
            before['enrollment_projection']['study_paths'], after['enrollment_projection']['study_paths']
        )

    def test_csv_retains_activities_without_room_or_fixed_time(self):
        # Compare the active timetable with the input of the run that published it.
        store = run_store(ROOT, DEFAULT_OUTPUT)
        marker = store / 'PUBLISHED_RUN.txt'
        # A fresh clone has no private runs; the reference folder holds the same run as the timetable.
        run = (
            store / 'runs' / marker.read_text().strip()
            if marker.is_file()
            else ROOT / 'extra information/college_output'
        )
        with (DEFAULT_OUTPUT / 'timetable.csv').open(encoding='utf-8-sig') as f:
            rows = list(csv.DictReader(f))
        snapshot = json.loads((run / 'input_snapshot.json').read_text())
        activities = [s for s in snapshot['sections'] if s.get('room_free_activity')]
        codes = {s['course_code'] for s in activities}
        selected = [r for r in rows if r['رقم المادة'] in codes]
        self.assertEqual(
            Counter(r['رقم المادة'] for r in selected), Counter(s['course_code'] for s in activities)
        )
        for row in selected:
            self.assertNotIn('الحالة', row)
            self.assertEqual(row['القاعة'], 'لا يتطلب قاعة')
            self.assertEqual(
                row['الحد الأقصى للطلبة'], '5' if 'مشروع تخرج' in row['اسم المادة'] else 'لا يتطلب قاعة'
            )
            self.assertTrue(all(row[k] == '—' for k in ['من', 'إلى', 'الأيام']))
            self.assertGreater(int(row['عدد الطلبة']), 0)

    def test_only_projects_and_field_training_may_be_marked_room_free(self):
        curriculum = inputs.curriculum()
        with self.assertRaises(InputError):
            with_room_free_activities(self.data, curriculum, ['0612117'], inputs.course_kinds())

    def test_project_teams_are_at_most_five_and_differ_by_at_most_one(self):
        project = {
            'id': 'PROJECT_room_free',
            'course_code': 'PROJECT',
            'name_ar': 'مشروع تخرج',
            'room_free_activity': True,
            'assumptions': [],
        }
        for total, expected in (
            (10, [5, 5]),
            (16, [4, 4, 4, 4]),
            (19, [5, 5, 5, 4]),
            (29, [5, 5, 5, 5, 5, 4]),
            (37, [5, 5, 5, 5, 5, 4, 4, 4]),
            (4, [4]),
            (5, [5]),
            (6, [3, 3]),
            (7, [4, 3]),
            (8, [4, 4]),
            (13, [5, 4, 4]),
        ):
            groups = allocate_room_free_activity(project, total)
            self.assertEqual([g['students'] for g in groups], expected)
            self.assertEqual([g['section_number'] for g in groups], list(range(1, len(groups) + 1)))
        for total in (0, -1):
            with self.assertRaises(InputError):
                allocate_room_free_activity(project, total)

    def test_oversized_project_section_is_rejected(self):
        data = copy.deepcopy(self.data)
        project = next(s for s in data['sections'] if 'مشروع تخرج' in s['name_ar'])
        project['students'] = 6
        with self.assertRaisesRegex(InputError, 'graduation project team'):
            prepare(data)


def team(sid, course, students, teachers):
    return dict(
        id=sid,
        course_code=course,
        name_ar='مشروع تخرج',
        status='no_meeting_days',
        room_free_activity=True,
        activity_type='graduation_project',
        students=students,
        teacher_ids=teachers,
    )


class ProjectSupervisionTests(unittest.TestCase):
    """One hour per team of at most five; at most three teams (fifteen students) per teacher."""

    def test_teams_are_shared_evenly_at_one_hour_each(self):
        teams = [team(f'P_{n}', 'P', 5, ['A', 'B', 'C']) for n in range(1, 7)]
        rows = _solve(teams, Counter())
        self.assertEqual({r['weekly_minutes'] for r in rows}, {60})
        self.assertEqual(sorted(Counter(r['teacher_id'] for r in rows).values()), [2, 2, 2])

    def test_supervision_fills_base_load_first_and_respects_weekly_room(self):
        teams = [team(f'P_{n}', 'P', 5, ['A', 'B']) for n in range(1, 4)]
        # A is two hours below base; B is at base. B has room for one extra hour only.
        rows = _solve(teams, Counter(), room_minutes={'A': 600, 'B': 60}, base_minutes={'A': 120, 'B': 0})
        self.assertEqual(Counter(r['teacher_id'] for r in rows), {'A': 2, 'B': 1})
        self.assertIsNone(_solve(teams, Counter(), room_minutes={'A': 60, 'B': 60}))

    def test_manual_rows_count_toward_the_three_team_limit(self):
        teams = [team(f'P_{n}', 'P', 5, ['A', 'B']) for n in range(1, 3)]
        self.assertEqual({r['teacher_id'] for r in _solve(teams, Counter(A=3))}, {'B'})

    def test_more_than_fifteen_students_for_one_supervisor_is_reported(self):
        sizes = [4, 4, 4, 4]  # Sixteen students form four teams.
        data = dict(
            teachers_enabled=True,
            supervision=[],
            sections=[team(f'CY_{n}', '0616490', size, ['T22']) for n, size in enumerate(sizes, 1)],
        )
        with self.assertRaisesRegex(InputError, '0616490: 16 students form 4 teams.*T22.*only 3'):
            check_project_supervisors(data)
        data['sections'].pop()
        check_project_supervisors(data)
        self.assertEqual(data['supervision'], [])  # The check never edits the input.


if __name__ == '__main__':
    unittest.main()
