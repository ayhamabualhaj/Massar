import copy
import unittest
from unittest.mock import patch

from test_planning import fixture

from college_optimizer.core.shared.errors import InputError
from college_optimizer.core.shared.scheduling.checker import check_enrollments, inspect_solution
from college_optimizer.core.shared.scheduling.solver import solve
from college_optimizer.core.shared.sections import planned_data
from college_optimizer.core.shared.validation import prepare
from college_optimizer.core.students.requests import with_course_requests


class SectioningRegressionTests(unittest.TestCase):
    def test_memory_guard_before_search_reports_unknown_without_crashing(self):
        with patch('college_optimizer.core.shared.scheduling.memory.memory_mb', return_value=300):
            result = solve(dict(fixture(), solver_memory_limit_mb=256), seconds=2)
        self.assertEqual(result['status'], 'UNKNOWN')
        self.assertFalse(result['has_solution'])
        self.assertTrue(result['search_statistics']['stopped_for_memory'])
        self.assertIn('memory budget', result['diagnostics'][0])

    def test_seat_weighted_capacity_detects_shortage_hidden_by_room_hours(self):
        # Two 100-seat rooms and a 10-seat room. Three sections appear sufficient
        # at the largest capacity, but 250 students cannot fit the 210 seats.
        data = fixture((250,), capacity=100)
        data['patterns']['P'] = dict(days=[1], duration=60, starts=[510])
        data['rooms'] += [dict(data['rooms'][0], id='BIG2'), dict(data['rooms'][0], id='SMALL', capacity=10)]
        result = solve(data, seconds=2)
        self.assertEqual(result['status'], 'INFEASIBLE')
        proofs = [
            p
            for p in result['resource_diagnostics']
            if p['reason'] == 'weekly_student_seat_capacity_exceeded'
        ]
        self.assertEqual(len(proofs), 1)
        self.assertEqual(proofs[0]['minimum_student_minutes'], 250 * 60)
        self.assertEqual(proofs[0]['available_student_minutes'], 210 * 60)
        self.assertFalse(
            any(p['reason'] == 'weekly_room_workload_exceeded' for p in result['resource_diagnostics'])
        )

    def batch_fixture(self):
        data = fixture((60,), capacity=30)
        data['groups'] = [
            dict(id=f'G{i}', students=20, section_ids=['C_1'], splittable=True) for i in range(3)
        ]
        return data

    def test_estimated_batches_do_not_force_three_sections_for_sixty_students(self):
        data = self.batch_fixture()
        result = solve(data, seconds=5, optimize=False)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        self.assertTrue(result['section_plan']['minimum_proven'])
        self.assertEqual(result['section_plan']['opened_sections'], 2)
        self.assertEqual(sum(g['students'] for g in result['planned_groups']), 60)
        check_enrollments(prepare(data), prepare(planned_data(data, result)))

    def test_explicit_intact_groups_remain_intact(self):
        data = self.batch_fixture()
        for g in data['groups']:
            g['splittable'] = False
        result = solve(data, seconds=5, optimize=False)
        self.assertEqual(result['section_plan']['opened_sections'], 3)
        self.assertEqual(sorted(g['students'] for g in result['planned_groups']), [20, 20, 20])

    def test_members_keep_complete_course_bundles_with_no_clashes(self):
        data = self.batch_fixture()
        data['sections'].append(dict(data['sections'][0], id='D', course_code='D'))
        data['rooms'].append(dict(data['rooms'][0], id='R2'))
        for group in data['groups']:
            group['section_ids'].append('D')
        result = solve(data, seconds=8, optimize=False)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        self.assertEqual(result['section_plan']['opened_sections'], 4)
        ctx = prepare(planned_data(data, result))
        self.assertTrue(inspect_solution(ctx, result['assignments'])['valid'])
        self.assertTrue(all(len(g['section_ids']) == 2 for g in result['planned_groups']))
        check_enrollments(prepare(data), ctx)
        broken = copy.deepcopy(planned_data(data, result))
        broken['groups'][0]['section_ids'].pop()
        with self.assertRaises(InputError):
            check_enrollments(prepare(data), prepare(broken))

    def test_split_groups_can_use_smaller_available_rooms(self):
        data = fixture((40,), capacity=20)
        data['groups'] = [dict(id='G', students=40, section_ids=['C_1'], splittable=True)]
        data['rooms'].append(
            dict(data['rooms'][0], id='BIG', capacity=40, blackouts=[dict(day=1, start=0, end=1440)])
        )
        result = solve(data, seconds=5, optimize=False)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        self.assertEqual(result['section_plan']['opened_sections'], 2)

    def test_pattern_options_validated_before_infeasibility_certificate(self):
        data = fixture((1000,), capacity=30)
        data['patterns']['BAD'] = dict(days=[1], duration=60, starts=[510])
        data['section_pattern_options'] = {'C_1': ['BAD']}
        with self.assertRaisesRegex(InputError, 'weekly teaching hours'):
            solve(data, seconds=1)


class StaffingTests(unittest.TestCase):
    def data(self):
        data = fixture((20,), capacity=30)
        data['teachers_enabled'] = True
        data['teachers'] = [dict(id='T', name_ar='مدرس', blackouts=[], max_weekly_minutes=240)]
        data['sections'][0]['teacher_ids'] = ['T']
        data['sections'].append(dict(data['sections'][0], id='D', course_code='D'))
        data['rooms'].append(dict(data['rooms'][0], id='R2'))
        return data

    def test_teacher_clashes_prevented_in_both_solver_modes(self):
        for planning in (False, True):
            data = self.data()
            result = solve(data, seconds=5, plan_sections=planning)
            self.assertTrue(result['has_solution'], result['diagnostics'])
            self.assertEqual(len({a['start'] for a in result['assignments']}), 2)
            self.assertTrue(all(a['teacher_id'] == 'T' for a in result['assignments']))
            ctx = prepare(planned_data(data, result))
            changed = copy.deepcopy(result['assignments'])
            changed[1]['start'] = changed[0]['start']
            changed[1]['meetings'] = copy.deepcopy(changed[0]['meetings'])
            self.assertTrue(any('Teacher clash' in e for e in inspect_solution(ctx, changed)['errors']))

    def test_teacher_availability_and_workload_are_hard_limits(self):
        for planning in (False, True):
            data = self.data()
            data['teachers'][0]['max_weekly_minutes'] = 120
            self.assertEqual(solve(data, seconds=2, plan_sections=planning)['status'], 'INFEASIBLE')
            data['teachers'][0]['max_weekly_minutes'] = 240
            data['teachers'][0]['blackouts'] = [dict(day=1, start=0, end=1440)]
            self.assertEqual(solve(data, seconds=2, plan_sections=planning)['status'], 'INFEASIBLE')

    def test_missing_teacher_mapping_rejected_when_enabled(self):
        data = self.data()
        del data['sections'][0]['teacher_ids']
        with self.assertRaises(InputError):
            solve(data, seconds=1)


class RequestTests(unittest.TestCase):
    def test_requests_replace_synthetic_counts_without_mutating_reference(self):
        reference = fixture((15, 15), capacity=30)
        before = copy.deepcopy(reference)
        data = with_course_requests(reference, [dict(id='A', students=35, course_codes=['C'])])
        self.assertEqual(sum(s['students'] for s in data['sections']), 35)
        self.assertEqual(reference, before)
        result = solve(data, seconds=4)
        self.assertTrue(result['has_solution'], result['diagnostics'])
        self.assertEqual(result['section_plan']['opened_sections'], 2)

    def test_ambiguous_request_pools_require_explicit_mapping(self):
        reference = fixture()
        reference['sections'][1].update(delivery='online', room_requirement='online')
        request = dict(id='A', students=5, course_codes=['C'])
        with self.assertRaises(InputError):
            with_course_requests(reference, [request])
        request['pool_source_ids'] = {'C': 'C_2'}
        result = with_course_requests(reference, [request])
        self.assertEqual(result['sections'][0]['delivery'], 'online')

    def test_requests_share_room_pools_by_reference_numbers(self):
        reference = fixture((30, 10))
        reference['rooms'].append(
            dict(id='L', name_ar='مختبر', type='computer_lab', capacity=40, blackouts=[])
        )
        reference['sections'][1]['room_requirement'] = 'computers'
        requests = [
            dict(id='A', students=2, course_codes=['C']),
            dict(id='B', students=1, course_codes=['C']),
            dict(id='D', students=1, course_codes=['C']),
        ]
        result = with_course_requests(reference, requests)
        self.assertEqual(
            {s['room_requirement']: s['students'] for s in result['sections']}, {'lecture': 3, 'computers': 1}
        )

    def test_unknown_request_course_is_never_silently_dropped(self):
        with self.assertRaises(InputError):
            with_course_requests(fixture(), [dict(id='A', students=1, course_codes=['missing'])])


if __name__ == '__main__':
    unittest.main()
