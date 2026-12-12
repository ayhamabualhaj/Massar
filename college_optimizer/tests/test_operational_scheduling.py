import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_planning import fixture

from massar.cli.main import main
from massar.core.demand.requests import with_course_requests
from massar.core.demand.supervision import assign_project_supervision
from massar.core.errors import InputError
from massar.core.operations import apply_controls
from massar.core.scheduling.checker import check_saved_timetable, inspect_solution
from massar.core.scheduling.solver import solve
from massar.core.sections import planned_data
from massar.core.validation import prepare


class DepartmentTests(unittest.TestCase):
    def test_solver_setting_and_cli_budget_precedence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'settings').mkdir()
            config = root / 'settings/rules.csv'
            config.write_text('setting,value\ntime_limit_minutes,0.5\n')
            source = root / 'input.json'
            source.write_text(json.dumps(fixture((10,))))
            out = root / 'out'
            args = ['--input', str(source), '--fixed-sections', '--output', str(out)]
            with patch('massar.cli.main.__file__', str(root / 'massar/cli/main.py')), patch.dict(
                    'os.environ', {'MASSAR_STATE_DIR': str(root / 'state')}):
                for flags, seconds in [([], 30), (['--total-seconds', '12'], 12), (['--seconds', '45'], 45)]:
                    with self.subTest(flags=flags):
                        self.assertEqual(main(args + flags), 0)
                        result = next((root / 'state').glob('*/result.json'))
                        self.assertEqual(json.loads(result.read_text())['run_metadata']['time_budget_seconds'], seconds)
                config.write_text('setting,value\ntime_limit_minutes,-1\n')
                self.assertEqual(main(args), 2)
                error = next((root / 'state').glob('*/runs/*/error.json'))
                self.assertIn('time_limit_minutes', json.loads(error.read_text())['error'])

    def test_students_demand_source_needs_the_student_records_program(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'settings').mkdir()
            (root / 'settings/rules.csv').write_text('setting,value\ndemand_source,students\n')
            with patch('massar.cli.main.__file__', str(root / 'massar/cli/main.py')), patch.dict(
                    'os.environ', {'MASSAR_STATE_DIR': str(root / 'state')}):
                self.assertEqual(main(['--output', str(root / 'out')]), 2)
                error = next((root / 'state').glob('*/runs/*/error.json'))
                self.assertIn('student records program was not found', json.loads(error.read_text())['error'])

    def test_shared_headcount_cannot_hide_overbooking(self):
        data = fixture((20, 20), capacity=10)
        data['shared_classes'] = [dict(id='SH', section_ids=['C_1','C_2'], students=1)]
        with self.assertRaisesRegex(InputError, 'shared enrollment'):
            solve(data, plan_sections=False)

    def test_training_alone_for_registrations(self):
        data = fixture()
        data['sections'].append(dict(id='FT', course_code='FT', section_number=1, name_ar='Renamed',
            status='no_meeting_days', room_free_activity=True, activity_type='field_training'))
        with self.assertRaisesRegex(InputError, 'taken alone'):
            with_course_requests(data, [dict(id='anon', students=1, course_codes=['FT','C'])])

    def test_teacher_reach_counts_only_open_sections(self):
        data = fixture((10,), capacity=30)
        data['rooms'].append(dict(data['rooms'][0], id='SMALL', capacity=5))
        data['sections'][0]['teacher_ids'] = ['A']
        data['sections'].append(dict(data['sections'][0], id='B1', course_code='B', students=5, teacher_ids=['B']))
        data.update(teachers_enabled=True, teachers=[
            dict(id='A', base_weekly_minutes=240, max_extra_minutes=0, max_weekly_minutes=240),
            dict(id='B', base_weekly_minutes=60, max_extra_minutes=60, max_weekly_minutes=120)])
        result = solve(data, optimize=False)
        self.assertTrue(result['section_plan']['minimum_proven'])
        self.assertEqual(result['section_plan']['opened_sections'], 2)

    def test_confirmed_external_sections_and_class_cap(self):
        data = fixture((24,))
        locks = [dict(section_id=f'outside-{i}', course_code='C', room_id='R', days=[2,4],
                      duration=60, start=start) for i,start in enumerate((500,600))]
        apply_controls(data, dict(commitments=locks,course_rules={'C':dict(external_fixed=True,section_cap=12)}))
        result = solve(data, seconds=5)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        self.assertEqual({a['event_id']:a['start'] for a in result['assignments']},
                         {'outside-0':500,'outside-1':600})
        self.assertEqual([s['students'] for s in result['planned_sections']], [12,12])
        changed = copy.deepcopy(result['assignments'])
        changed[0]['start'] += 1
        self.assertFalse(inspect_solution(prepare(planned_data(data,result)),changed)['valid'])

    def test_compact_planner_preserves_department_offerings(self):
        data = fixture((240,), capacity=120)
        data['groups'] = [dict(id='cohort', students=240, section_ids=['C_1'], splittable=True)]
        apply_controls(data, dict(course_rules={'C':dict(external_fixed=True,section_cap=120)},
            commitments=[dict(section_id=f'EXT{i}',course_code='C',start=start,room_id='R',
                              days=[2,4],duration=60) for i,start in enumerate((480,600))]))
        result = solve(data, seconds=4)
        self.assertTrue(result['has_solution'],result['diagnostics'])
        self.assertEqual({a['event_id']:a['start'] for a in result['assignments']},{'EXT0':480,'EXT1':600})

    def test_directional_travel_buffer(self):
        data = fixture((10,))
        data['sections'].append(dict(data['sections'][0], id='B1', course_code='B'))
        data['groups'] = [dict(id='group',students=10,section_ids=['C_1','B1'])]
        data['course_rules'] = {'C':{'building':'science'},'B':{'building':'IT'}}
        data['travel_minutes'] = {'science':{'IT':15}}
        data['commitments'] = [dict(section_id='C_1',course_code='C',start=510),
                               dict(section_id='B1',course_code='B',start=570)]
        for plan in (False, True):
            self.assertFalse(solve(data, plan_sections=plan, seconds=2)['has_solution'])
        data['commitments'][1]['start'] = 630
        self.assertTrue(solve(data,plan_sections=False)['has_solution'])

    def test_unknown_travel_building_is_rejected(self):
        data = fixture((10,))
        data['travel_minutes'] = {'Science': {'IT': 15}}
        with self.assertRaisesRegex(InputError, "unknown building 'IT'"):
            prepare(dict(data, course_rules={'C': {'building': 'Science'}}))
        prepare(dict(data, course_rules={'C': {'building': 'Science'}}, travel_minutes={'Science': {'it_college': 15}}))

    def test_supervision_counts_toward_load_and_daily_preference_score(self):
        data = fixture((10,10))
        data.update(teachers_enabled=True, teachers=[dict(id='A',max_weekly_minutes=300)],
                    teacher_policies={'A':dict(idle_weight=2,preferred_start=540,preference_weight=10)},
                    supervision=[dict(section_id='project',teacher_id='A',weekly_minutes=60)])
        for s in data['sections']:
            s['teacher_ids']=['A']
        data['sections'].append(dict(id='project',name_ar='Project',course_code='P',section_number=1,
            status='no_meeting_days',room_free_activity=True,activity_type='graduation_project',students=3))
        result=solve(data,plan_sections=False)
        self.assertTrue(result['has_solution'])
        self.assertEqual(result['validation']['metrics']['teacher_preference_score'], 0)
        data['teachers'][0]['max_weekly_minutes']=299
        self.assertFalse(solve(data,plan_sections=False)['has_solution'])
        data['teachers'][0]['max_weekly_minutes']=300
        data['teacher_policies']['A']['max_daily_minutes']=60
        self.assertFalse(solve(data,plan_sections=False)['has_solution'])

    def test_project_supervisors_are_added_after_solving_and_checked(self):
        data = fixture((10, 10))
        data.update(teachers_enabled=True, supervision=[], teachers=[
            dict(id='A', base_weekly_minutes=300, max_extra_minutes=0),
            dict(id='B', base_weekly_minutes=60, max_extra_minutes=60)])
        for s in data['sections']:
            s['teacher_ids'] = ['A']
        for n in (1, 2):
            data['sections'].append(dict(id=f'project_{n}', name_ar='Project', course_code='P',
                section_number=n, status='no_meeting_days', room_free_activity=True,
                activity_type='graduation_project', students=5, teacher_ids=['A', 'B']))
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
            data['sections'].append(dict(id=f'project_{n}', name_ar='Project', course_code='P',
                section_number=n, status='no_meeting_days', room_free_activity=True,
                activity_type='graduation_project', students=5))
            data['supervision'].append(dict(section_id=f'project_{n}', teacher_id='A', weekly_minutes=60))
        with self.assertRaisesRegex(InputError, 'A: supervises 4 graduation project teams; the limit is 3'):
            prepare(data)
        data['supervision'].pop()
        prepare(data)

    def test_verified_fixed_input_publishes_officially(self):
        data = fixture((10,))
        data.update(teachers_enabled=True, teachers=[dict(id='A')], groups=[
            dict(id='anonymous',students=10,section_ids=['C_1'])], verification={
                k: True for k in ('registrations','staff','room_requirements','meeting_patterns','travel','class_sizes')})
        data['sections'][0]['teacher_ids']=['A']
        data['rooms'][0]['capacity_status']='verified'
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            source = path/'input.json'
            source.write_text(json.dumps(data))
            args = ['--input',str(source),'--output',str(path/'out'),'--official','--fixed-sections','--seconds','3']
            self.assertEqual(main(args),0)
            before = (path/'out/timetable.csv').read_bytes()
            data['verification']['staff']=False
            source.write_text(json.dumps(data))
            self.assertEqual(main(args),2)
            self.assertEqual((path/'out/timetable.csv').read_bytes(), before)

    def test_room_building_matches_published_student_transitions(self):
        data = fixture((10,))
        data['rooms'][0]['building']='North'
        data['rooms'].append(dict(data['rooms'][0],id='S',building='South'))
        apply_controls(data, dict(course_rules={'C':dict(building='South')}),fixed=True)
        result=solve(data,plan_sections=False)
        self.assertTrue(result['has_solution'])
        self.assertEqual(result['assignments'][0]['room_id'],'S')

    def test_invalid_import_records_error_without_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)
            (path/'input.json').write_text('{')
            self.assertEqual(main(['--input',str(path/'input.json'),'--output',str(path/'out')]),2)
            [error]=list(path.glob('extra information/out/runs/*/error.json'))
            self.assertIn('input.json', json.loads(error.read_text())['error'])
            self.assertFalse((path/'out/timetable.csv').exists())


if __name__ == '__main__':
    unittest.main()
