import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_planning import fixture

from college_optimizer.adapters.inputs import saved_course_requests
from college_optimizer.core.shared.errors import InputError
from college_optimizer.core.shared.scheduling.checker import check_saved_timetable
from college_optimizer.core.shared.scheduling.solver import solve
from college_optimizer.core.shared.scheduling.supervision import assign_project_supervision
from college_optimizer.core.shared.validation import prepare
from college_optimizer.core.students.requests import with_course_requests
from massar_data.testing import copy_input, using_input, write_limits
from scripts.college.college_timetable import main

ROOT = Path(__file__).resolve().parents[1]


def with_rules(**rules):
    """An edit for copy_input that changes some of the college's rules."""

    def edit(name, body):
        return dict(body, **rules) if name == 'rules.json' else None

    return edit


def setUpModule():
    # These tests check where runs go by default, so the developer's own setting must not apply.
    os.environ.pop('MASSAR_STATE_DIR', None)


class DepartmentTests(unittest.TestCase):
    def test_solver_setting_and_cli_budget_precedence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = copy_input(root / 'input')
            write_limits(folder, college=dict(time_limit_minutes=0.5, cores=1, ram_mb=2048))
            source = root / 'input.json'
            source.write_text(json.dumps(fixture((10,))))
            out = root / 'out'
            args = ['--input', str(source), '--fixed-sections', '--output', str(out)]
            with (
                patch(
                    'scripts.college.college_timetable.__file__',
                    str(root / 'scripts/college/college_timetable.py'),
                ),
                patch.dict('os.environ', {'MASSAR_STATE_DIR': str(root / 'state')}),
                using_input(folder),
            ):
                for flags, seconds in [([], 30), (['--total-seconds', '12'], 12), (['--seconds', '45'], 45)]:
                    with self.subTest(flags=flags):
                        self.assertEqual(main(args + flags), 0)
                        result = next((root / 'state').glob('*/result.json'))
                        self.assertEqual(
                            json.loads(result.read_text())['run_metadata']['time_budget_seconds'], seconds
                        )
                snapshot = json.loads(next((root / 'state').glob('*/runs/*/input_snapshot.json')).read_text())
                self.assertEqual(snapshot['solver_workers'], 1)
                self.assertEqual(snapshot['solver_memory_limit_mb'], 2048)
                write_limits(folder, college=dict(time_limit_minutes=-1))
                self.assertEqual(main(args), 2)
                error = next((root / 'state').glob('*/runs/*/error.json'))
                self.assertIn('time_limit_minutes', json.loads(error.read_text())['error'])

    def test_students_mode_only_reads_saved_course_requests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = copy_input(root / 'input', with_rules(demand_source='students'))
            requests = root / 'course_requests.json'

            def refusal():
                with (
                    patch(
                        'scripts.college.college_timetable.__file__',
                        str(root / 'scripts/college/college_timetable.py'),
                    ),
                    patch('college_optimizer.adapters.inputs.COURSE_REQUESTS', requests),
                    patch.dict('os.environ', {'MASSAR_STATE_DIR': str(root / 'state')}),
                    using_input(folder),
                ):
                    self.assertEqual(main(['--output', str(root / 'out')]), 2)
                errors = sorted(
                    (root / 'state').glob('*/runs/*/error.json'), key=lambda p: p.stat().st_mtime_ns
                )
                return json.loads(errors[-1].read_text())['error']

            self.assertIn('is missing. From the top folder, run', refusal())
            requests.write_text('[]')
            written = requests.stat().st_mtime
            for file in folder.iterdir():
                os.utime(file, (written - 10, written - 10))
            os.utime(folder / 'students.json', (written + 10, written + 10))
            self.assertIn('out of date: students.json changed', refusal())
            os.utime(folder / 'students.json', (written - 10, written - 10))
            with patch('college_optimizer.adapters.inputs.COURSE_REQUESTS', requests), using_input(folder):
                self.assertEqual(saved_course_requests(), requests)

    def test_shared_headcount_cannot_hide_overbooking(self):
        data = fixture((20, 20), capacity=10)
        data['shared_classes'] = [dict(id='SH', section_ids=['C_1', 'C_2'], students=1)]
        with self.assertRaisesRegex(InputError, 'shared enrollment'):
            solve(data, plan_sections=False)

    def test_training_alone_for_registrations(self):
        data = fixture()
        data['sections'].append(
            dict(
                id='FT',
                course_code='FT',
                section_number=1,
                name_ar='Renamed',
                status='no_meeting_days',
                room_free_activity=True,
                activity_type='field_training',
            )
        )
        with self.assertRaisesRegex(InputError, 'taken alone'):
            with_course_requests(data, [dict(id='anon', students=1, course_codes=['FT', 'C'])])

    def test_teacher_reach_counts_only_open_sections(self):
        data = fixture((10,), capacity=30)
        data['rooms'].append(dict(data['rooms'][0], id='SMALL', capacity=5))
        data['sections'][0]['teacher_ids'] = ['A']
        data['sections'].append(
            dict(data['sections'][0], id='B1', course_code='B', students=5, teacher_ids=['B'])
        )
        data.update(
            teachers_enabled=True,
            teachers=[
                dict(id='A', base_weekly_minutes=240, max_extra_minutes=0, max_weekly_minutes=240),
                dict(id='B', base_weekly_minutes=60, max_extra_minutes=60, max_weekly_minutes=120),
            ],
        )
        result = solve(data, optimize=False)
        self.assertTrue(result['section_plan']['minimum_proven'])
        self.assertEqual(result['section_plan']['opened_sections'], 2)

    def test_supervision_counts_toward_load(self):
        data = fixture((10, 10))
        data.update(
            teachers_enabled=True,
            teachers=[dict(id='A', max_weekly_minutes=300)],
            supervision=[dict(section_id='project', teacher_id='A', weekly_minutes=60)],
        )
        for s in data['sections']:
            s['teacher_ids'] = ['A']
        data['sections'].append(
            dict(
                id='project',
                name_ar='Project',
                course_code='P',
                section_number=1,
                status='no_meeting_days',
                room_free_activity=True,
                activity_type='graduation_project',
                students=3,
            )
        )
        result = solve(data, plan_sections=False)
        self.assertTrue(result['has_solution'])
        data['teachers'][0]['max_weekly_minutes'] = 299
        self.assertFalse(solve(data, plan_sections=False)['has_solution'])

    def test_project_supervisors_are_added_after_solving_and_checked(self):
        data = fixture((10, 10))
        data.update(
            teachers_enabled=True,
            supervision=[],
            teachers=[
                dict(id='A', base_weekly_minutes=300, max_extra_minutes=0),
                dict(id='B', base_weekly_minutes=60, max_extra_minutes=60),
            ],
        )
        for s in data['sections']:
            s['teacher_ids'] = ['A']
        for n in (1, 2):
            data['sections'].append(
                dict(
                    id=f'project_{n}',
                    name_ar='Project',
                    course_code='P',
                    section_number=n,
                    status='no_meeting_days',
                    room_free_activity=True,
                    activity_type='graduation_project',
                    students=5,
                    teacher_ids=['A', 'B'],
                )
            )
        result = solve(data, plan_sections=False)
        self.assertTrue(result['has_solution'])
        assign_project_supervision(data, result)
        self.assertTrue(result['has_solution'] and result['validation']['valid'])
        self.assertEqual(len(result['supervision']), 2)
        self.assertEqual(data['supervision'], [])
        check_saved_timetable(data, result)
        result['supervision'] = [dict(r, teacher_id='A') for r in result['supervision']]
        with self.assertRaises(InputError):
            check_saved_timetable(data, result)  # A would exceed the weekly limit.

    def test_a_teacher_supervises_at_most_three_project_teams(self):
        data = fixture((10,))
        data.update(teachers_enabled=True, teachers=[dict(id='A')], supervision=[])
        for s in data['sections']:
            s['teacher_ids'] = ['A']
        for n in range(1, 5):
            data['sections'].append(
                dict(
                    id=f'project_{n}',
                    name_ar='Project',
                    course_code='P',
                    section_number=n,
                    status='no_meeting_days',
                    room_free_activity=True,
                    activity_type='graduation_project',
                    students=5,
                )
            )
            data['supervision'].append(dict(section_id=f'project_{n}', teacher_id='A', weekly_minutes=60))
        with self.assertRaisesRegex(InputError, 'A: supervises 4 graduation project teams; the limit is 3'):
            prepare(data)
        data['supervision'].pop()
        prepare(data)

    def test_invalid_import_records_error_without_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / 'input.json').write_text('{')
            self.assertEqual(main(['--input', str(path / 'input.json'), '--output', str(path / 'out')]), 2)
            [error] = list(path.glob('extra information/out/runs/*/error.json'))
            self.assertIn('input.json', json.loads(error.read_text())['error'])
            self.assertFalse((path / 'out/timetable.csv').exists())


if __name__ == '__main__':
    unittest.main()
